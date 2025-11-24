"""
<plugin key="TuyaCloud" name="Tuya Cloud API" author="Community" version="1.0.0" wikilink="https://github.com/yourusername/domoticz-tuya-cloud" externallink="https://www.tuya.com/">
    <description>
        <h2>Tuya Cloud API Plugin</h2><br/>
        Control Tuya devices via Cloud API (no local key needed)<br/>
        <br/>
        <h3>Features</h3>
        <ul style="list-style-type:square">
            <li>Direct Cloud API integration (no username/password required)</li>
            <li>Support for fans, lights, switches, and more</li>
            <li>Automatic token management</li>
            <li>No local network access needed</li>
        </ul>
        <h3>Configuration</h3>
        Get your Access ID and Secret from: https://iot.tuya.com/<br/>
    </description>
    <params>
        <param field="Mode1" label="Access ID" width="300px" required="true" default=""/>
        <param field="Mode2" label="Access Secret" width="300px" required="true" default="" password="true"/>
        <param field="Mode3" label="Endpoint" width="300px" required="true" default="https://openapi.tuyaeu.com">
            <options>
                <option label="Europe" value="https://openapi.tuyaeu.com" default="true"/>
                <option label="America" value="https://openapi.tuyaus.com"/>
                <option label="China" value="https://openapi.tuyacn.com"/>
                <option label="India" value="https://openapi.tuyain.com"/>
            </options>
        </param>
        <param field="Mode4" label="Device IDs (comma separated)" width="500px" required="true" default=""/>
        <param field="Mode6" label="Debug" width="75px">
            <options>
                <option label="True" value="Debug"/>
                <option label="False" value="Normal" default="true"/>
            </options>
        </param>
    </params>
</plugin>
"""

import Domoticz
import json
import time
import hashlib
import hmac
import urllib.request
import urllib.error
from urllib.parse import urlencode

