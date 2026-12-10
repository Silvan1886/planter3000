# Planter 3000 – Plant Pi

The Plant Pi reads two GrovePi+ sensors every two seconds. It prints the readings locally and, with `--mqtt`, publishes them for room 1, plant 1.

| Sensor | MQTT topic | Example |
|---|---|---|
| Soil moisture (A0) | `planter3000/1/1/soilSensor` | `{"moisture": 50.0}` |
| Flame (D2, active low) | `planter3000/1/1/onFire` | `{"fire": false}` |

`moisture` is the percentage of the 10-bit input range, calculated as `round(raw * 100 / 1023, 1)`. It does not measure the percentage of water in the soil. [Seeed Studio](https://wiki.seeedstudio.com/Grove-Moisture_Sensor/) lists typical readings of 0–300 for dry soil, 300–700 for moist soil and 700–950 in water.

The Pi reports `online` or `offline` on `planter3000/status/plant`. It logs new `waterPlant` requests without operating a pump.
