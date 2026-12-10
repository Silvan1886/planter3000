# Planter 3000 – Plant Pi

The Plant Pi reads two GrovePi+ sensors every two seconds. It prints the readings locally and, with `--mqtt`, publishes them for room 1, plant 1.

| Sensor | MQTT topic | Example |
|---|---|---|
| Soil moisture (A0) | `planter3000/1/1/soilSensor` | `{"moisture": 50.0}` |
| Flame (D2, active low) | `planter3000/1/1/onFire` | `{"fire": false}` |

`moisture` is the percentage of the 10-bit input range, calculated as `round(raw * 100 / 1023, 1)`. It does not measure the percentage of water in the soil. [Seeed Studio](https://wiki.seeedstudio.com/Grove-Moisture_Sensor/) lists typical readings of 0–300 for dry soil, 300–700 for moist soil and 700–950 in water.

In MQTT mode, the Pi reports `online` or `offline` on `planter3000/status/plant`. A message such as `{"seconds": 3}` on `planter3000/1/1/waterPlant` drives the active-high pump driver on **D3** HIGH for three seconds, then LOW. D3 starts LOW and returns LOW on normal shutdown.

The Pi accepts positive durations up to 60 seconds. It ignores retained messages and requests received during watering. A new request after shutoff can start another run immediately. Connect D3 to the driver's control input and power the pump separately.

## Emulating additional plants

`emulate_plants.py` publishes synthetic soil moisture for the plants listed in its `PLANTS` constant and raises their moisture when a `waterPlant` command arrives. The default entries match the demo plants in `../server/config.json`.

```bash
python3 plant/emulate_plants.py
```

The emulator connects as the broker's `admin` user because it publishes for multiple rooms and plants. Adjust `PLANTS` and `server/config.json` together: a plant without a config entry still appears in the moisture graph, but it has no threshold line and receives no watering commands.
