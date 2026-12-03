"""Minimal driver for the Bosch BME280 (Grove - Temp&Humi&Barometer Sensor).

Uses forced mode: every read() triggers one measurement, so the sensor
sleeps between readings and does not heat itself up.
Compensation formulas: BME280 datasheet, section 8.1 (floating point version).
"""

import time

CHIP_ID = 0x60

REG_CHIP_ID = 0xD0
REG_RESET = 0xE0
REG_CTRL_HUM = 0xF2
REG_STATUS = 0xF3
REG_CTRL_MEAS = 0xF4
REG_CONFIG = 0xF5
REG_DATA = 0xF7

# oversampling x1 for temperature, pressure and humidity, forced mode
CTRL_HUM = 0x01
CTRL_MEAS_FORCED = (0b001 << 5) | (0b001 << 2) | 0b01


def _u16(lsb, msb):
    return (msb << 8) | lsb


def _s16(lsb, msb):
    value = _u16(lsb, msb)
    return value - 0x10000 if value & 0x8000 else value


def _s12(value):
    return value - 0x1000 if value & 0x800 else value


def _s8(value):
    return value - 0x100 if value & 0x80 else value


class BME280:
    def __init__(self, bus, address=0x76):
        self.bus = bus
        self.address = address

        chip_id = bus.read_byte_data(address, REG_CHIP_ID)
        if chip_id != CHIP_ID:
            raise IOError("no BME280 at 0x{:02x} (chip id 0x{:02x})".format(address, chip_id))

        bus.write_byte_data(address, REG_RESET, 0xB6)
        time.sleep(0.01)
        self._read_calibration()
        bus.write_byte_data(address, REG_CONFIG, 0x00)  # no IIR filter
        bus.write_byte_data(address, REG_CTRL_HUM, CTRL_HUM)  # must be written before ctrl_meas

    def _read_calibration(self):
        c = self.bus.read_i2c_block_data(self.address, 0x88, 26)
        self.T1 = _u16(c[0], c[1])
        self.T2 = _s16(c[2], c[3])
        self.T3 = _s16(c[4], c[5])
        self.P1 = _u16(c[6], c[7])
        self.P2 = _s16(c[8], c[9])
        self.P3 = _s16(c[10], c[11])
        self.P4 = _s16(c[12], c[13])
        self.P5 = _s16(c[14], c[15])
        self.P6 = _s16(c[16], c[17])
        self.P7 = _s16(c[18], c[19])
        self.P8 = _s16(c[20], c[21])
        self.P9 = _s16(c[22], c[23])
        self.H1 = c[25]

        h = self.bus.read_i2c_block_data(self.address, 0xE1, 7)
        self.H2 = _s16(h[0], h[1])
        self.H3 = h[2]
        self.H4 = _s12((h[3] << 4) | (h[4] & 0x0F))
        self.H5 = _s12((h[5] << 4) | (h[4] >> 4))
        self.H6 = _s8(h[6])

    def read(self):
        """Returns dict with temperature [°C], humidity [%] and pressure [hPa]."""
        self.bus.write_byte_data(self.address, REG_CTRL_MEAS, CTRL_MEAS_FORCED)
        deadline = time.monotonic() + 0.1
        while self.bus.read_byte_data(self.address, REG_STATUS) & 0x08:  # measuring
            if time.monotonic() > deadline:
                raise IOError("BME280 measurement timeout")
            time.sleep(0.002)

        d = self.bus.read_i2c_block_data(self.address, REG_DATA, 8)
        adc_p = (d[0] << 12) | (d[1] << 4) | (d[2] >> 4)
        adc_t = (d[3] << 12) | (d[4] << 4) | (d[5] >> 4)
        adc_h = (d[6] << 8) | d[7]

        # temperature
        var1 = (adc_t / 16384.0 - self.T1 / 1024.0) * self.T2
        var2 = ((adc_t / 131072.0 - self.T1 / 8192.0) ** 2) * self.T3
        t_fine = var1 + var2
        temperature = t_fine / 5120.0

        # pressure
        var1 = t_fine / 2.0 - 64000.0
        var2 = var1 * var1 * self.P6 / 32768.0
        var2 = var2 + var1 * self.P5 * 2.0
        var2 = var2 / 4.0 + self.P4 * 65536.0
        var1 = (self.P3 * var1 * var1 / 524288.0 + self.P2 * var1) / 524288.0
        var1 = (1.0 + var1 / 32768.0) * self.P1
        if var1 == 0:
            raise IOError("BME280 invalid pressure calibration")
        p = 1048576.0 - adc_p
        p = (p - var2 / 4096.0) * 6250.0 / var1
        var1 = self.P9 * p * p / 2147483648.0
        var2 = p * self.P8 / 32768.0
        pressure = p + (var1 + var2 + self.P7) / 16.0  # Pa

        # humidity
        h = t_fine - 76800.0
        h = (adc_h - (self.H4 * 64.0 + self.H5 / 16384.0 * h)) * (
            self.H2 / 65536.0 * (1.0 + self.H6 / 67108864.0 * h * (1.0 + self.H3 / 67108864.0 * h))
        )
        h = h * (1.0 - self.H1 * h / 524288.0)
        humidity = min(max(h, 0.0), 100.0)

        return {
            "temperature_c": round(temperature, 2),
            "humidity_pct": round(humidity, 1),
            "pressure_hpa": round(pressure / 100.0, 2),
        }
