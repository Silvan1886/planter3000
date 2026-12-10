#!/usr/bin/env python3
"""Read plant sensors and control the pump from MQTT watering requests."""

import argparse
import json
import time
from queue import Empty, Full, Queue

ADC_MAX = 1023  # GrovePi+ uses a 10-bit analog-to-digital converter.
MOISTURE_PORT = 0  # Analog socket A0
FLAME_PORT = 2  # Digital socket D2
PUMP_PORT = 3  # Active-high pump driver on D3
MAX_WATERING_SECONDS = 60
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
QOS = 0  # fire and forget for all MQTT traffic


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
    """Pass fresh commands to the main loop, which owns the GrovePi bus."""
    if message.topic != WATER_TOPIC or message.retain:
        return
    try:
        seconds = json.loads(message.payload)["seconds"]
    except (ValueError, KeyError, TypeError):
        print("Invalid watering request")
        return
    if type(seconds) not in (int, float) or not 0 < seconds <= MAX_WATERING_SECONDS:
        print("Invalid watering duration")
        return
    try:
        userdata.put_nowait((time.monotonic(), seconds))
    except Full:
        # Never build up a backlog of watering requests.
        return


def on_connect(client, userdata, flags, reason_code, properties):
    if reason_code.is_failure:
        print("MQTT connection failed:", reason_code)
        return
    client.subscribe(WATER_TOPIC, qos=QOS)
    client.publish(STATUS_TOPIC, "online", qos=QOS, retain=True)


def start_mqtt(requests):
    import paho.mqtt.client as mqtt

    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=f"plant-{ROOM_ID}-{PLANT_ID}")
    client.user_data_set(requests)
    client.username_pw_set(MQTT_USER, MQTT_PASSWORD)
    client.will_set(STATUS_TOPIC, "offline", qos=QOS, retain=True)
    client.on_connect = on_connect
    client.on_message = handle_watering
    client.connect_async(BROKER_HOST, BROKER_PORT)
    client.loop_start()
    return client


def report_sensor(client, topic, field, value):
    payload = json.dumps({field: value})
    print(topic, payload)
    if client is not None and client.is_connected():
        client.publish(topic, payload.encode("utf-8"), qos=QOS)


def run_sensors(client, requests, grovepi):
    """Wake for the next sensor reading, pump deadline or incoming command."""
    sensors = [
        (f"{PLANT_TOPIC}/soilSensor", "moisture", read_moisture),
        (f"{PLANT_TOPIC}/onFire", "fire", read_fire),
    ]
    next_read = time.monotonic()
    stop_at = None
    last_stop = 0
    while True:
        now = time.monotonic()
        if stop_at is not None and now >= stop_at:
            grovepi.digitalWrite(PUMP_PORT, 0)
            last_stop = time.monotonic()
            stop_at = None
            print("Pump off")
        if now >= next_read:
            for topic, field, read_sensor in sensors:
                try:
                    value = read_sensor()
                except (OSError, ValueError) as error:
                    print(f"Could not read {field}: {error}")
                    continue
                report_sensor(client, topic, field, value)
            next_read = time.monotonic() + READ_INTERVAL_SECONDS

        deadline = next_read if stop_at is None else min(next_read, stop_at)
        try:
            received, seconds = requests.get(timeout=max(0, deadline - time.monotonic()))
        except Empty:
            continue
        # Drop requests that arrived during a run, even if read after shutoff.
        if stop_at is None and received >= last_stop:
            grovepi.digitalWrite(PUMP_PORT, 1)
            stop_at = time.monotonic() + seconds
            print(f"Pump on for {seconds} s")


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
    requests = Queue(maxsize=1)
    client = None
    try:
        if args.mqtt:
            grovepi.pinMode(PUMP_PORT, "OUTPUT")
            grovepi.digitalWrite(PUMP_PORT, 0)
            client = start_mqtt(requests)
        run_sensors(client, requests, grovepi)
    except KeyboardInterrupt:
        print("Stopping sensor readings.")
    finally:
        if args.mqtt:
            grovepi.digitalWrite(PUMP_PORT, 0)
        # A clean disconnect suppresses the broker's Last Will.
        if client is not None:
            if client.is_connected():
                status = client.publish(STATUS_TOPIC, "offline", qos=QOS, retain=True)
                status.wait_for_publish(timeout=2)
            client.disconnect()
            client.loop_stop()


if __name__ == "__main__":
    main()
