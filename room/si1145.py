"""Minimal driver for the Silicon Labs SI1145 (Grove - Sunlight Sensor v1).

Register setup follows the SI1145 datasheet / Adafruit + Seeed reference drivers.
The sensor measures continuously (autonomous mode), read() returns the latest values.
"""

import time

PART_ID = 0x45

REG_PART_ID = 0x00
REG_INT_CFG = 0x03
REG_IRQ_ENABLE = 0x04
REG_IRQ_MODE1 = 0x05
REG_IRQ_MODE2 = 0x06
REG_HW_KEY = 0x07
REG_MEAS_RATE0 = 0x08
REG_MEAS_RATE1 = 0x09
REG_UCOEF0 = 0x13
REG_PARAM_WR = 0x17
REG_COMMAND = 0x18
REG_IRQ_STATUS = 0x21
REG_ALS_VIS_DATA0 = 0x22
REG_ALS_IR_DATA0 = 0x24
REG_UV_INDEX0 = 0x2C

CMD_RESET = 0x01
CMD_PSALS_AUTO = 0x0F
CMD_PARAM_SET = 0xA0

PARAM_CHLIST = 0x01
PARAM_ALS_VIS_ADC_COUNTER = 0x10
PARAM_ALS_VIS_ADC_GAIN = 0x11
PARAM_ALS_VIS_ADC_MISC = 0x12
PARAM_ALS_IR_ADC_MUX = 0x0E
PARAM_ALS_IR_ADC_COUNTER = 0x1D
PARAM_ALS_IR_ADC_GAIN = 0x1E
PARAM_ALS_IR_ADC_MISC = 0x1F

CHLIST_EN_UV = 0x80
CHLIST_EN_ALS_IR = 0x20
CHLIST_EN_ALS_VIS = 0x10


class SI1145:
    def __init__(self, bus, address=0x60):
        self.bus = bus
        self.address = address

        part_id = bus.read_byte_data(address, REG_PART_ID)
        if part_id != PART_ID:
            raise OSError(f"no SI1145 at 0x{address:02x} (part id 0x{part_id:02x})")

        self._reset()

        # UV index coefficients (datasheet default)
        for i, value in enumerate((0x29, 0x89, 0x02, 0x00)):
            self._write(REG_UCOEF0 + i, value)

        self._set_param(PARAM_CHLIST, CHLIST_EN_UV | CHLIST_EN_ALS_IR | CHLIST_EN_ALS_VIS)

        # infrared: small IR photodiode, gain 1, 511 ADC clocks, high signal range
        self._set_param(PARAM_ALS_IR_ADC_MUX, 0x00)
        self._set_param(PARAM_ALS_IR_ADC_GAIN, 0x00)
        self._set_param(PARAM_ALS_IR_ADC_COUNTER, 0x70)
        self._set_param(PARAM_ALS_IR_ADC_MISC, 0x20)

        # visible: gain 1, 511 ADC clocks, high signal range
        self._set_param(PARAM_ALS_VIS_ADC_GAIN, 0x00)
        self._set_param(PARAM_ALS_VIS_ADC_COUNTER, 0x70)
        self._set_param(PARAM_ALS_VIS_ADC_MISC, 0x20)

        # measure automatically every 255 * 31.25 us = 8 ms
        self._write(REG_MEAS_RATE0, 0xFF)
        self._write(REG_COMMAND, CMD_PSALS_AUTO)
        time.sleep(0.05)

    def _write(self, reg, value):
        self.bus.write_byte_data(self.address, reg, value)

    def _read_u16(self, reg):
        lsb, msb = self.bus.read_i2c_block_data(self.address, reg, 2)
        return (msb << 8) | lsb

    def _set_param(self, param, value):
        self._write(REG_PARAM_WR, value)
        self._write(REG_COMMAND, CMD_PARAM_SET | param)

    def _reset(self):
        for reg in (
            REG_MEAS_RATE0,
            REG_MEAS_RATE1,
            REG_IRQ_ENABLE,
            REG_IRQ_MODE1,
            REG_IRQ_MODE2,
            REG_INT_CFG,
        ):
            self._write(reg, 0x00)
        self._write(REG_IRQ_STATUS, 0xFF)
        self._write(REG_COMMAND, CMD_RESET)
        time.sleep(0.01)
        self._write(REG_HW_KEY, 0x17)
        time.sleep(0.01)

    def read(self):
        """Returns dict with visible and infrared light (raw ADC counts) and the UV index."""
        return {
            "visible": self._read_u16(REG_ALS_VIS_DATA0),
            "infrared": self._read_u16(REG_ALS_IR_DATA0),
            "uv_index": round(self._read_u16(REG_UV_INDEX0) / 100.0, 2),
        }
