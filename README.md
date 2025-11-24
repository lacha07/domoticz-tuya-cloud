# Domoticz Tuya Cloud API Plugin

Control your Tuya devices directly via Cloud API, without needing local keys or complex network configuration.

## Features

- ✅ **Direct Cloud API Integration** - No username/password required, only Access ID/Secret
- ✅ **No Local Key Needed** - Works without local network access
- ✅ **Automatic Token Management** - Handles authentication automatically
- ✅ **Multiple Device Types** - Supports fans, lights, switches, and more
- ✅ **Easy Configuration** - Simple setup through Domoticz UI

## Installation

### 1. Clone or Download

```bash
cd domoticz/plugins
git clone https://github.com/yourusername/domoticz-tuya-cloud TuyaCloud
```

Or download and extract to `domoticz/plugins/TuyaCloud/`

### 2. Restart Domoticz

```bash
sudo service domoticz restart
```

### 3. Add Hardware

1. Go to **Setup** → **Hardware**
2. Enter a **Name** for the hardware
3. Select **Type**: `Tuya Cloud API`
4. Fill in the configuration (see below)
5. Click **Add**

## Configuration

### Get Your Tuya Cloud Credentials

1. Go to [Tuya IoT Platform](https://iot.tuya.com/)
2. Log in or create an account
3. Go to **Cloud** → **Development**
4. Create a new project or use an existing one
5. Note your **Access ID** and **Access Secret**
6. Make sure your devices are linked to this project

### Plugin Configuration

- **Access ID**: Your Tuya Cloud Access ID (from IoT Platform)
- **Access Secret**: Your Tuya Cloud Access Secret
- **Endpoint**: Select your region:
  - Europe: `https://openapi.tuyaeu.com`
  - America: `https://openapi.tuyaus.com`
  - China: `https://openapi.tuyacn.com`
  - India: `https://openapi.tuyain.com`
- **Device IDs**: Comma-separated list of device IDs (e.g., `device1,device2,device3`)
- **Debug**: Enable for detailed logging

### Finding Your Device IDs

Use the included test script to find your device IDs:

```bash
python3 test_devices.py
```

Or check in the Tuya IoT Platform under **Devices**.

## Supported Devices

### ⚠️ Current Status

**Fully Supported:**
- ✅ **Fans (`fs` category)** - Complete support with:
  - On/Off switch
  - Speed control (6 speeds via dimmer 0-100%)
  - Direction control (Hiver/Été)
  - Integrated light (if available)
  - Color temperature control (if available)
  - Automatic status sync from remote control

- ✅ **Lights (`dj`, `dd` categories)** - Full support:
  - On/Off switch
  - Dimming control (if supported)
  - Automatic status sync

**Limited Support:**
- ⚠️ **Other device types** - Basic support:
  - Will be created as a simple On/Off switch
  - Control and status sync may not work correctly
  - **The plugin is extensible** - you can add support for other device types by modifying the `onCommand` and `update_device_status` functions in `plugin.py`

### Contributing Device Support

The plugin architecture makes it easy to add support for new device types. If you need support for a specific device category:

1. **Check the device category**: Use the Tuya API to get device info and note the `category` field
2. **Add device creation**: In `initialize_devices()`, add a condition for your device category to create appropriate Domoticz devices
3. **Add command handling**: In `onCommand()`, add logic to handle commands for your device type
4. **Add status updates**: In `update_device_status()`, add logic to sync device status from Tuya Cloud

**Example**: To add support for a new device category `"xx"`:
- Add `elif category == "xx":` in `initialize_devices()` 
- Add command handling in `onCommand()` based on device ID
- Add status update logic in `update_device_status()`

Pull requests are welcome! See [CONTRIBUTING.md](CONTRIBUTING.md) for guidelines.

## Usage

Once configured, your Tuya devices will appear in Domoticz:
- **Switches**: Simple On/Off control
- **Dimmers**: On/Off + brightness control
- **Fans**: Speed control (Low/Medium/High)
- **Combo devices**: Separate controls for fan and light

## Troubleshooting

### Devices not appearing

1. Check that Device IDs are correct
2. Verify Access ID/Secret are valid
3. Enable Debug mode and check logs
4. Ensure devices are linked to your Cloud project

### "Permission denied" errors

- Check that your Cloud project has the necessary API permissions enabled
- Go to IoT Platform → API → Authorization

### Connection errors

- Verify you selected the correct endpoint for your region
- Check firewall settings
- Ensure Domoticz can access the internet

## Development

### Testing Locally

```bash
# Test your Tuya credentials
python3 test_tuya.py

# Find your devices
python3 find_devices.py
```

### Debug Mode

Enable Debug in the hardware configuration to see detailed logs in Domoticz.

## Contributing

Contributions are welcome! Please:
1. Fork the repository
2. Create a feature branch
3. Make your changes
4. Submit a pull request

## License

MIT License - see LICENSE file

## Credits

Created by the community.

Based on Tuya Cloud API documentation and Domoticz plugin framework.

## Support

- Report issues on [GitHub Issues](https://github.com/yourusername/domoticz-tuya-cloud/issues)
- For Tuya API questions, see [Tuya Developer Documentation](https://developer.tuya.com/)
- For Domoticz help, visit [Domoticz Forum](https://www.domoticz.com/forum/)

