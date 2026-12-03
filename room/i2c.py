"""Opens the Raspberry Pi I2C bus with smbus2 (pip) or the system smbus module."""

try:
    from smbus2 import SMBus
except ImportError:  # python3-smbus from apt
    from smbus import SMBus


def open_bus(bus_nr):
    return SMBus(bus_nr)
