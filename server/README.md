# Planter 3000 – Server Pi

Runs on **Violet (172.16.33.30)**. Receives all sensor data from the broker on Rot, sends
`waterPlant` commands when a plant is too dry and exports metrics to Prometheus/Grafana.
Topics, payloads, `config.json` and the Prometheus/Grafana setup are described in the
[main README](../README.md#server-setup).

| File | Purpose |
|---|---|
| `main.py` | MQTT client, watering decision |
| `telemetry.py` | Metrics export to Prometheus (OTLP) |
| `config.json` | Broker login, rooms, plants and moisture thresholds |
| `planter-server.service` | systemd service |
| `requirements.txt` | Python packages |

## Setup

**1. Clone the repo on the Pi** (`ssh pi@172.16.33.30`):

```bash
git clone https://github.com/Silvan1886/planter3000.git ~/planter3000
```

If `git` is missing: `sudo apt install -y git` (on Raspbian Buster first apply the package source fix
from [../broker/README.md](../broker/README.md#troubleshooting)).
If `~/planter3000` already exists from an earlier copy, rename it first: `mv ~/planter3000 ~/planter3000.old`.

**2. Create the venv and install the Python packages** (on the Pi):

```bash
cd ~/planter3000/server
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
```

The OpenTelemetry packages need Python 3.8 or newer (`python3 --version`).

**3. Test** (Ctrl+C to stop):

```bash
.venv/bin/python main.py
```

Prometheus and Grafana run separately, see the [main README](../README.md#server-setup).
The server keeps working without them, only the metrics are missing.

## Service

`planter-server.service` expects the code in `/home/pi/planter3000/server` and the venv in
`/home/pi/planter3000/server/.venv`. Adjust the paths in the file if yours differ.

**Standard setup: the service starts automatically at boot.** After installing the service file
(step 1), always enable it (step 2): `sudo systemctl enable --now planter-server`.

### 1. Start the service

Install the service file (once, and again whenever it changes):

```bash
cd ~/planter3000/server
sudo cp planter-server.service /etc/systemd/system/
sudo systemctl daemon-reload
```

Start and stop it by hand (for example while testing):

```bash
sudo systemctl start planter-server
sudo systemctl stop planter-server
sudo systemctl status planter-server
journalctl -u planter-server -f        # live log, Ctrl+C to exit
```

### 2. Start automatically at boot

This is the normal state on all Planter 3000 Pis. Use `disable` only temporarily, and enable it again afterwards.

```bash
sudo systemctl enable planter-server         # start at every boot
sudo systemctl enable --now planter-server   # start at every boot and start it right now
sudo systemctl disable planter-server        # no longer start at boot
systemctl is-enabled planter-server          # check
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
   ~/planter3000/server/.venv/bin/pip install -r ~/planter3000/server/requirements.txt
   ```
3. If `planter-server.service` changed: copy it again and run `sudo systemctl daemon-reload` (see step 1).
4. Restart:
   ```bash
   sudo systemctl restart planter-server
   journalctl -u planter-server -f
   ```

Changes to `config.json` (e.g. thresholds) also need a restart.
