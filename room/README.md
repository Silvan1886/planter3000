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
| `i2c_bus.py` | Opens the I2C bus (`smbus2` or system `smbus`). Must not be called `i2c.py`, that name is taken by grovepi |
| `planter-room.service` | systemd service: start at boot, restart on crash |
| `requirements.txt` | Python packages |

## MQTT

| Topic | Content |
|---|---|
| `planter3000/1/roomSensorData` | Sensor data (JSON, QoS 0), every second (`PUBLISH_INTERVAL_S` in `config.py`) |
| `planter3000/status/room` | `online` / `offline` (QoS 0, retained, Last Will) |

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
| `timestamp` | ISO 8601, UTC | Measurement time (UTC) |

- If a sensor fails or is unplugged, its value is `null`; the other values are still published.
  The sensor is re-initialized automatically on the next cycle.
- The room number is not in the message, it is part of the topic (`planter3000/1/...`).

## Setup

**1. Enable I2C** (once): `sudo raspi-config` → Interface Options → I2C → Enable, then reboot.
Check that all three I2C devices are found:

```bash
sudo apt install -y i2c-tools   # if i2cdetect is missing
sudo i2cdetect -y -a 7
# 04 = GrovePi, 60 = SI1145, 76 (or 77) = BME280
```

The lab image runs the GrovePi on bus 7 (software I2C, `dtoverlay=i2c-gpio,bus=7` in
`/boot/firmware/config.txt`), so the room code reads the sensors on bus 7 as well
(`I2C_BUS` in `config.py`). On a Pi without bus 7 use `i2cdetect -y -a 1`.
`-a` is needed to see the GrovePi at 0x04.

On Raspbian Buster, `apt` first needs the package source fix from
[../broker/README.md](../broker/README.md#troubleshooting) (`legacy.raspbian.org`).

**2. Clone the repo on the Pi** (`ssh pi@172.16.32.187`):

```bash
git clone https://github.com/Silvan1886/planter3000.git ~/planter3000
```

If `git` is missing: `sudo apt install -y git` (on Raspbian Buster first apply the package source fix
from [../broker/README.md](../broker/README.md#troubleshooting)).
If `~/planter3000` already exists from an earlier copy, rename it first: `mv ~/planter3000 ~/planter3000.old`.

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

**5. Run it as a service and enable autostart:** see [Service](#service) below.

## Service

`planter-room.service` expects the code in `/home/pi/planter3000/room` and the lab venv in `/home/pi/venv_iot1`.
Adjust the paths in the file if yours differ.

**Standard setup: the service starts automatically at boot.** After installing the service file
(step 1), always enable it (step 2): `sudo systemctl enable --now planter-room`.

### 1. Start the service

Install the service file (once, and again whenever it changes):

```bash
cd ~/planter3000/room
sudo cp planter-room.service /etc/systemd/system/
sudo systemctl daemon-reload
```

Start and stop it by hand (for example while testing):

```bash
sudo systemctl start planter-room
sudo systemctl stop planter-room
sudo systemctl status planter-room
journalctl -u planter-room -f        # live log, Ctrl+C to exit
```

### 2. Start automatically at boot

This is the normal state on all Planter 3000 Pis. Use `disable` only temporarily, and enable it again afterwards.

```bash
sudo systemctl enable planter-room         # start at every boot
sudo systemctl enable --now planter-room   # start at every boot and start it right now
sudo systemctl disable planter-room        # no longer start at boot
systemctl is-enabled planter-room          # check
```

The service is also restarted automatically 10 s after a crash.

### 3. After a code update

1. Pull the new code on the Pi:
   ```bash
   cd ~/planter3000
   git pull
   ```
   If `git pull` refuses because of local changes on the Pi, discard them with `git checkout -- .`
   (or keep them with `git stash`) and pull again. Make permanent changes in the repo, not on the Pi.
2. If `requirements.txt` changed:
   ```bash
   source ~/venv_iot1/bin/activate && pip install -r ~/planter3000/room/requirements.txt
   ```
3. If `planter-room.service` changed: copy it again and run `sudo systemctl daemon-reload` (see step 1).
4. Restart:
   ```bash
   sudo systemctl restart planter-room
   journalctl -u planter-room -f
   ```

If you run it by hand instead (`python room_pi.py`), stop it with Ctrl+C and start it again.

## Troubleshooting

| Symptom | Cause / fix |
|---|---|
| `bme280: BME280 not found` / `si1145: ... part id 0x00` | Sensor not on an I2C port, or I2C disabled → check with `sudo i2cdetect -y -a 7` |
| `dht22: no valid DHT reading on D2` | Sensor not on D2, or wrong type (`DHT_MODULE_TYPE` in `config.py`: 0 = blue DHT11, 1 = white DHT22) |
| `No module named 'grovepi'` | venv not active → `source ~/venv_iot1/bin/activate` |
| `broker refused connection: 5` / `Not authorized` | Wrong MQTT user/password in `config.py` |
| `broker not reachable yet` | Broker down or not reachable → `ping 172.16.33.53`; the script keeps retrying |
| Data arrives but the server ignores it | Topic not allowed by the broker ACL → check `../broker/acl` |
