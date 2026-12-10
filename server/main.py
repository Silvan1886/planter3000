#!/usr/bin/env python3
"""Process MQTT sensor data, export metrics and request watering below the configured threshold."""

import json
import math
import sys
import time
from pathlib import Path

import paho.mqtt.client as mqtt

from telemetry import Telemetry

CLIENT_ID = "planter3000-server"
CONNECTION_KEEPALIVE = 60  # unit is seconds
QUALITY_OF_SERVICE = 0  # all subscriptions, commands and status messages
WATERING_SECONDS = 3

# Topics of the Planter3000 system (see README.md)
TOPIC_PREFIX = "planter3000"
STATUS_TOPIC = TOPIC_PREFIX + "/status/server"
SUBSCRIPTIONS = [
    (TOPIC_PREFIX + "/+/roomSensorData", QUALITY_OF_SERVICE),
    (TOPIC_PREFIX + "/+/+/soilSensor", QUALITY_OF_SERVICE),
    (TOPIC_PREFIX + "/+/+/onFire", QUALITY_OF_SERVICE),
    (TOPIC_PREFIX + "/status/+", QUALITY_OF_SERVICE),
]

DEFAULT_CONFIG_PATH = Path(__file__).with_name("config.json")


class ServerState:
    """Data shared with the MQTT callbacks."""

    def __init__(self, telemetry, plants):
        self.telemetry = telemetry
        self.plants = plants  # (room, plant) -> moisture threshold


def setup_mqtt_client(broker, plants):
    mqtt_client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=CLIENT_ID)
    mqtt_client.username_pw_set(broker["username"], broker["password"])
    # Last Will: the broker publishes "offline" if the server drops out.
    mqtt_client.will_set(STATUS_TOPIC, "offline", qos=QUALITY_OF_SERVICE, retain=True)

    mqtt_client.on_connect = on_mqtt_connect
    mqtt_client.on_publish = on_mqtt_publish
    mqtt_client.on_disconnect = on_mqtt_disconnect
    mqtt_client.on_message = on_mqtt_message

    try:
        mqtt_client.connect(broker["host"], int(broker["port"]), CONNECTION_KEEPALIVE)
    except OSError:
        print(
            f"Could not connect to broker at {broker['host']}",
            file=sys.stderr,
        )
        sys.exit(1)

    # Avoid exporter retries if the broker is unreachable at startup.
    server_telemetry = Telemetry()
    server_telemetry.record_thresholds(plants)
    mqtt_client.user_data_set(ServerState(server_telemetry, plants))

    mqtt_client.loop_start()

    return mqtt_client, server_telemetry


def load_config(path):
    """Load the broker settings and the per-plant moisture thresholds."""
    with open(path, encoding="utf-8") as config_file:
        config = json.load(config_file)

    plants = {}
    for room in config["rooms"]:
        for plant in room["plants"]:
            key = (str(room["id"]), str(plant["id"]))
            plants[key] = float(plant["moistureThreshold"])

    return config["broker"], plants


def on_mqtt_publish(client, userdata, mid, reason_code=None, properties=None):
    print("MQTT client successfully published a message to broker")


def on_mqtt_connect(client, userdata, flags, rc, properties=None):
    print("connected to broker with result code: " + str(rc))
    if rc != 0:
        return

    userdata.telemetry.record_mqtt_connect()
    client.publish(STATUS_TOPIC, "online", qos=QUALITY_OF_SERVICE, retain=True)
    client.subscribe(SUBSCRIPTIONS)


def on_mqtt_disconnect(client, userdata, disconnect_flags, rc, properties):
    if rc != 0:
        print("Unexpected disconnection.")
    else:
        print("MQTT client disconnected without errors.")
    userdata.telemetry.record_mqtt_disconnect(unexpected=(rc != 0))


def on_mqtt_message(client, userdata, msg):
    parsed_topic = parse_topic(msg.topic)
    if parsed_topic is None:
        return

    kind, room, plant = parsed_topic
    telemetry = userdata.telemetry
    telemetry.record_message(kind)

    if kind == "status":
        online = msg.payload.decode(errors="replace").strip().lower() == "online"
        telemetry.record_status(room, online)
        return

    measurements = parse_measurements(msg.payload)
    if measurements is None:
        print("could not parse payload on topic " + msg.topic)
        telemetry.record_invalid_message(kind)
        return

    for field, value in measurements:
        telemetry.record_reading(kind, field, value, room, plant)

    if kind == "soilSensor":
        water_plant(client, userdata, room, plant, measurements)


def water_plant(client, userdata, room, plant, measurements):
    """Send a watering command if the plant is below its threshold."""
    threshold = userdata.plants.get((room, plant))
    moisture = find_moisture(measurements)
    if threshold is None or moisture is None or not 0 <= moisture <= 100 or moisture >= threshold:
        return

    print(f"Watering plant {room}/{plant}: moisture {moisture} < {threshold}")
    client.publish(
        f"{TOPIC_PREFIX}/{room}/{plant}/waterPlant",
        json.dumps({"seconds": WATERING_SECONDS}),
        qos=QUALITY_OF_SERVICE,
    )
    userdata.telemetry.record_watering(room, plant)


# topic and payload parsing
def parse_topic(topic):
    """Return (kind, room, plant) for a known topic, else None.

    For status topics, room holds the MQTT user name and plant is None.
    """
    parts = topic.split("/")
    if len(parts) == 3 and parts[0] == TOPIC_PREFIX:
        if parts[1] == "status":
            return parts[1], parts[2], None
        if parts[2] == "roomSensorData":
            return parts[2], parts[1], None
    if len(parts) == 4 and parts[0] == TOPIC_PREFIX and parts[3] in ("soilSensor", "onFire"):
        return parts[3], parts[1], parts[2]
    return None


def find_moisture(measurements):
    """Return the moisture reading from the measurements, if present."""
    for field, value in measurements:
        if "moist" in field.lower():
            return value
    return None


def parse_measurements(payload):
    """Extract (field, value) pairs from a JSON object payload.

    Returns None if the payload is not a JSON object. Numbers are
    converted to floats. Boolean flags are recorded as 1/0.
    """
    try:
        data = json.loads(payload)
    except ValueError:
        return None
    if not isinstance(data, dict):
        return None

    measurements = []
    for field, value in data.items():
        if not isinstance(value, (int, float)):
            continue
        # A boolean flag is valid for fire, but false must never mean dry soil.
        if isinstance(value, bool) and "moist" in field.lower():
            continue
        try:
            number = float(value)
        except OverflowError:
            continue
        if math.isfinite(number):
            measurements.append((field, number))
    return measurements


def main():
    config_path = Path(sys.argv[1]) if len(sys.argv) > 1 else DEFAULT_CONFIG_PATH
    try:
        broker, plants = load_config(config_path)
    except (OSError, ValueError, KeyError) as error:
        print(f"Could not load config {config_path}: {error}", file=sys.stderr)
        sys.exit(1)

    mqtt_client, server_telemetry = setup_mqtt_client(broker, plants)

    # Keep the server running; the mqtt client does its work in its own loop.
    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        pass
    finally:
        # A clean disconnect suppresses the broker's Last Will.
        try:
            if mqtt_client.is_connected():
                status = mqtt_client.publish(STATUS_TOPIC, "offline", qos=QUALITY_OF_SERVICE, retain=True)
                status.wait_for_publish(timeout=2)
        finally:
            mqtt_client.disconnect()
            mqtt_client.loop_stop()
            server_telemetry.shutdown()


if __name__ == "__main__":
    main()
