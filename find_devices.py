#!/usr/bin/env python3
"""
Script to help find your Tuya device IDs for the Domoticz plugin
"""

import time
import hashlib
import hmac
import json
import urllib.request
import urllib.error

# CONFIGURATION - ENTER YOUR CREDENTIALS
ACCESS_ID = "YOUR_ACCESS_ID"
ACCESS_SECRET = "YOUR_ACCESS_SECRET"
ENDPOINT = "https://openapi.tuyaeu.com"  # Change to your region

def tuya_request(access_id, access_secret, endpoint, path, method="GET", body=None, token=None):
    """Make authenticated request to Tuya API"""
    now = int(time.time() * 1000)
    t = str(now)
    
    body_str = "" if not body else json.dumps(body, separators=(',', ':'))
    body_hash = hashlib.sha256(body_str.encode('utf-8')).hexdigest()
    string_to_sign = f"{method}\n{body_hash}\n\n{path}"
    
    if token:
        sign_string = access_id + token + t + string_to_sign
    else:
        sign_string = access_id + t + string_to_sign
    
    sign = hmac.new(
        access_secret.encode('utf-8'),
        sign_string.encode('utf-8'),
        hashlib.sha256
    ).hexdigest().upper()
    
    headers = {
        "client_id": access_id,
        "t": t,
        "sign": sign,
        "sign_method": "HMAC-SHA256",
        "Content-Type": "application/json"
    }
    
    if token:
        headers["access_token"] = token
    
    url = endpoint + path
    
    try:
        req = urllib.request.Request(url, headers=headers, method=method)
        if body_str:
            req.data = body_str.encode('utf-8')
        
        with urllib.request.urlopen(req, timeout=10) as response:
            data = response.read().decode('utf-8')
            return json.loads(data)
            
    except urllib.error.URLError as e:
        return {"success": False, "error": str(e)}

def main():
    print("="*60)
    print("TUYA DEVICE FINDER")
    print("="*60)
    print()
    
    if ACCESS_ID == "YOUR_ACCESS_ID":
        print("⚠️  Please edit this script and enter your Access ID and Secret!")
        print()
        print("Get them from: https://iot.tuya.com/")
        return
    
    # Get token
    print("🔑 Getting access token...")
    token_response = tuya_request(ACCESS_ID, ACCESS_SECRET, ENDPOINT, "/v1.0/token?grant_type=1", "GET")
    
    if not token_response.get("success"):
        print(f"❌ Failed to get token: {token_response}")
        return
    
    token = token_response["result"].get("access_token")
    print(f"✅ Token obtained\n")
    
    # Try to get devices (note: may require special permissions)
    print("📡 Searching for devices...")
    print("   Note: If you get permission errors, you may need to add")
    print("   Device Management permissions in Tuya IoT Platform.\n")
    
    # Get UID first
    uid = token_response["result"].get("uid")
    
    # Try different endpoints
    endpoints = [
        f"/v1.0/users/{uid}/devices" if uid else None,
        "/v1.0/iot-03/devices",
        "/v1.0/devices"
    ]
    
    devices = []
    for endpoint in endpoints:
        if not endpoint:
            continue
        
        print(f"   Trying {endpoint}...")
        response = tuya_request(ACCESS_ID, ACCESS_SECRET, ENDPOINT, endpoint, "GET", token=token)
        
        if response.get("success") and response.get("result"):
            devices = response.get("result") if isinstance(response.get("result"), list) else []
            if devices:
                print(f"   ✅ Found {len(devices)} device(s)!\n")
                break
        else:
            print(f"   ❌ {response.get('msg', 'Failed')}")
    
    if not devices:
        print("\n⚠️  No devices found or permission denied.")
        print("\n💡 You can also find device IDs in Tuya IoT Platform:")
        print("   Go to: Devices → All Devices")
        print("   Copy the Device ID from there")
        return
    
    # Display devices
    print("="*60)
    print("FOUND DEVICES")
    print("="*60)
    print()
    
    device_ids = []
    for i, device in enumerate(devices, 1):
        device_id = device.get("id")
        name = device.get("name", "Unnamed")
        model = device.get("model", "Unknown")
        category = device.get("category", "unknown")
        online = device.get("online", False)
        
        print(f"Device {i}:")
        print(f"  Name: {name}")
        print(f"  ID: {device_id}")
        print(f"  Model: {model}")
        print(f"  Category: {category}")
        print(f"  Online: {'Yes' if online else 'No'}")
        print()
        
        device_ids.append(device_id)
    
    # Show configuration for Domoticz
    print("="*60)
    print("CONFIGURATION FOR DOMOTICZ")
    print("="*60)
    print()
    print("Copy this into the 'Device IDs' field in Domoticz:")
    print()
    print(",".join(device_ids))
    print()

if __name__ == "__main__":
    main()

