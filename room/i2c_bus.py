"""Opens the Raspberry Pi I2C bus with smbus2 (pip) or the system smbus module.

Not called i2c.py on purpose: grovepi does "import i2c" and would load this file instead of its own.
"""


def open_bus(bus_nr):
    # Load the Linux driver only when a sensor needs the bus.
    try:
        from smbus2 import SMBus
    except ImportError:
        from smbus import SMBus

    return SMBus(bus_nr)
