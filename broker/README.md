# Planter 3000 – MQTT Broker

Mosquitto broker on **Rot (172.16.33.53)**. All other Pis connect to it as MQTT clients on port `1883`.

| File | Installed on the Pi as | Purpose |
|---|---|---|
| `planter3000.conf` | `/etc/mosquitto/conf.d/planter3000.conf` | Listener, authentication, ACL, logging |
| `acl` | `/etc/mosquitto/acl` | Which user may read/write which topic |
| `setup.sh` | – | Installs mosquitto, copies the files, creates the users, starts and tests the broker |

## Users

Every Pi logs in with its own user. Password for all: `planter`.

| User | Pi | Allowed |
|---|---|---|
| `admin` | Rot (broker) | read/write everything (debugging) |
| `server` | Violet | read `planter3000/#`, write `planter3000/+/+/waterPlant` |
| `room` | Schwarz 1 | write `planter3000/1/roomSensorData` |
| `plant` | Schwarz 2 | write `planter3000/1/+/soilSensor`, `planter3000/1/+/onFire`, read `planter3000/1/+/waterPlant` |
| all | – | write own status `planter3000/status/<user>` (`online` / `offline`, retained, Last Will) |

Anything not listed in `acl` is denied.

## Setup

**1. Clone the repo on the Pi** (`ssh pi@172.16.33.53`):

```bash
git clone https://github.com/Silvan1886/planter3000.git ~/planter3000
```

If `git` is missing: `sudo apt install -y git` (on Raspbian Buster first apply the package source fix
from [Troubleshooting](#troubleshooting)).
If `~/planter3000` already exists from an earlier copy, rename it first: `mv ~/planter3000 ~/planter3000.old`.

**2. Run the setup script on the Pi:**

```bash
cd ~/planter3000/broker
sudo bash setup.sh
```

The script ends with a self-test that prints `OK`, then shows that the broker listens on `0.0.0.0:1883`.
Run it again after every change to `planter3000.conf` or `acl`.

To use a different password: `sudo PLANTER_PASSWORD=<pw> bash setup.sh`

## Test

On the broker, watch all traffic:

```bash
mosquitto_sub -h localhost -u admin -P planter -t '#' -v
```

From another Pi (needs `sudo apt install mosquitto-clients`):

```bash
# Plant Pi: allowed -> appears in the subscriber
mosquitto_pub -h 172.16.33.53 -u plant -P planter -t planter3000/1/1/soilSensor -m '{"moisture": 42}'

# Plant Pi: not allowed -> does NOT appear (ACL denies it)
mosquitto_pub -h 172.16.33.53 -u plant -P planter -t planter3000/1/1/waterPlant -m '{"seconds": 3}'

# Wrong password -> "Connection error: Not authorized"
mosquitto_pub -h 172.16.33.53 -u plant -P wrong -t planter3000/test -m x
```

From Python (`pip install paho-mqtt`):

```python
import paho.mqtt.client as mqtt

client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id="planter-plant")
client.username_pw_set("plant", "planter")
client.will_set("planter3000/status/plant", "offline", qos=0, retain=True)
client.connect("172.16.33.53", 1883, keepalive=30)
client.publish("planter3000/status/plant", "online", qos=0, retain=True)
```

## Service

The broker runs as the system service `mosquitto`. `setup.sh` installs it and already
enables the start at boot, so after a reboot the broker is running without doing anything.
You do **not** need to run `setup.sh` again to start it.

### 1. Start the service

```bash
sudo systemctl start mosquitto
sudo systemctl stop mosquitto
sudo systemctl restart mosquitto
sudo systemctl status mosquitto                # "active (running)"
sudo tail -f /var/log/mosquitto/mosquitto.log  # live log (connects, disconnects, ACL denials)
sudo journalctl -u mosquitto -n 30             # error messages if it does not start
sudo ss -tlnp | grep 1883                      # is it listening?
```

### 2. Start automatically at boot

Already done by `setup.sh`. This is the normal state on all Planter 3000 Pis: the broker must
start at boot, otherwise no other Pi can connect. Use `disable` only temporarily, and enable it again afterwards:

```bash
sudo systemctl enable mosquitto         # start at every boot
sudo systemctl enable --now mosquitto   # start at every boot and start it right now
sudo systemctl disable mosquitto        # no longer start at boot
systemctl is-enabled mosquitto          # check
```

### 3. After a code update

The broker has no Python code, only `planter3000.conf`, `acl` and the users in `setup.sh`.

1. Pull the new code on the Pi:
   ```bash
   cd ~/planter3000
   git pull
   ```
   If `git pull` refuses because of local changes on the Pi, discard them with `git checkout -- .`
   (or keep them with `git stash`) and pull again. Make permanent changes in the repo, not on the Pi.
2. Run the setup script again. It installs the new files, recreates the users and restarts the broker:
   ```bash
   cd ~/planter3000/broker
   sudo bash setup.sh
   ```
   Users that were added by hand on the Pi are removed, because the password file is recreated.

If only `acl` changed, this is enough instead of step 2:

```bash
sudo install -o mosquitto -g mosquitto -m 600 ~/planter3000/broker/acl /etc/mosquitto/acl
sudo systemctl restart mosquitto
```

## Troubleshooting

| Symptom | Cause / fix |
|---|---|
| `Connection refused` from other Pis | Broker not running or `listener 1883 0.0.0.0` missing → run `setup.sh` again |
| Connection times out, but ping works | Port 1883 blocked in the network |
| `Not authorized` | Wrong user/password |
| Connected, but messages don't arrive | ACL denies the topic (MQTT 3.1.1 drops it silently) → check `acl` and the broker log |
| Broker doesn't start after a change | Typo in `planter3000.conf`/`acl` → `journalctl -u mosquitto -n 30` |
| Two clients keep disconnecting each other | Same `client_id` used twice → make it unique per Pi |
| `bash: ./setup.sh: Permission denied` | File not executable after copying → `sudo bash setup.sh` |
| `apt-get update`: `raspbian.raspberrypi.org ... 404 Not Found` | Raspbian Buster is end-of-life → `setup.sh` switches to `legacy.raspbian.org` automatically (manually: `sudo sed -i 's#raspbian.raspberrypi.org#legacy.raspbian.org#g' /etc/apt/sources.list`) |
| `setup.sh: $'\r': command not found` | File has Windows line endings → `sed -i 's/\r$//' setup.sh acl planter3000.conf` |
