Planter 3000: 

Raspberry Pis: 

| Pi        | Rolle          | IP-Adresse    | MAC-Adresse       | MQTT User |
|-----------|----------------|---------------|-------------------|-----------|
| Rot       | MQTT Broker Pi | 172.16.33.53  | b8:27:eb:f2:be:e7 | admin     |
| Violet    | Server Pi      | 172.16.33.30  | b8:27:eb:51:a7:12 | server    |
| Schwarz 1 | Room Pi        | 172.16.32.187 | b8:27:eb:6b:fb:c2 | room      |
| Schwarz 2 | Plant Pi       | 172.16.32.170 | b8:27:eb:89:6b:85 | plant     |

Grundidee: 
- Feuchtigkeitssensoren im Pflanzentopf und bei zu wenig Feuchtigkeit wird mit einer Pumpe Wasser gegeben. 

- Pro Pflanze 1 Raspy der Feuchtigkeitssensor und Pumpe kontrolliert
	Daten werden über MQTT an den "Server" geschickt. 
	Der Server entscheidet basierend auf seinen Daten ob Wasser gegeben werden muss. 
	
- Pro Raum 1 Raspy der die Luftfeuchtigkeit und Temperatur ausliest. 
	Daten werden auch über MQTT an den "Server" geschickt. 
	Daten beinflussen evtl. Entscheidung ob Wasser gegeben wird. 
	
- Pro Anlage 1 "Server" der die Daten empfängt.
	Sendet Wassergeben Request.
	Stellt Daten in Webinterface dar.
		Evtl. Vibecode oder Opentelemetry

- MQTT Broker
	Mosquitto auf Rot (172.16.33.53), Port 1883
	Login pro Pi mit eigenem MQTT User, Zugriffsrechte pro Topic (ACL)
	Setup und Konfiguration: siehe [broker/README.md](broker/README.md)

Material: 
- Mind. 4 Raspberry Pis
- 2x Feuchtigkeitssensor
- 2x Pumpe + Behälter
- 1x Lichtsensor
- 1x Temperatursensor
- 1x Luftfeuchtigkeitssensor
	
	
MQTT Topics

Daten an Server schicken: 
```
	planter3000/{roomNr}/{plantNr}/soilSensor
	planter3000/{roomNr}/{plantNr}/onFire
	planter3000/{roomNr}/roomSensorData
```

Status pro Pi (online / offline, retained, Last Will): 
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
	
	
Server schickt Daten: 
	planter3000/{roomNr}/{plantNr}/waterPlant


Datenformat (MQTT-Payload)

Alle Sensor-Payloads sind ein JSON-Objekt (UTF-8) mit Feldnamen als Schlüssel und Zahlen (oder Booleans für `onFire`) als Werten:

```json
{"moisture": 42}
{"temperature": 21.5, "humidity": 55}
{"fire": true}
```

Zahlen werden als Float übernommen, Booleans als 1/0; andere Werte und Payloads, die keine JSON-Objekte sind, werden verworfen. Jedes Feld wird als Gauge `planter3000_telemetry_{sensor}_{feld}` exportiert, mit Label `room` und – bei Pflanzentopics – `plant`.

| Topic | Payload |
|---|---|
| `planter3000/{roomNr}/{plantNr}/soilSensor` | JSON mit einem Feld, dessen Name `moist` enthält (z. B. `moisture`, Gross-/Kleinschreibung egal) |
| `planter3000/{roomNr}/roomSensorData` | JSON mit beliebigen numerischen Feldern (z. B. `temperature`, `humidity`) |
| `planter3000/{roomNr}/{plantNr}/onFire` | JSON, z. B. `{"fire": true}` |
| `planter3000/status/{mqttUser}` | reiner Text `online` oder `offline` (retained, Last Will) |

Für die Bewässerung zählt nur das Bodenfeuchtefeld; Raum- und Feuer-Daten werden ausschliesslich als Metriken erfasst. Liegt die Bodenfeuchte unter `moistureThreshold` aus `config.json`, sendet der Server `{"seconds": 3}` (JSON) auf `planter3000/{roomNr}/{plantNr}/waterPlant` (QoS 1, nicht retained). Es gibt keine Sperrzeit: Jede Sensor-Nachricht unterhalb der Schwelle löst einen Befehl aus.

