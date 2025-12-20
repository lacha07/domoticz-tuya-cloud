import Domoticz
import json
import time
import hashlib
import hmac
import urllib.request
import urllib.error


class BasePlugin:
    enabled = False

    def __init__(self):
        self.access_id = None
        self.access_secret = None
        self.endpoint = None
        self.device_ids = []

        self.token = None
        self.token_expiry = 0

        self.devices_cache = {}   # device static info cache
        self.status_cache = {}    # { device_id: { code: value } }

        self.heartbeat_counter = 0
        self.quota_exceeded = False

        # IMPORTANT: polling is what burns quota.
        # Set to 0 to disable background refresh completely (recommended).
        self.force_status_refresh_s = 3600  # e.g. 3600 for 1 refresh/hour
        self.last_status_refresh = 0

        return

    # -------------------------
    # Domoticz lifecycle
    # -------------------------
    def onStart(self):
        Domoticz.Log("Tuya Cloud API plugin started (anti-quota)")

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

    def onDisconnect(self, Connection):
        Domoticz.Debug("onDisconnect called")

    def onHeartbeat(self):
        """
        Called by Domoticz every ~10s.
        Anti-quota strategy:
        - DO NOT poll device status frequently.
        - Only refresh token if needed.
        - Optional (disabled): refresh device status very rarely (e.g., hourly).
        """
        self.heartbeat_counter += 1

        if self.quota_exceeded:
            Domoticz.Debug("Skipping heartbeat (quota exceeded)")
            return

        # Refresh token only when needed
        try:
            now_ms = int(time.time() * 1000)
            if not self.token or (self.token_expiry - now_ms) < (5 * 60 * 1000):
                Domoticz.Debug("Refreshing access token (heartbeat)...")
                self.get_token()
        except Exception as e:
            msg = str(e)
            if "28841004" in msg or "quota" in msg.lower():
                self.quota_exceeded = True
                Domoticz.Error("❌ Tuya quota exceeded - token refresh failed.")
            else:
                Domoticz.Error(f"Error refreshing token: {msg}")
            return

        # Optional rare status refresh (disabled by default)
        if self.force_status_refresh_s and self.force_status_refresh_s > 0:
            try:
                now_s = int(time.time())
                if (now_s - self.last_status_refresh) >= self.force_status_refresh_s:
                    self.last_status_refresh = now_s
                    Domoticz.Debug("⏱️ Rare status refresh (rate-limited)")
                    for device_id in self.device_ids:
                        self.update_device_status(device_id)
                        time.sleep(0.05)
            except Exception as e:
                msg = str(e)
                if "28841004" in msg or "quota" in msg.lower():
                    self.quota_exceeded = True
                    Domoticz.Error("❌ Tuya quota exceeded during rare refresh.")
                else:
                    Domoticz.Error(f"Error rare refresh: {msg}")

    # -------------------------
    # Commands
    # -------------------------
    def onCommand(self, Unit, Command, Level, Hue):
        Domoticz.Log(f"📢 onCommand: Unit={Unit}, Command='{Command}', Level={Level}, Hue={Hue}")

        try:
            device = Devices[Unit]
            device_id_full = device.DeviceID
            Domoticz.Debug(f"Device ID: {device_id_full}")

            # Extract base device ID (remove _light, _direction suffixes)
            device_id = device_id_full.split('_')[0]

            # If quota exceeded, allow only minimal commands without cloud calls
            # (We still try to send commands; if Tuya blocks everything, it will fail anyway.)
            device_info = self.devices_cache.get(device_id)

            commands = []

            # --- Direction switch (HomeKit-compatible)
            if "_direction" in device_id_full:
                if Command == "On":
                    commands.append({"code": "fan_direction", "value": "reverse"})
                elif Command == "Off":
                    commands.append({"code": "fan_direction", "value": "forward"})

                if commands:
                    self.send_commands(device_id, commands)
                else:
                    Domoticz.Error(f"❌ No command generated for direction: Command={Command}, Level={Level}")
                return

            # --- Color temperature selector (levels 10..50)
            if "_light_temp" in device_id_full:
                if Command == "Set Level":
                    temp_map = {10: 0, 20: 25, 30: 50, 40: 75, 50: 100}
                    temp_value = temp_map.get(Level, 50)
                    commands.append({"code": "temp_value", "value": temp_value})

                if commands:
                    self.send_commands(device_id, commands)
                return

            # --- Light switch / dimmer
            if "_light" in device_id_full:
                cached = self.status_cache.get(device_id, {})
                is_dimmer = (hasattr(device, 'Type') and device.Type == 244) or ("bright_value" in cached)

                if Command == "On":
                    commands.append({"code": "light", "value": True})
                    if is_dimmer:
                        brightness = int(cached.get("bright_value", 100) or 100)
                        if brightness <= 0:
                            brightness = 100
                        commands.append({"code": "bright_value", "value": brightness})

                elif Command == "Off":
                    commands.append({"code": "light", "value": False})

                elif Command == "Set Level" and is_dimmer:
                    # Level 0-100
                    lvl = max(0, min(100, int(Level)))
                    commands.append({"code": "light", "value": (lvl > 0)})
                    commands.append({"code": "bright_value", "value": lvl})

                if commands:
                    self.send_commands(device_id, commands)
                return

            # --- Fan speed dimmer (0-100%)
            if "_speed" in device_id_full:
                if Command == "Set Level":
                    lvl = max(0, min(100, int(Level)))
                    if lvl == 0:
                        commands.append({"code": "switch", "value": False})
                    else:
                        fan_speed = max(1, min(6, round((lvl / 100) * 6)))
                        commands.append({"code": "switch", "value": True})
                        commands.append({"code": "fan_speed", "value": fan_speed})

                    if commands:
                        self.send_commands(device_id, commands)
                return

            # --- Fan main switch (On/Off)
            if device_id_full == device_id:
                if Command == "On":
                    cached = self.status_cache.get(device_id, {})
                    fan_speed = cached.get("fan_speed", 1)
                    try:
                        fan_speed = int(fan_speed)
                    except Exception:
                        fan_speed = 1
                    if fan_speed <= 0:
                        fan_speed = 1

                    commands.append({"code": "switch", "value": True})
                    commands.append({"code": "fan_speed", "value": fan_speed})

                elif Command == "Off":
                    commands.append({"code": "switch", "value": False})

                if commands:
                    self.send_commands(device_id, commands)
                return

        except Exception as e:
            Domoticz.Error(f"Error executing command: {str(e)}")

    # -------------------------
    # Tuya API / auth
    # -------------------------
    def get_token(self):
        now = int(time.time() * 1000)

        if self.token and now < self.token_expiry:
            return self.token

        Domoticz.Debug("Getting new access token...")

        path = "/v1.0/token?grant_type=1"
        response = self.tuya_request(path, "GET", token=False)

        if response.get("success") and response.get("result"):
            self.token = response["result"].get("access_token")
            expire_time = response["result"].get("expire_time", 7200)
            # refresh 5 minutes before expiry
            self.token_expiry = now + (expire_time - 300) * 1000
            Domoticz.Log("✅ Access token obtained")
            return self.token

        # handle quota
        if response.get("code") == 28841004:
            self.quota_exceeded = True
            Domoticz.Error("❌ Tuya quota exceeded while fetching token.")
        raise Exception(f"Failed to get token: {response}")

    def tuya_request(self, path, method="GET", body=None, token=None):
        now = int(time.time() * 1000)
        t = str(now)

        body_str = "" if not body else json.dumps(body, separators=(',', ':'))
        body_hash = hashlib.sha256(body_str.encode('utf-8')).hexdigest()
        string_to_sign = f"{method}\n{body_hash}\n\n{path}"

        if token is False:
            use_token = None
        elif token is not None:
            use_token = token
        else:
            use_token = self.token

        if use_token:
            sign_string = self.access_id + use_token + t + string_to_sign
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
        if use_token:
            headers["access_token"] = use_token

        url = self.endpoint + path

        try:
            req = urllib.request.Request(url, headers=headers, method=method)
            if body_str:
                req.data = body_str.encode('utf-8')

            with urllib.request.urlopen(req, timeout=10) as response:
                data = response.read().decode('utf-8')
                return json.loads(data)

        except urllib.error.HTTPError as e:
            try:
                data = e.read().decode('utf-8')
                return json.loads(data)
            except Exception:
                return {"success": False, "error": str(e), "code": getattr(e, "code", None)}
        except urllib.error.URLError as e:
            Domoticz.Error(f"Request failed: {str(e)}")
            return {"success": False, "error": str(e)}

    # -------------------------
    # Device init + status
    # -------------------------
    def initialize_devices(self):
        Domoticz.Log("Initializing devices...")

        unit = 1
        for device_id in self.device_ids:
            try:
                device_info = self.tuya_request(f"/v1.0/devices/{device_id}", "GET")
                if not device_info.get("success"):
                    if device_info.get("code") == 28841004:
                        self.quota_exceeded = True
                        Domoticz.Error("❌ Tuya quota exceeded - cannot initialize devices.")
                        return
                    Domoticz.Error(f"Failed to get device info for {device_id}: {device_info}")
                    continue

                device = device_info["result"]
                self.devices_cache[device_id] = device

                # Initialize status cache once (if API returns status)
                try:
                    status_list = device.get("status", [])
                    if isinstance(status_list, list):
                        self.status_cache[device_id] = {
                            item.get("code"): item.get("value")
                            for item in status_list
                            if isinstance(item, dict) and "code" in item
                        }
                    else:
                        self.status_cache[device_id] = {}
                except Exception:
                    self.status_cache[device_id] = {}

                device_name = device.get("name", f"Tuya Device {device_id}")
                category = device.get("category", "unknown")
                Domoticz.Log(f"Found device: {device_name} ({category})")

                if category == "fs":  # Fan
                    # Main fan switch
                    fan_switch_id = device_id
                    if not self._device_exists(fan_switch_id):
                        Domoticz.Device(Name=device_name, Unit=unit, TypeName="Switch",
                                        Switchtype=0, DeviceID=fan_switch_id).Create()
                        Domoticz.Log(f"✅ Created fan switch: {device_name} (Unit {unit})")
                    unit = self._next_unit(unit)

                    # Speed dimmer
                    speed_id = device_id + "_speed"
                    if not self._device_exists(speed_id):
                        Domoticz.Device(Name=f"{device_name} Speed", Unit=unit, Type=244, Subtype=73,
                                        Switchtype=7, DeviceID=speed_id).Create()
                        Domoticz.Log(f"✅ Created fan speed dimmer: {device_name} Speed (Unit {unit})")
                    unit = self._next_unit(unit)

                    # Direction switch (if available in status)
                    # Some Tuya devices won't include it in /devices/{id}. It's okay.
                    if "fan_direction" in self.status_cache.get(device_id, {}):
                        direction_id = device_id + "_direction"
                        if not self._device_exists(direction_id):
                            Domoticz.Device(Name=f"{device_name} Direction", Unit=unit, TypeName="Switch",
                                            Switchtype=0, DeviceID=direction_id).Create()
                            Domoticz.Log(f"✅ Created direction switch: {device_name} Direction (Unit {unit})")
                        unit = self._next_unit(unit)

                    # Light switch/dimmer (if light code exists in cache)
                    if "light" in self.status_cache.get(device_id, {}):
                        light_id = device_id + "_light"
                        if not self._device_exists(light_id):
                            has_brightness = "bright_value" in self.status_cache.get(device_id, {})
                            if has_brightness:
                                Domoticz.Device(Name=f"{device_name} Light", Unit=unit, Type=244, Subtype=73,
                                                Switchtype=7, DeviceID=light_id).Create()
                                Domoticz.Log(f"✅ Created light dimmer: {device_name} Light (Unit {unit})")
                            else:
                                Domoticz.Device(Name=f"{device_name} Light", Unit=unit, TypeName="Switch",
                                                Switchtype=0, DeviceID=light_id).Create()
                                Domoticz.Log(f"✅ Created light switch: {device_name} Light (Unit {unit})")
                        unit = self._next_unit(unit)

                        # Color temperature selector
                        if "temp_value" in self.status_cache.get(device_id, {}):
                            temp_id = device_id + "_light_temp"
                            if not self._device_exists(temp_id):
                                Domoticz.Device(
                                    Name=f"{device_name} Light Temp",
                                    Unit=unit,
                                    TypeName="Selector Switch",
                                    Switchtype=18,
                                    Options={
                                        "LevelActions": "|||||",
                                        "LevelNames": "Blanc froid|Froid|Neutre|Chaud|Blanc chaud",
                                        "LevelOffHidden": "true",
                                        "SelectorStyle": "0"
                                    },
                                    DeviceID=temp_id
                                ).Create()
                                Domoticz.Log(f"✅ Created color temperature selector: {device_name} Light Temp (Unit {unit})")
                            unit = self._next_unit(unit)

                else:
                    # Default: create a switch
                    if not self._device_exists(device_id):
                        Domoticz.Device(Name=device_name, Unit=unit, TypeName="Switch",
                                        Switchtype=0, DeviceID=device_id).Create()
                    unit = self._next_unit(unit)

                # Best effort: one status fetch at init (optional).
                # If your quota is tight, you can comment this out.
                self.update_device_status(device_id)

                Domoticz.Log(f"✅ Device {device_name} initialized successfully")

            except Exception as e:
                Domoticz.Error(f"Error initializing device {device_id}: {str(e)}")
                import traceback
                Domoticz.Error(traceback.format_exc())

    def update_device_status(self, device_id):
        """Fetch status from Tuya cloud. Use sparingly."""
        if self.quota_exceeded:
            Domoticz.Debug("Skipping update_device_status (quota exceeded)")
            return

        try:
            status_response = self.tuya_request(f"/v1.0/devices/{device_id}/status", "GET")
            if not status_response.get("success"):
                if status_response.get("code") == 28841004:
                    self.quota_exceeded = True
                    Domoticz.Error("❌ Tuya quota exceeded - cannot update device status.")
                else:
                    Domoticz.Debug(f"Failed to get status for {device_id}: {status_response}")
                return

            status_list = status_response.get("result", [])
            status_map = {item["code"]: item["value"] for item in status_list if "code" in item}

            self.status_cache[device_id] = status_map
            self.apply_cached_status_to_domoticz(device_id)

        except Exception as e:
            Domoticz.Debug(f"Error updating status for {device_id}: {str(e)}")

    # -------------------------
    # Send commands
    # -------------------------
    def send_commands(self, device_id, commands):
        """Send commands to device (single API call) and update Domoticz/cache only on success."""
        try:
            self.get_token()

            body = {"commands": commands}
            response = self.tuya_request(f"/v1.0/devices/{device_id}/commands", "POST", body)

            if response.get("success"):
                Domoticz.Log(f"✅ Command sent successfully to {device_id}")

                # Update local cache based on commands (optimistic post-success)
                cache = self.status_cache.setdefault(device_id, {})
                for cmd in commands:
                    code = cmd.get("code")
                    value = cmd.get("value")
                    if code is not None:
                        cache[code] = value

                # Apply cached state to Domoticz UI
                self.apply_cached_status_to_domoticz(device_id)

                # If quota was previously marked exceeded, clear it on success
                if self.quota_exceeded:
                    Domoticz.Log("✅ Quota appears restored (command succeeded)")
                    self.quota_exceeded = False
                return

            # Error path
            if response.get("code") == 28841004:
                self.quota_exceeded = True
                Domoticz.Error("❌ Tuya quota exceeded - cannot send command.")
            else:
                Domoticz.Error(f"Failed to send command: {response}")

        except Exception as e:
            msg = str(e)
            if "28841004" in msg or "quota" in msg.lower():
                self.quota_exceeded = True
                Domoticz.Error("❌ Tuya quota exceeded - cannot send command.")
            else:
                Domoticz.Error(f"Error sending command: {msg}")

    # -------------------------
    # Helpers
    # -------------------------
    def apply_cached_status_to_domoticz(self, device_id):
        """Update Domoticz devices from local status_cache (no cloud calls)."""
        status_map = self.status_cache.get(device_id, {})
        if not isinstance(status_map, dict):
            return

        for unit in Devices:
            dev = Devices[unit]
            full_id = dev.DeviceID
            base_id = full_id.split('_')[0]
            if base_id != device_id:
                continue

            # Fan main switch
            if full_id == device_id:
                switch_on = bool(status_map.get("switch", False))
                dev.Update(nValue=1 if switch_on else 0, sValue="On" if switch_on else "Off")
                continue

            # Fan speed dimmer
            if "_speed" in full_id:
                switch_on = bool(status_map.get("switch", False))
                fan_speed = status_map.get("fan_speed", 0)
                try:
                    fan_speed = int(fan_speed)
                except Exception:
                    fan_speed = 0

                if switch_on and fan_speed > 0:
                    percentage = round((fan_speed / 6) * 100)
                    dev.Update(nValue=2, sValue=str(percentage))
                else:
                    dev.Update(nValue=0, sValue="0")
                continue

            # Fan direction (On=Hiver reverse, Off=Été forward)
            if "_direction" in full_id:
                direction = status_map.get("fan_direction", "forward")
                is_reverse = (direction == "reverse")
                dev.Update(nValue=1 if is_reverse else 0, sValue="On" if is_reverse else "Off")
                continue

            # Light switch/dimmer
            if "_light" in full_id and "_light_temp" not in full_id:
                is_on = status_map.get("light", False)
                bright = status_map.get("bright_value", 0)
                # normalize boolean
                if isinstance(is_on, str):
                    is_on = is_on.lower() in ["true", "1", "on"]
                elif isinstance(is_on, (int, float)):
                    is_on = bool(is_on)

                is_dimmer = hasattr(dev, 'Type') and dev.Type == 244
                if is_dimmer:
                    try:
                        bright = int(bright)
                    except Exception:
                        bright = 0
                    light_on = is_on and bright > 0
                    dev.Update(nValue=2 if light_on else 0, sValue=str(bright))
                else:
                    dev.Update(nValue=1 if is_on else 0, sValue="On" if is_on else "Off")
                continue

            # Color temperature selector
            if "_light_temp" in full_id:
                temp = status_map.get("temp_value", 50)
                try:
                    temp = int(temp)
                except Exception:
                    temp = 50

                if temp <= 20:
                    level, svalue = 10, "Blanc froid"
                elif temp <= 40:
                    level, svalue = 20, "Froid"
                elif temp <= 60:
                    level, svalue = 30, "Neutre"
                elif temp <= 80:
                    level, svalue = 40, "Chaud"
                else:
                    level, svalue = 50, "Blanc chaud"

                dev.Update(nValue=level, sValue=svalue)
                continue

    def _device_exists(self, device_id):
        for u in Devices:
            if Devices[u].DeviceID == device_id:
                return True
        return False

    def _next_unit(self, unit):
        # find next free unit index
        unit += 1
        while unit in Devices:
            unit += 1
        return unit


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
            Domoticz.Debug("'" + x + "':'" + str(Parameters[x]) + "'")
    Domoticz.Debug("Device count: " + str(len(Devices)))
    for x in Devices:
        Domoticz.Debug("Device:           " + str(x) + " - " + str(Devices[x]))
        Domoticz.Debug("Device ID:       '" + str(Devices[x].ID) + "'")
        Domoticz.Debug("Device Name:     '" + Devices[x].Name + "'")
        Domoticz.Debug("Device nValue:    " + str(Devices[x].nValue))
        Domoticz.Debug("Device sValue:   '" + Devices[x].sValue + "'")
        Domoticz.Debug("Device LastLevel: " + str(Devices[x].LastLevel))
    return
