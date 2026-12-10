# Planter 3000 – Room Pi

Runs on **Schwarz 1 (172.16.32.187)**. Reads the room sensors on the GrovePi and publishes them
every second to the broker on Rot (see [../broker](../broker/README.md)).

## Hardware

| Sensor | Grove module | GrovePi port | Measures |
|---|---|---|---|
| DHT22 | Temperature & Humidity Sensor Pro (white) | **D2** | temperature, humidity |
| BME280 | Temp&Humi&Barometer Sensor | **I2C** (any of the I2C ports) | pressure (+ fallback for temperature, humidity) |
| SI1145 | Sunlight Sensor v1 | **I2C** (any of the I2C ports) | sunlight (UV index) |

The BME280 and SI1145 are I2C sensors and do **not** work on digital ports.
Shut the Pi down (`sudo halt`) before plugging sensors in or out.

## Files

| File | Purpose |
|---|---|
| `room_pi.py` | Main program: read sensors, publish to MQTT |
| `config.py` | Room number, interval, broker, MQTT user, ports, I2C addresses |
| `bme280.py`, `si1145.py` | Drivers for the two I2C sensors |
| `i2c.py` | Opens the I2C bus (`smbus2` or system `smbus`) |
| `planter-room.service` | systemd service: start at boot, restart on crash |
| `requirements.txt` | Python packages |

## MQTT

| Topic | Content |
|---|---|
| `planter3000/1/roomSensorData` | Sensor data (JSON, QoS 1), every second (`PUBLISH_INTERVAL_S` in `config.py`) |
| `planter3000/status/room` | `online` / `offline` (retained, Last Will) |

Payload example:

```json
{"temperature": 21.4, "humidity": 45.0, "sunlight": 0.03, "pressure": 963.42, "timestamp": "2026-12-03T14:33:01+00:00"}
```

| Field | Unit | Source |
|---|---|---|
| `temperature` | °C | DHT22 (BME280 if the DHT22 read fails) |
| `humidity` | % | DHT22 (BME280 if the DHT22 read fails) |
| `sunlight` | UV index (0–11+) | SI1145 – close to 0 indoors under lamps, only real daylight raises it |
| `pressure` | hPa | BME280 |
| `timestamp` | ISO 8601, UTC | Measurement time – messages queued during a broker outage keep their original time |

- If a sensor fails or is unplugged, its value is `null`; the other values are still published.
  The sensor is re-initialized automatically on the next cycle.
- The room number is not in the message, it is part of the topic (`planter3000/1/...`).

## Setup

**1. Enable I2C** (once): `sudo raspi-config` → Interface Options → I2C → Enable, then reboot.
Check that all three I2C devices are found:

```bash
sudo apt install -y i2c-tools   # if i2cdetect is missing
i2cdetect -y 1
# 04 = GrovePi, 60 = SI1145, 76 (or 77) = BME280
```

On Raspbian Buster, `apt` first needs the package source fix from
[../broker/README.md](../broker/README.md#troubleshooting) (`legacy.raspbian.org`).

**2. Copy the code to the Pi** (from the `planter3000` folder on your PC):

```bash
ssh pi@172.16.32.187 "mkdir -p ~/planter3000"
scp -r room pi@172.16.32.187:~/planter3000/
```

(or `git clone` the repo on the Pi to `~/planter3000`)

**3. Install the Python packages** into the lab venv (`grovepi` is already installed there):

```bash
cd ~/planter3000/room
source ~/venv_iot1/bin/activate
pip install -r requirements.txt
```

**4. Test:**

```bash
python room_pi.py --dry-run --once   # read sensors and print, no MQTT
python room_pi.py --once             # read once and publish
python room_pi.py                    # run forever (Ctrl+C to stop)
```

Watch the data arrive on the broker Pi:

```bash
mosquitto_sub -h localhost -u admin -P planter -t 'planter3000/#' -v
```

**5. Run as a service** (starts at boot, restarts after a crash):

```bash
sudo cp planter-room.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now planter-room
journalctl -u planter-room -f        # live log
```

The service expects the code in `/home/pi/planter3000/room` and the venv in `/home/pi/venv_iot1`.
Adjust the paths in `planter-room.service` if yours differ.

## Troubleshooting

| Symptom | Cause / fix |
|---|---|
| `bme280: BME280 not found` / `si1145: ... part id 0x00` | Sensor not on an I2C port, or I2C disabled → check with `i2cdetect -y 1` |
| `dht22: no valid DHT reading on D2` | Sensor not on D2, or wrong type (`DHT_MODULE_TYPE` in `config.py`: 0 = blue DHT11, 1 = white DHT22) |
| `No module named 'grovepi'` | venv not active → `source ~/venv_iot1/bin/activate` |
| `broker refused connection: 5` / `Not authorized` | Wrong MQTT user/password in `config.py` |
| `broker not reachable yet` | Broker down or not reachable → `ping 172.16.33.53`; the script keeps retrying |
| Data arrives but the server ignores it | Topic not allowed by the broker ACL → check `../broker/acl` |