Beispiel:
```
planter3000/1/1/soilSensor    {"moisture": 18}
planter3000/1/1/waterPlant    {"seconds": 3}
```


Webinterface mit Prometheus / Grafana
	"Server" sendet Daten über Opentelemetry an ein Grafana Dashboard welches auf dem Server gehostet ist. 


## Server Setup

Der Server ist die Python-Anwendung in `server/`. Er abonniert die MQTT-Topics, entscheidet anhand der Bodenfeuchte, ob eine Pflanze Wasser braucht, sendet dafür einen `waterPlant`-Befehl und exportiert Server- und Sensormetriken per OTLP an Prometheus.

Voraussetzungen:
- Python 3
- Erreichbarer MQTT-Broker; Host, Port, Login und die Pflanzen stehen in `server/config.json`
- Prometheus mit OTLP-Receiver
- Grafana mit Prometheus als Datenquelle

Starten:
```bash
cd server
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python3 main.py
```

### Konfiguration

`server/config.json` enthält den Broker-Zugang (User `server`, Passwort gemäss Broker-Setup) und pro Raum die Pflanzen mit ihrer Bewässerungsschwelle:

```json
{
  "broker": { "host": "172.16.33.53", "port": 1883, "username": "server", "password": "planter" },
  "rooms": [
    { "id": 1, "plants": [ { "id": 1, "moistureThreshold": 30 }, { "id": 2, "moistureThreshold": 30 } ] }
  ]
}
```

Sinkt die Bodenfeuchte einer konfigurierten Pflanze unter `moistureThreshold`, sendet der Server auf `planter3000/{roomNr}/{plantNr}/waterPlant` den Befehl `{"seconds": 3}`. Pflanzen ohne Eintrag werden nur in den Metriken erfasst, nicht bewässert. Ein anderes Konfigurationsfile kann als erstes Argument übergeben werden: `python3 main.py other-config.json`.

Der Server meldet sich am Broker als User `server` an und veröffentlicht seinen eigenen Status unter `planter3000/status/server` (retained, Last Will `offline`).

Prometheus mit OTLP-Receiver starten (unterstützt ab Version 2.47):
```bash
# Prometheus 3.x
prometheus --config.file=prometheus.yml --web.enable-otlp-receiver

# Prometheus 2.47 - 2.55
prometheus --config.file=prometheus.yml --enable-feature=otlp-write-receiver
```

Ältere Versionen (z. B. das Debian-Paket 2.42) unterstützen OTLP nicht und müssen aktualisiert werden.

`--config.file` verweist auf die Prometheus-Konfiguration (Standard: `prometheus.yml` im aktuellen Verzeichnis). Für den Planter3000 sind keine Scrape-Jobs nötig, da die Metriken per OTLP gepusht werden; eine minimale Datei reicht:
```yaml
global:
  scrape_interval: 15s
```

Die Metriken werden alle 10 Sekunden an `http://localhost:9090/api/v1/otlp/v1/metrics` gesendet; die URL kann mit `OTEL_EXPORTER_OTLP_METRICS_ENDPOINT` überschrieben werden.

Links (auf dem Server; von anderen Geräten `localhost` durch die Server-IP ersetzen):
- Prometheus: <http://localhost:9090>
- Grafana: <http://localhost:3000>

In Grafana Prometheus als Datenquelle mit der URL `http://localhost:9090` eintragen. In Prometheus erscheinen z. B. `planter3000_mqtt_connected`, `planter3000_mqtt_messages_received_total`, `planter3000_status_online` (pro MQTT-User), `planter3000_watering_commands_total` (pro Raum/Pflanze) und – sobald Sensordaten eintreffen – pro Sensorfeld Gauges wie `planter3000_telemetry_soil_sensor_moisture` mit den Labels `room` und `plant`.

