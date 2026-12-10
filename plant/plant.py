#!/usr/bin/env python3
"""Read soil moisture and flame status, optionally publishing both over MQTT."""

import argparse
import json
import time

ADC_MAX = 1023  # GrovePi+ uses a 10-bit analog-to-digital converter.
MOISTURE_PORT = 0  # Analog socket A0
FLAME_PORT = 2  # Digital socket D2
READ_INTERVAL_SECONDS = 2

BROKER_HOST = "172.16.33.53"
BROKER_PORT = 1883
MQTT_USER = "plant"
MQTT_PASSWORD = "planter"
ROOM_ID = 1
PLANT_ID = 1
PLANT_TOPIC = f"planter3000/{ROOM_ID}/{PLANT_ID}"
STATUS_TOPIC = f"planter3000/status/{MQTT_USER}"
WATER_TOPIC = f"{PLANT_TOPIC}/waterPlant"


def read_moisture():
    """Return the A0 signal as a percentage of the full ADC range."""
    import grovepi

    value = grovepi.analogRead(MOISTURE_PORT)
    if type(value) is not int or not 0 <= value <= ADC_MAX:
        raise ValueError(f"Invalid moisture reading: {value}")
    return moisture_percent(value)


def moisture_percent(raw):
    """Scale a valid ADC reading to 0–100%, not volumetric water content."""
    return round(100 * raw / ADC_MAX, 1)


def read_fire():
    """The flame sensor pulls its digital output low when triggered."""
    import grovepi

    value = grovepi.digitalRead(FLAME_PORT)
    if value not in (0, 1):
        raise ValueError(f"Invalid flame sensor reading: {value}")
    return value == 0


def handle_watering(client, userdata, message):
    if message.topic == WATER_TOPIC and not message.retain:
        # Pump control is handled separately. Ignore stale retained requests.
        print("Pump disconnected. Watering request:", message.payload)


def on_connect(client, userdata, flags, reason_code, properties):
    if reason_code.is_failure:
        print("MQTT connection failed:", reason_code)
        return
    client.subscribe(WATER_TOPIC)
    client.publish(STATUS_TOPIC, "online", qos=1, retain=True)


def start_mqtt():
    import paho.mqtt.client as mqtt

    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=f"plant-{ROOM_ID}-{PLANT_ID}")
    client.username_pw_set(MQTT_USER, MQTT_PASSWORD)
    client.will_set(STATUS_TOPIC, "offline", qos=1, retain=True)
    client.on_connect = on_connect
    client.on_message = handle_watering
    client.connect_async(BROKER_HOST, BROKER_PORT)
    client.loop_start()
    return client


def report_sensor(client, topic, field, value):
    payload = json.dumps({field: value})
    print(topic, payload)
    if client is not None and client.is_connected():
        client.publish(topic, payload.encode("utf-8"))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--mqtt", action="store_true", help="Enable MQTT.")
    modes.add_argument("--simulate", action="store_true", help="Print sample sensor data.")
    args = parser.parse_args()

    if args.simulate:
        print("Simulation: showing one sample for each sensor.")
        sample = moisture_percent(512)
        report_sensor(None, f"{PLANT_TOPIC}/soilSensor", "moisture", sample)
        report_sensor(None, f"{PLANT_TOPIC}/onFire", "fire", False)
        return

    try:
        import grovepi
    except ImportError as error:
        parser.exit(
            1, f"GrovePi driver unavailable ({error}). Set up GrovePi+ or use --simulate.\n"
        )

    grovepi.pinMode(FLAME_PORT, "INPUT")
    sensors = [
        (f"{PLANT_TOPIC}/soilSensor", "moisture", read_moisture),
        (f"{PLANT_TOPIC}/onFire", "fire", read_fire),
    ]
    client = start_mqtt() if args.mqtt else None
    try:
        while True:
            for topic, field, read_sensor in sensors:
                try:
                    value = read_sensor()
                except (OSError, ValueError) as error:
                    print(f"Could not read {field}: {error}")
                    continue
                report_sensor(client, topic, field, value)
            time.sleep(READ_INTERVAL_SECONDS)
    except KeyboardInterrupt:
        print("Stopping sensor readings.")
    finally:
        # A clean disconnect suppresses the broker's Last Will.
        if client is not None:
            if client.is_connected():
                status = client.publish(STATUS_TOPIC, "offline", qos=1, retain=True)
                status.wait_for_publish(timeout=2)
            client.disconnect()
            client.loop_stop()


if __name__ == "__main__":
    main()
