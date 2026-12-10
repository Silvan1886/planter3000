# Planter 3000 – Plant Pi

The Plant Pi reads two GrovePi+ sensors every two seconds. It prints the readings locally and, with `--mqtt`, publishes them for room 1, plant 1.

| Sensor | MQTT topic | Example |
|---|---|---|
| Soil moisture (A0) | `planter3000/1/1/soilSensor` | `{"moisture": 50.0}` |
| Flame (D2, active low) | `planter3000/1/1/onFire` | `{"fire": false}` |

`moisture` is the percentage of the 10-bit input range, calculated as `round(raw * 100 / 1023, 1)`. It does not measure the percentage of water in the soil. [Seeed Studio](https://wiki.seeedstudio.com/Grove-Moisture_Sensor/) lists typical readings of 0–300 for dry soil, 300–700 for moist soil and 700–950 in water.

In MQTT mode, the Pi reports `online` or `offline` on `planter3000/status/plant`. A message such as `{"seconds": 3}` on `planter3000/1/1/waterPlant` drives the active-high pump driver on **D3** HIGH for three seconds, then LOW. D3 starts LOW and returns LOW on normal shutdown.

The Pi accepts positive durations up to 60 seconds. It ignores retained messages and requests received during watering. A new request after shutoff can start another run immediately. Connect D3 to the driver's control input and power the pump separately.

## Setup

Runs on **Schwarz 2 (172.16.32.170)**.

**1. Clone the repo on the Pi** (`ssh pi@172.16.32.170`):

```bash
git clone https://github.com/Silvan1886/planter3000.git ~/planter3000
```

If `git` is missing: `sudo apt install -y git` (on Raspbian Buster first apply the package source fix
from [../broker/README.md](../broker/README.md#troubleshooting)).
If `~/planter3000` already exists from an earlier copy, rename it first: `mv ~/planter3000 ~/planter3000.old`.

**2. Install the Python packages** into the lab venv (`grovepi` is already installed there):

```bash
cd ~/planter3000/plant
source ~/venv_iot1/bin/activate
pip install -r requirements.txt
```

**3. Test** (Ctrl+C to stop):

```bash
python plant.py            # read sensors and print only, no MQTT, no pump
python plant.py --mqtt     # publish to the broker and react to waterPlant commands
python plant.py --simulate # one sample per sensor, no hardware needed
```

**4. Run it as a service and enable autostart:** see [Service](#service) below.

## Service

`planter-plant.service` expects the code in `/home/pi/planter3000/plant` and the lab venv in `/home/pi/venv_iot1`.
Adjust the paths in the file if yours differ.

**Standard setup: the service starts automatically at boot.** After installing the service file
(step 1), always enable it (step 2): `sudo systemctl enable --now planter-plant`.

### 1. Start the service

Install the service file (once, and again whenever it changes):

```bash
cd ~/planter3000/plant
sudo cp planter-plant.service /etc/systemd/system/
sudo systemctl daemon-reload
```

Start and stop it by hand (for example while testing):

```bash
sudo systemctl start planter-plant
sudo systemctl stop planter-plant
sudo systemctl status planter-plant
journalctl -u planter-plant -f        # live log, Ctrl+C to exit
```

### 2. Start automatically at boot

This is the normal state on all Planter 3000 Pis. Use `disable` only temporarily, and enable it again afterwards.

```bash
sudo systemctl enable planter-plant         # start at every boot
sudo systemctl enable --now planter-plant   # start at every boot and start it right now
sudo systemctl disable planter-plant        # no longer start at boot
systemctl is-enabled planter-plant          # check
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
   source ~/venv_iot1/bin/activate && pip install -r ~/planter3000/plant/requirements.txt
   ```
3. If `planter-plant.service` changed: copy it again and run `sudo systemctl daemon-reload` (see step 1).
4. Restart:
   ```bash
   sudo systemctl restart planter-plant
   journalctl -u planter-plant -f
   ```

The service starts `plant.py --mqtt`. Stopping or restarting it switches the pump (D3) off.
If you run it by hand instead (`python plant.py --mqtt`), stop it with Ctrl+C and start it again.

## Emulating additional plants

`emulate_plants.py` publishes synthetic soil moisture for the plants listed in its `PLANTS` constant and raises their moisture when a `waterPlant` command arrives. The default entries match the demo plants in `../server/config.json`.

```bash
python3 plant/emulate_plants.py
```

The emulator connects as the broker's `admin` user because it publishes for multiple rooms and plants. Adjust `PLANTS` and `server/config.json` together: a plant without a config entry still appears in the moisture graph, but it has no threshold line and receives no watering commands.
