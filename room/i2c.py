"""Opens the Raspberry Pi I2C bus with smbus2 (pip) or the system smbus module."""


def open_bus(bus_nr):
    # Load the Linux driver only when a sensor needs the bus.
    try:
        from smbus2 import SMBus
    except ImportError:
        from smbus import SMBus

    return SMBus(bus_nr)
