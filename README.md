Planter 3000: 

Raspberry Pis: 

| Pi        | Role           | IP address    | MAC address       | MQTT user | Setup & service |
|-----------|----------------|---------------|-------------------|-----------|-----------------|
| Rot       | MQTT Broker Pi | 172.16.33.53  | b8:27:eb:f2:be:e7 | admin     | [broker/README.md](broker/README.md) |
| Violet    | Server Pi      | 172.16.33.30  | b8:27:eb:51:a7:12 | server    | [server/README.md](server/README.md) |
| Schwarz 1 | Room Pi        | 172.16.32.187 | b8:27:eb:6b:fb:c2 | room      | [room/README.md](room/README.md) |
| Schwarz 2 | Plant Pi       | 172.16.32.170 | b8:27:eb:89:6b:85 | plant     | [plant/README.md](plant/README.md) |

Every Pi runs its part as a systemd service that is enabled at boot (`mosquitto`, `planter-server`, `planter-room`, `planter-plant`).

Basic idea: 
- Moisture sensors in the plant pot, and if there is too little moisture, a pump supplies water. 

- 1 Raspy per plant that controls the moisture sensor and pump
	Data is sent to the "server" via MQTT. 
	The server decides based on its data whether the plant needs water. 
	
- 1 Raspy per room that reads the humidity and temperature. 
	Data is also sent to the "server" via MQTT. 
	Data may influence the decision whether to water. 
	
- 1 "server" per installation that receives the data.
	Sends watering requests.
	Displays data in a web interface.
		Possibly vibe code or OpenTelemetry

- MQTT broker
	Mosquitto on Rot (172.16.33.53), port 1883
	Each Pi logs in with its own MQTT user, access rights per topic (ACL)
	Setup and configuration: see [broker/README.md](broker/README.md)

Material: 
- At least 4 Raspberry Pis
- 2x moisture sensor
- 2x pump + container
- 1x light sensor
- 1x temperature sensor
- 1x humidity sensor
	
	
MQTT topics

Sending data to the server: 
```
	planter3000/{roomNr}/{plantNr}/soilSensor
	planter3000/{roomNr}/{plantNr}/onFire
	planter3000/{roomNr}/roomSensorData
```

Status per Pi (online / offline, retained, Last Will): 
```
	planter3000/status/{mqttUser}
```

server subscribes to:
	
```
	planter3000/+/roomSensorData
	planter3000/+/+/soilSensor
	planter3000/+/+/onFire
	planter3000/status/+
```
	
	
Server sends data: 
	planter3000/{roomNr}/{plantNr}/waterPlant


Data format (MQTT payload)

All sensor payloads are a JSON object (UTF-8) with field names as keys and numbers (or booleans for `onFire`) as values:

```json
{"moisture": 42}
{"temperature": 21.3, "humidity": 36.9, "sunlight": 0.02, "pressure": 980.86, "timestamp": "2026-12-03T14:53:34+00:00"}
{"fire": true}
```

Numbers are taken as floats, booleans as 1/0; other values and payloads that are not JSON objects are discarded. Each field is exported as a gauge `planter3000_telemetry_{sensor}_{field}`, with the label `room` and – for plant topics – `plant`.

| Topic | Payload |
|---|---|
| `planter3000/{roomNr}/{plantNr}/soilSensor` | `moisture` as a percentage of the measuring range (raw value × 100 / 1023). [Plant Pi](plant/README.md) |
| `planter3000/{roomNr}/roomSensorData` | JSON with any numeric fields (e.g. `temperature`, `humidity`) |
| `planter3000/{roomNr}/{plantNr}/onFire` | JSON, e.g. `{"fire": true}` |
| `planter3000/status/{mqttUser}` | plain text `online` or `offline` (retained, Last Will) |

Only the soil moisture field counts for watering; room and fire data are recorded solely as metrics. If the soil moisture is below `moistureThreshold` from `config.json`, the server sends `{"seconds": 3}` (JSON) to `planter3000/{roomNr}/{plantNr}/waterPlant` (QoS 0, not retained). There is no cooldown period: every sensor message below the threshold triggers a command.

Example:
```
planter3000/1/1/soilSensor    {"moisture": 18}
planter3000/1/1/waterPlant    {"seconds": 3}
```


Web interface with Prometheus / Grafana
	The "server" sends data via OpenTelemetry to a Grafana dashboard hosted on the server. 


## Server Setup

The server is the Python application in `server/`. It subscribes to the MQTT topics, decides based on the soil moisture whether a plant needs water, sends a `waterPlant` command if so, and exports server and sensor metrics to Prometheus via OTLP.

Requirements:
- Python 3
- A reachable MQTT broker; host, port, login and the plants are defined in `server/config.json`
- Prometheus with OTLP receiver
- Grafana with Prometheus as a data source

Starting:
```bash
cd server
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python3 main.py
```

### Configuration

`server/config.json` contains the broker access (user `server`, password as set in the broker setup) and, for each room, the plants with their watering threshold:

```json
{
  "broker": { "host": "172.16.33.53", "port": 1883, "username": "server", "password": "planter" },
  "rooms": [
    { "id": 1, "plants": [ { "id": 1, "moistureThreshold": 30 }, { "id": 2, "moistureThreshold": 30 }, { "id": 3, "moistureThreshold": 40 } ] },
    { "id": 2, "plants": [ { "id": 1, "moistureThreshold": 45 } ] }
  ]
}
```

If the soil moisture of a configured plant drops below `moistureThreshold`, the server sends the command `{"seconds": 3}` to `planter3000/{roomNr}/{plantNr}/waterPlant`. Plants without an entry are only recorded in the metrics, not watered. A different configuration file can be passed as the first argument: `python3 main.py other-config.json`.

The demo configuration also contains virtual plants that `plant/emulate_plants.py` can simulate. The emulator publishes synthetic soil moisture and raises it again when the server sends a watering command; configure its plants in the `PLANTS` constant. See [plant/README.md](plant/README.md).

The server logs in to the broker as user `server` and publishes its own status to `planter3000/status/server` (retained, Last Will `offline`).

Start Prometheus with the OTLP receiver (supported from version 2.47):
```bash
# Prometheus 3.x
prometheus --config.file=prometheus.yml --web.enable-otlp-receiver

# Prometheus 2.47 - 2.55
prometheus --config.file=prometheus.yml --enable-feature=otlp-write-receiver
```

Older versions (e.g. the Debian package 2.42) do not support OTLP and must be updated.

`--config.file` points to the Prometheus configuration (default: `prometheus.yml` in the current directory). The Planter3000 needs no scrape jobs because the metrics are pushed via OTLP; a minimal file is enough:
```yaml
global:
  scrape_interval: 15s
```

The metrics are sent to `http://localhost:9090/api/v1/otlp/v1/metrics` every 10 seconds; the URL can be overridden with `OTEL_EXPORTER_OTLP_METRICS_ENDPOINT`.

Links (on the server; from other devices, replace `localhost` with the server IP):
- Prometheus: <http://localhost:9090>
- Grafana: <http://localhost:3000>

In Grafana, add Prometheus as a data source with the URL `http://localhost:9090`. Prometheus shows e.g. `planter3000_mqtt_connected`, `planter3000_mqtt_messages_received_total`, `planter3000_status_online` (per MQTT user), `planter3000_watering_commands_total` (per room/plant) and – as soon as sensor data arrives – gauges per sensor field such as `planter3000_telemetry_soil_sensor_moisture` with the labels `room` and `plant`. The configured threshold per plant is exported as `planter3000_moisture_threshold` with the same labels; the dashboard uses it for per-plant threshold lines and the dry/wet status panel.
