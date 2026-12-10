#!/usr/bin/env python3
"""Publish synthetic soil moisture for several plants and react to watering.

Configure the virtual plants in PLANTS. The defaults match the demo plants in
server/config.json. The emulator publishes as the broker's admin user because
it needs to write soilSensor topics for multiple rooms and plants.

Run from the repository root:

    python3 plant/emulate_plants.py
"""

import json
import random
import threading
import time

import paho.mqtt.client as mqtt

TOPIC_PREFIX = "planter3000"
QOS = 0

MQTT_HOST = "172.16.33.53"
MQTT_PORT = 1883
MQTT_USER = "admin"
MQTT_PASSWORD = "planter"
CLIENT_ID = "planter3000-plant-emulator"

PUBLISH_INTERVAL_SECONDS = 2.0
DRYING_PER_INTERVAL = 1.5  # percentage points lost between readings
WATERING_BOOST = 20.0  # percentage points gained when the server waters
MOISTURE_JITTER = 0.5

# Virtual plants: room, plant and initial moisture percentage.
# Keep these entries in sync with the plants configured in server/config.json.
PLANTS = [
    {"room": 1, "plant": 2, "moisture": 24.0},
    {"room": 1, "plant": 3, "moisture": 38.0},
    {"room": 2, "plant": 1, "moisture": 55.0},
]

STATE_LOCK = threading.Lock()
STATES = {
    (str(plant["room"]), str(plant["plant"])): float(plant["moisture"])
    for plant in PLANTS
}


def clamp_moisture(value):
    """Keep the simulated percentage within the sensor's 0–100 range."""
    return max(0.0, min(100.0, value))


def on_connect(client, userdata, flags, reason_code, properties):
    if reason_code.is_failure:
        print("MQTT connection failed:", reason_code)
        return
    client.subscribe(f"{TOPIC_PREFIX}/+/+/waterPlant", qos=QOS)
    print(f"Connected to {MQTT_HOST}:{MQTT_PORT}; emulating {len(STATES)} plants")


def on_message(client, userdata, message):
    """Increase moisture when the server sends a waterPlant command."""
    parts = message.topic.split("/")
    if len(parts) != 4 or parts[0] != TOPIC_PREFIX or parts[3] != "waterPlant":
        return

    key = (parts[1], parts[2])
    with STATE_LOCK:
        if key not in STATES:
            return
        STATES[key] = clamp_moisture(STATES[key] + WATERING_BOOST)
        print(f"Watering {key[0]}/{key[1]}: moisture -> {STATES[key]:.1f}")


def publish_readings(client):
    """Dry every plant a little and publish one soilSensor message each."""
    with STATE_LOCK:
        readings = []
        for key, moisture in STATES.items():
            drift = random.uniform(-MOISTURE_JITTER, MOISTURE_JITTER)
            moisture = clamp_moisture(moisture - DRYING_PER_INTERVAL + drift)
            STATES[key] = moisture
            readings.append((key, round(moisture, 1)))

    for (room, plant), moisture in readings:
        topic = f"{TOPIC_PREFIX}/{room}/{plant}/soilSensor"
        payload = json.dumps({"moisture": moisture})
        client.publish(topic, payload, qos=QOS)
        print(topic, payload)


def main():
    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=CLIENT_ID)
    client.username_pw_set(MQTT_USER, MQTT_PASSWORD)
    client.on_connect = on_connect
    client.on_message = on_message
    try:
        client.connect(MQTT_HOST, MQTT_PORT, keepalive=30)
    except OSError as error:
        raise SystemExit(f"Could not connect to broker at {MQTT_HOST}: {error}") from error

    client.loop_start()
    try:
        while True:
            publish_readings(client)
            time.sleep(PUBLISH_INTERVAL_SECONDS)
    except KeyboardInterrupt:
        print("Stopping plant emulator.")
    finally:
        client.disconnect()
        client.loop_stop()


if __name__ == "__main__":
    main()
