# Contributing to Domoticz Tuya Cloud Plugin

Thank you for your interest in contributing! This plugin aims to make Tuya device integration with Domoticz as simple as possible.

## How to Contribute

### Reporting Bugs

If you find a bug, please [create an issue](https://github.com/yourusername/domoticz-tuya-cloud/issues/new) with:
- Domoticz version
- Plugin version
- Device type and model
- Error logs (enable Debug mode)
- Steps to reproduce

### Suggesting Features

We welcome feature requests! Please:
- Check existing issues first
- Describe the use case
- Explain why it would be useful

### Code Contributions

1. **Fork the repository**
2. **Create a feature branch**: `git checkout -b feature/awesome-feature`
3. **Make your changes**
4. **Test thoroughly**
5. **Commit**: `git commit -m 'Add awesome feature'`
6. **Push**: `git push origin feature/awesome-feature`
7. **Create a Pull Request**

### Coding Guidelines

- Follow PEP 8 style guide
- Add comments for complex logic
- Test with real Tuya devices if possible
- Update README if adding new features

### Testing

Before submitting:
1. Test with real Tuya devices
2. Check logs for errors
3. Verify device states update correctly
4. Test all device types you modified

### Adding Device Types

To add support for a new device type:

1. Find the device category code (e.g., "fs" for fan, "dj" for light)
2. Get the device's data points (status codes)
3. Add handling in `initialize_devices()` and `onCommand()`
4. Test thoroughly
5. Update README with supported devices

Example:
```python
elif category == "kg":  # Switch
    if unit not in Devices:
        Domoticz.Device(Name=device_name, Unit=unit, TypeName="Switch", 
                      Switchtype=0, DeviceID=device_id).Create()
```

### Documentation

Help improve documentation:
- Fix typos
- Add examples
- Clarify confusing sections
- Translate to other languages

## Development Setup

```bash
# Clone your fork
git clone https://github.com/yourusername/domoticz-tuya-cloud
cd domoticz-tuya-cloud

# Test locally
python3 find_devices.py
python3 -m pytest tests/  # if you add tests
```

## Code of Conduct

- Be respectful and constructive
- Help others in issues
- Keep discussions on topic

## Questions?

Feel free to open an issue for questions or discussions!

Thank you for contributing! 🎉