class BasePlugin:
    enabled = False
    
    def __init__(self):
        self.access_id = None
        self.access_secret = None
        self.endpoint = None
        self.device_ids = []
        self.token = None
        self.token_expiry = 0
        self.devices_cache = {}
        return

    def onStart(self):
        Domoticz.Log("Tuya Cloud API plugin started")
        
        # Get configuration
        self.access_id = Parameters["Mode1"]
        self.access_secret = Parameters["Mode2"]
        self.endpoint = Parameters["Mode3"]
        device_ids_str = Parameters["Mode4"]
        
        if Parameters["Mode6"] == "Debug":
            Domoticz.Debugging(1)
            DumpConfigToLog()
        
        # Parse device IDs
        self.device_ids = [device_id.strip() for device_id in device_ids_str.split(",") if device_id.strip()]
        
        if not self.access_id or not self.access_secret:
            Domoticz.Error("Access ID and Secret are required!")
            return
        
        if not self.device_ids:
            Domoticz.Error("At least one Device ID is required!")
            return
        
        Domoticz.Log(f"Configured with {len(self.device_ids)} device(s)")
        
        # Get token and initialize devices
        try:
            self.get_token()
            self.initialize_devices()
        except Exception as e:
            Domoticz.Error(f"Failed to initialize: {str(e)}")

    def onStop(self):
        Domoticz.Log("Tuya Cloud API plugin stopped")

    def onConnect(self, Connection, Status, Description):
        Domoticz.Debug("onConnect called")

    def onMessage(self, Connection, Data):
        Domoticz.Debug("onMessage called")

    def onCommand(self, Unit, Command, Level, Hue):
        Domoticz.Log(f"📢 onCommand: Unit={Unit}, Command='{Command}', Level={Level}, Hue={Hue}")
        
        try:
            device = Devices[Unit]
            device_id_full = device.DeviceID
            Domoticz.Log(f"   Device ID: {device_id_full}")
            
            # Extract base device ID (remove _light, _direction suffixes)
            device_id = device_id_full.split('_')[0]
            
            # Get device info from cache
            if device_id not in self.devices_cache:
                Domoticz.Error(f"Device {device_id} not found in cache")
                return
            
            device_info = self.devices_cache[device_id]
            
            # Handle different device types and commands
            commands = []
            
            # Handle direction switch (hiver/été) - HomeKit compatible
            if "_direction" in device_id_full:
                Domoticz.Log(f"   Handling direction switch")
                if Command == "On":
                    # On = Hiver = reverse
                    commands.append({"code": "fan_direction", "value": "reverse"})
                    device.Update(nValue=1, sValue="On")
                    Domoticz.Log(f"🔄 Setting direction to Hiver (reverse)")
                elif Command == "Off":
                    # Off = Été = forward
                    commands.append({"code": "fan_direction", "value": "forward"})
                    device.Update(nValue=0, sValue="Off")
                    Domoticz.Log(f"🔄 Setting direction to Été (forward)")
                
                if commands:
                    self.send_commands(device_id, commands)
                else:
                    Domoticz.Error(f"❌ No command generated for direction: Command={Command}, Level={Level}")
                return
            
            # Handle color temperature selector
            if "_light_temp" in device_id_full:
                if Command == "Set Level":
                    # Level 10 = Blanc froid (0), Level 20 = Froid (25), Level 30 = Neutre (50), Level 40 = Chaud (75), Level 50 = Blanc chaud (100)
                    temp_map = {10: 0, 20: 25, 30: 50, 40: 75, 50: 100}
                    temp_value = temp_map.get(Level, 50)
                    commands.append({"code": "temp_value", "value": temp_value})
                    device.Update(nValue=Level, sValue=["Blanc froid", "Froid", "Neutre", "Chaud", "Blanc chaud"][min(4, max(0, (Level // 10) - 1))])
                    Domoticz.Debug(f"Setting color temperature to {temp_value}")
                
                if commands:
                    self.send_commands(device_id, commands)
                return
            
            # Handle light switch
            if "_light" in device_id_full:
                # Get current status to check if it's a dimmer
                status_response = self.tuya_request(f"/v1.0/devices/{device_id}/status", "GET")
                status_map = {}
                if status_response.get("success"):
                    status_list = status_response.get("result", [])
                    status_map = {item["code"]: item["value"] for item in status_list}
                
                # Check if it's a dimmer (Type 244)
                is_dimmer = (hasattr(device, 'Type') and device.Type == 244) or "bright_value" in status_map
                
                if Command == "On":
                    commands.append({"code": "light", "value": True})
                    if is_dimmer:
                        # Get current brightness or set to 100
                        brightness = status_map.get("bright_value", 100)
                        if brightness == 0:
                            brightness = 100
                        commands.append({"code": "bright_value", "value": brightness})
                        device.Update(nValue=2, sValue=str(brightness))
                        Domoticz.Debug(f"Turning light on with brightness {brightness}")
                    else:
                        device.Update(nValue=1, sValue="On")
                        Domoticz.Debug(f"Turning light on")
                elif Command == "Off":
                    commands.append({"code": "light", "value": False})
                    device.Update(nValue=0, sValue="Off")
                    Domoticz.Debug(f"Turning light off")
                elif Command == "Set Level" and is_dimmer:
                    # Handle brightness (Level 0-100)
                    if Level <= 100:
                        commands.append({"code": "light", "value": (Level > 0)})
                        commands.append({"code": "bright_value", "value": Level})
                        device.Update(nValue=2 if Level > 0 else 0, sValue=str(Level))
                        Domoticz.Debug(f"Setting light brightness to {Level}")
                
                if commands:
                    self.send_commands(device_id, commands)
                return
            
            # Handle fan speed dimmer (0-100%) - HomeKit compatible
            if "_speed" in device_id_full:
                Domoticz.Log(f"   Handling fan speed dimmer")
                if Command == "Set Level":
                    # Convert Level (0-100%) to speed (0-6)
                    # 0% = Off, 1-16% = Speed 1, 17-33% = Speed 2, 34-50% = Speed 3, 51-66% = Speed 4, 67-83% = Speed 5, 84-100% = Speed 6
                    if Level == 0:
                        # Off
                        commands.append({"code": "switch", "value": False})
                        device.Update(nValue=0, sValue="0")
                        Domoticz.Log(f"🔄 Setting fan to Off")
                    else:
                        # Convert percentage to speed 1-6
                        fan_speed = max(1, min(6, round((Level / 100) * 6)))
                        if fan_speed == 0:
                            fan_speed = 1
                        commands.append({"code": "switch", "value": True})
                        commands.append({"code": "fan_speed", "value": fan_speed})
                        device.Update(nValue=2, sValue=str(Level))
                        Domoticz.Log(f"🔄 Setting fan to speed {fan_speed} ({Level}%)")
                    
                    if commands:
                        self.send_commands(device_id, commands)
                return
            
            # Handle fan switch (On/Off) - HomeKit compatible
            if device_id_full == device_id:
                Domoticz.Log(f"   Handling fan switch")
                if Command == "On":
                    # Turn on fan (use current speed or default to 1)
                    commands.append({"code": "switch", "value": True})
                    # Get current speed or set to 1
                    status_response = self.tuya_request(f"/v1.0/devices/{device_id}/status", "GET")
                    if status_response.get("success"):
                        status_list = status_response.get("result", [])
                        status_map = {item["code"]: item["value"] for item in status_list}
                        fan_speed = status_map.get("fan_speed", 1)
                        if fan_speed == 0:
                            fan_speed = 1
                        commands.append({"code": "fan_speed", "value": fan_speed})
                    else:
                        commands.append({"code": "fan_speed", "value": 1})
                    device.Update(nValue=1, sValue="On")
                    Domoticz.Log(f"🔄 Turning fan On")
                    if commands:
                        self.send_commands(device_id, commands)
                elif Command == "Off":
                    # Turn off fan
                    commands.append({"code": "switch", "value": False})
                    device.Update(nValue=0, sValue="Off")
                    Domoticz.Log(f"🔄 Turning fan Off")
                    if commands:
                        self.send_commands(device_id, commands)
                return
                    
        except Exception as e:
            Domoticz.Error(f"Error executing command: {str(e)}")

    def onNotification(self, Name, Subject, Text, Status, Priority, Sound, ImageFile):
        Domoticz.Debug("Notification: " + Name + "," + Subject + "," + Text + "," + Status + "," + str(Priority) + "," + Sound + "," + ImageFile)

    def onDisconnect(self, Connection):
        Domoticz.Debug("onDisconnect called")

    def onHeartbeat(self):
        """Called periodically to update device status from Tuya Cloud"""
        Domoticz.Debug("onHeartbeat called - updating device status from Tuya")
        
        # Refresh token if needed (check every heartbeat)
        try:
            now = int(time.time() * 1000)
            # Refresh token if it expires in less than 5 minutes
            if not self.token or (self.token_expiry - now) < (5 * 60 * 1000):
                Domoticz.Log("🔄 Refreshing access token...")
                self.get_token()
        except Exception as e:
            Domoticz.Error(f"Error refreshing token: {str(e)}")
            return
        
        # Update device states every heartbeat (sync with Tuya Cloud)
        try:
            for device_id in self.device_ids:
                self.update_device_status(device_id)
                # Small delay to avoid rate limiting
                time.sleep(0.1)
        except Exception as e:
            Domoticz.Error(f"Error updating devices: {str(e)}")
            import traceback
            Domoticz.Error(traceback.format_exc())

    def get_token(self):
        """Get or refresh access token"""
        now = int(time.time() * 1000)
        
        # Check if token is still valid
        if self.token and now < self.token_expiry:
            return self.token
        
        Domoticz.Log("Getting new access token...")
        
        path = "/v1.0/token?grant_type=1"
        response = self.tuya_request(path, "GET")
        
        if response.get("success") and response.get("result"):
            self.token = response["result"].get("access_token")
            expire_time = response["result"].get("expire_time", 7200)
            self.token_expiry = now + (expire_time - 300) * 1000  # Refresh 5 min before expiry
            Domoticz.Log("✅ Access token obtained")
            return self.token
        else:
            raise Exception(f"Failed to get token: {response}")

    def tuya_request(self, path, method="GET", body=None):
        """Make authenticated request to Tuya API"""
        now = int(time.time() * 1000)
        t = str(now)
        
        body_str = "" if not body else json.dumps(body, separators=(',', ':'))
        body_hash = hashlib.sha256(body_str.encode('utf-8')).hexdigest()
        string_to_sign = f"{method}\n{body_hash}\n\n{path}"
        
        # Calculate signature
        if self.token:
            sign_string = self.access_id + self.token + t + string_to_sign
        else:
            sign_string = self.access_id + t + string_to_sign
        
        sign = hmac.new(
            self.access_secret.encode('utf-8'),
            sign_string.encode('utf-8'),
            hashlib.sha256
        ).hexdigest().upper()
        
        headers = {
            "client_id": self.access_id,
            "t": t,
            "sign": sign,
            "sign_method": "HMAC-SHA256",
            "Content-Type": "application/json"
        }
        
        if self.token:
            headers["access_token"] = self.token
        
        url = self.endpoint + path
        
        try:
            req = urllib.request.Request(url, headers=headers, method=method)
            if body_str:
                req.data = body_str.encode('utf-8')
            
            with urllib.request.urlopen(req, timeout=10) as response:
                data = response.read().decode('utf-8')
                return json.loads(data)
                
        except urllib.error.URLError as e:
            Domoticz.Error(f"Request failed: {str(e)}")
            return {"success": False, "error": str(e)}

    def initialize_devices(self):
        """Initialize devices in Domoticz"""
        Domoticz.Log("Initializing devices...")
        
        unit = 1
        for device_id in self.device_ids:
            try:
                # Get device info
                device_info = self.tuya_request(f"/v1.0/devices/{device_id}", "GET")
                
                if not device_info.get("success"):
                    Domoticz.Error(f"Failed to get device info for {device_id}: {device_info}")
                    continue
                
                device = device_info["result"]
                self.devices_cache[device_id] = device
                
                device_name = device.get("name", f"Tuya Device {device_id}")
                category = device.get("category", "unknown")
                
                Domoticz.Log(f"Found device: {device_name} ({category})")
                
                # Create Domoticz device based on category
                if category == "fs":  # Fan
                    # Create fan switch (On/Off) - HomeKit compatible
                    fan_switch_id = device_id
                    fan_switch_exists = False
                    for existing_unit in Devices:
                        if Devices[existing_unit].DeviceID == fan_switch_id:
                            fan_switch_exists = True
                            unit = existing_unit
                            Domoticz.Log(f"ℹ️ Fan switch already exists (Unit {unit})")
                            break
                    
                    if not fan_switch_exists:
                        Domoticz.Device(Name=device_name, Unit=unit, TypeName="Switch", Switchtype=0,
                                      DeviceID=fan_switch_id).Create()
                        Domoticz.Log(f"✅ Created fan switch: {device_name} (Unit {unit})")
                    unit += 1
                    
                    # Create fan speed dimmer (0-100%) - HomeKit compatible
                    speed_id = device_id + "_speed"
                    speed_exists = False
                    for existing_unit in Devices:
                        if Devices[existing_unit].DeviceID == speed_id:
                            speed_exists = True
                            unit = existing_unit
                            Domoticz.Log(f"ℹ️ Fan speed dimmer already exists (Unit {unit})")
                            break
                    
                    if not speed_exists:
                        Domoticz.Device(Name=f"{device_name} Speed", Unit=unit, Type=244, Subtype=73, Switchtype=7,
                                      DeviceID=speed_id).Create()
                        Domoticz.Log(f"✅ Created fan speed dimmer: {device_name} Speed (Unit {unit})")
                    unit += 1
                    
                    # Create direction switch (hiver/été) - HomeKit compatible
                    if any(dp.get("code") == "fan_direction" for dp in device.get("status", [])):
                        direction_id = device_id + "_direction"
                        direction_exists = False
                        for existing_unit in Devices:
                            if Devices[existing_unit].DeviceID == direction_id:
                                direction_exists = True
                                unit = existing_unit
                                Domoticz.Log(f"ℹ️ Direction switch already exists (Unit {unit})")
                                break
                        
                        if not direction_exists:
                            # Create as simple Switch (On = Hiver/reverse, Off = Été/forward)
                            Domoticz.Device(Name=f"{device_name} Direction", Unit=unit, TypeName="Switch", Switchtype=0,
                                          DeviceID=direction_id).Create()
                            Domoticz.Log(f"✅ Created direction switch: {device_name} Direction (Unit {unit})")
                        unit += 1
                    
                    # Create light switch if device has light
                    if any(dp.get("code") == "light" for dp in device.get("status", [])):
                        light_id = device_id + "_light"
                        light_exists = False
                        for existing_unit in Devices:
                            if Devices[existing_unit].DeviceID == light_id:
                                light_exists = True
                                unit = existing_unit
                                Domoticz.Log(f"ℹ️ Light switch already exists (Unit {unit})")
                                break
                        
                        if not light_exists:
                            # Check if it has brightness control
                            has_brightness = any(dp.get("code") == "bright_value" for dp in device.get("status", []))
                            
                            if has_brightness:
                                # Create as dimmer (Type 244, Subtype 73)
                                Domoticz.Device(Name=f"{device_name} Light", Unit=unit, Type=244, Subtype=73, Switchtype=7,
                                              DeviceID=light_id).Create()
                                Domoticz.Log(f"✅ Created light dimmer: {device_name} Light (Unit {unit})")
                            else:
                                # Create as simple switch
                                Domoticz.Device(Name=f"{device_name} Light", Unit=unit, TypeName="Switch", Switchtype=0,
                                              DeviceID=light_id).Create()
                                Domoticz.Log(f"✅ Created light switch: {device_name} Light (Unit {unit})")
                        unit += 1
                        
                        # Create color temperature selector if device has temp_value
                        if any(dp.get("code") == "temp_value" for dp in device.get("status", [])):
                            temp_id = device_id + "_light_temp"
                            temp_exists = False
                            for existing_unit in Devices:
                                if Devices[existing_unit].DeviceID == temp_id:
                                    temp_exists = True
                                    unit = existing_unit
                                    Domoticz.Log(f"ℹ️ Color temperature selector already exists (Unit {unit})")
                                    break
                            
                            if not temp_exists:
                                # Create selector for color temperature (Blanc froid to Blanc chaud)
                                Domoticz.Device(Name=f"{device_name} Light Temp", Unit=unit, TypeName="Selector Switch",
                                              Switchtype=18, Options={"LevelActions": "|||||", "LevelNames": "Blanc froid|Froid|Neutre|Chaud|Blanc chaud", "LevelOffHidden": "true", "SelectorStyle": "0"},
                                              DeviceID=temp_id).Create()
                                Domoticz.Log(f"✅ Created color temperature selector: {device_name} Light Temp (Unit {unit})")
                            unit += 1
                        
                elif category in ["dj", "dd"]:  # Light
                    # Check if it's a dimmer
                    has_brightness = any(dp.get("code") == "bright_value" for dp in device.get("status", []))
                    if has_brightness:
                        if unit not in Devices:
                            Domoticz.Device(Name=device_name, Unit=unit, Type=244, Subtype=73, Switchtype=7,
                                          DeviceID=device_id).Create()
                    else:
                        if unit not in Devices:
                            Domoticz.Device(Name=device_name, Unit=unit, TypeName="Switch", Switchtype=0,
                                          DeviceID=device_id).Create()
                    unit += 1
                    
                else:  # Default: create a switch
                    if unit not in Devices:
                        Domoticz.Device(Name=device_name, Unit=unit, TypeName="Switch", Switchtype=0,
                                      DeviceID=device_id).Create()
                    unit += 1
                
                # Update initial status
                self.update_device_status(device_id)
                Domoticz.Log(f"✅ Device {device_name} initialized successfully")
                
            except Exception as e:
                Domoticz.Error(f"Error initializing device {device_id}: {str(e)}")
                import traceback
                Domoticz.Error(traceback.format_exc())

    def update_device_status(self, device_id):
        """Update device status from Tuya Cloud (called on heartbeat to sync with remote changes)"""
        try:
            status_response = self.tuya_request(f"/v1.0/devices/{device_id}/status", "GET")
            
            if not status_response.get("success"):
                Domoticz.Debug(f"Failed to get status for {device_id}: {status_response}")
                return
            
            status_list = status_response.get("result", [])
            status_map = {item["code"]: item["value"] for item in status_list}
            
            Domoticz.Debug(f"📊 Status for {device_id}: {status_map}")
            
            # Find corresponding Domoticz device
            for unit in Devices:
                device = Devices[unit]
                device_id_full = device.DeviceID
                device_id_base = device_id_full.split('_')[0]
                
                if device_id_base == device_id:
                    Domoticz.Debug(f"   Found device: Unit {unit}, DeviceID={device_id_full}, TypeName={getattr(device, 'TypeName', 'N/A')}, Type={getattr(device, 'Type', 'N/A')}")
                    
                    # Update fan switch (On/Off) - main device without suffix
                    if device_id_full == device_id:
                        # Check if it's a Switch type (for fan switch)
                        if hasattr(device, 'TypeName') and device.TypeName == "Switch":
                            switch_on = status_map.get("switch", False)
                            device.Update(nValue=1 if switch_on else 0, sValue="On" if switch_on else "Off")
                            Domoticz.Log(f"✅ Updated fan switch: {'On' if switch_on else 'Off'}")
                        else:
                            Domoticz.Debug(f"   Device {device_id_full} is not a Switch (TypeName={getattr(device, 'TypeName', 'N/A')})")
                            # Try to update anyway if switch status is available
                            if "switch" in status_map:
                                switch_on = status_map.get("switch", False)
                                device.Update(nValue=1 if switch_on else 0, sValue="On" if switch_on else "Off")
                                Domoticz.Log(f"✅ Updated device switch (fallback): {'On' if switch_on else 'Off'}")
                        continue  # Skip other checks for main device
                    
                    # Update fan speed dimmer (0-100%)
                    if "_speed" in device_id_full:
                        fan_speed = status_map.get("fan_speed", 0)
                        switch_on = status_map.get("switch", False)
                        if switch_on and fan_speed > 0:
                            # Convert speed (1-6) to percentage (0-100%)
                            # Speed 1 = 16%, Speed 2 = 33%, Speed 3 = 50%, Speed 4 = 66%, Speed 5 = 83%, Speed 6 = 100%
                            percentage = round((fan_speed / 6) * 100)
                            device.Update(nValue=2, sValue=str(percentage))
                            Domoticz.Debug(f"Updated fan speed: {fan_speed} ({percentage}%)")
                        else:
                            device.Update(nValue=0, sValue="0")
                            Domoticz.Debug(f"Updated fan speed: Off")
                    
                    # Update fan direction switch (On = Hiver, Off = Été)
                    if "_direction" in device_id_full:
                        direction = status_map.get("fan_direction", "forward")
                        is_reverse = (direction == "reverse")
                        # On = Hiver (reverse), Off = Été (forward)
                        device.Update(nValue=1 if is_reverse else 0, sValue="On" if is_reverse else "Off")
                        Domoticz.Debug(f"Updated direction: {'Hiver (reverse)' if is_reverse else 'Été (forward)'}")
                    
                    # Update light switch/dimmer
                    if "_light" in device_id_full:
                        is_on = status_map.get("light", False)
                        brightness = status_map.get("bright_value", 0)
                        
                        # Normalize boolean values (Tuya might return True/False or "true"/"false" or 1/0)
                        if isinstance(is_on, str):
                            is_on = is_on.lower() in ["true", "1", "on"]
                        elif isinstance(is_on, (int, float)):
                            is_on = bool(is_on)
                        
                        # Check if it's a dimmer (Type 244)
                        is_dimmer = hasattr(device, 'Type') and device.Type == 244
                        
                        if is_dimmer:
                            # For dimmer: light is on if is_on is True AND brightness > 0
                            light_is_on = is_on and brightness > 0
                            device.Update(nValue=2 if light_is_on else 0, sValue=str(brightness))
                            Domoticz.Log(f"✅ Updated light dimmer: {'On' if light_is_on else 'Off'}, brightness: {brightness}, is_on: {is_on}")
                        else:
                            # For simple switch: use is_on directly
                            device.Update(nValue=1 if is_on else 0, sValue="On" if is_on else "Off")
                            Domoticz.Log(f"✅ Updated light switch: {'On' if is_on else 'Off'}")
                    
                    # Update color temperature selector
                    if "_light_temp" in device_id_full:
                        temp = status_map.get("temp_value", 50)
                        # Map temp_value (0-100) to selector level (10-50)
                        # 0-20 = Blanc froid (10), 21-40 = Froid (20), 41-60 = Neutre (30), 61-80 = Chaud (40), 81-100 = Blanc chaud (50)
                        if temp <= 20:
                            level = 10
                            svalue = "Blanc froid"
                        elif temp <= 40:
                            level = 20
                            svalue = "Froid"
                        elif temp <= 60:
                            level = 30
                            svalue = "Neutre"
                        elif temp <= 80:
                            level = 40
                            svalue = "Chaud"
                        else:
                            level = 50
                            svalue = "Blanc chaud"
                        device.Update(nValue=level, sValue=svalue)
                        Domoticz.Debug(f"Updated color temperature: {svalue} ({temp})")
                        
        except Exception as e:
            Domoticz.Debug(f"Error updating status for {device_id}: {str(e)}")

    def send_commands(self, device_id, commands):
        """Send commands to device"""
        try:
            self.get_token()  # Ensure token is valid
            
            body = {"commands": commands}
            response = self.tuya_request(f"/v1.0/devices/{device_id}/commands", "POST", body)
            
            if response.get("success"):
                Domoticz.Log(f"✅ Command sent successfully to {device_id}")
            else:
                Domoticz.Error(f"Failed to send command: {response}")
                
        except Exception as e:
            Domoticz.Error(f"Error sending command: {str(e)}")

global _plugin
_plugin = BasePlugin()

def onStart():
    global _plugin
    _plugin.onStart()

def onStop():
    global _plugin
    _plugin.onStop()

def onConnect(Connection, Status, Description):
    global _plugin
    _plugin.onConnect(Connection, Status, Description)

def onMessage(Connection, Data):
    global _plugin
    _plugin.onMessage(Connection, Data)

def onCommand(Unit, Command, Level, Hue):
    global _plugin
    _plugin.onCommand(Unit, Command, Level, Hue)

def onNotification(Name, Subject, Text, Status, Priority, Sound, ImageFile):
    global _plugin
    _plugin.onNotification(Name, Subject, Text, Status, Priority, Sound, ImageFile)

def onDisconnect(Connection):
    global _plugin
    _plugin.onDisconnect(Connection)

def onHeartbeat():
    global _plugin
    _plugin.onHeartbeat()

# Generic helper functions
def DumpConfigToLog():
    for x in Parameters:
        if Parameters[x] != "":
            Domoticz.Debug( "'" + x + "':'" + str(Parameters[x]) + "'")
    Domoticz.Debug("Device count: " + str(len(Devices)))
    for x in Devices:
        Domoticz.Debug("Device:           " + str(x) + " - " + str(Devices[x]))
        Domoticz.Debug("Device ID:       '" + str(Devices[x].ID) + "'")
        Domoticz.Debug("Device Name:     '" + Devices[x].Name + "'")
        Domoticz.Debug("Device nValue:    " + str(Devices[x].nValue))
        Domoticz.Debug("Device sValue:   '" + Devices[x].sValue + "'")
        Domoticz.Debug("Device LastLevel: " + str(Devices[x].LastLevel))
    return

