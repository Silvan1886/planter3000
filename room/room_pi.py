#!/usr/bin/env python3
"""Read room sensors and publish climate, pressure and UV measurements over MQTT."""

import argparse
import json
import logging
import math
import signal
import sys
import threading
import time
from datetime import datetime, timezone

import paho.mqtt.client as mqtt

import config
from bme280 import BME280
from i2c_bus import open_bus
from si1145 import SI1145

log = logging.getLogger("room")


class GroveDHT:
    """Grove Temperature & Humidity Sensor (DHT11/DHT22) on a GrovePi digital port."""

    def __init__(self, port, module_type):
        import grovepi  # only available on the Pi

        self.grovepi = grovepi
        self.port = port
        self.module_type = module_type

    def read(self):
        # the DHT protocol is timing sensitive, single reads fail now and then
        for _ in range(3):
            try:
                temperature, humidity = self.grovepi.dht(self.port, self.module_type)
            except (TypeError, ValueError):
                temperature, humidity = None, None
            if _valid(temperature, -40, 80) and _valid(humidity, 0, 100):
                return {"temperature_c": round(temperature, 1), "humidity_pct": round(humidity, 1)}
            time.sleep(0.5)
        raise OSError(f"no valid DHT reading on D{self.port}")


def _valid(value, low, high):
    return isinstance(value, (int, float)) and not math.isnan(value) and low <= value <= high


class Sensor:
    """Wraps a sensor driver: (re)initializes it on demand and never lets a failing
    sensor stop the others. A failed read returns None and forces a re-init next time,
    so a sensor that is plugged in later (or reconnected) is picked up automatically."""

    def __init__(self, name, factory):
        self.name = name
        self.factory = factory
        self.driver = None

    def read(self):
        try:
            if self.driver is None:
                self.driver = self.factory()
                log.info("%s initialized", self.name)
            return self.driver.read()
        # Isolate driver failures so the other sensors keep reporting.
        except Exception as e:  # noqa: BLE001
            log.warning("%s: %s", self.name, e)
            self.driver = None
            return None


_bus = None


def _i2c_bus():
    global _bus
    if _bus is None:
        _bus = open_bus(config.I2C_BUS)
    return _bus


def _make_bme280():
    errors = []
    for address in config.BME280_ADDRESSES:
        try:
            return BME280(_i2c_bus(), address)
        except OSError as e:
            errors.append(f"0x{address:02x}: {e}")
    raise OSError(f"BME280 not found ({'; '.join(errors)})")


dht = Sensor("dht22", lambda: GroveDHT(config.DHT_PORT, config.DHT_MODULE_TYPE))
bme = Sensor("bme280", _make_bme280)
sunlight_sensor = Sensor("si1145", lambda: SI1145(_i2c_bus(), config.SI1145_ADDRESS))


def _round1(value):
    return None if value is None else round(value, 1)


def read_all():
    """Returns the message for roomSensorData. A value is None (JSON null) if its sensor failed.

    temperature [°C], humidity [%]: DHT22, BME280 as fallback if the DHT22 read fails
    sunlight: UV index from the SI1145
    pressure [hPa]: BME280
    timestamp: measurement time (UTC, ISO 8601)
    """
    timestamp = datetime.now(timezone.utc).isoformat(timespec="seconds")
    dht_values = dht.read()
    bme_values = bme.read()
    sun_values = sunlight_sensor.read()

    climate = dht_values or bme_values or {}
    if dht_values is None and bme_values is not None:
        log.warning("using BME280 for temperature/humidity (DHT22 failed)")

    return {
        "temperature": _round1(climate.get("temperature_c")),
        "humidity": _round1(climate.get("humidity_pct")),
        "sunlight": sun_values["uv_index"] if sun_values else None,
        "pressure": bme_values["pressure_hpa"] if bme_values else None,
        "timestamp": timestamp,
    }


connected = threading.Event()


def on_connect(client, userdata, flags, rc, properties=None):
    if rc == 0:
        log.info("connected to broker %s:%s", config.BROKER_HOST, config.BROKER_PORT)
        client.publish(config.TOPIC_STATUS, "online", qos=config.MQTT_QOS, retain=True)
        connected.set()
    else:
        log.error("broker refused connection: %s", rc)


def on_disconnect(client, userdata, *args):
    connected.clear()
    log.warning("disconnected from broker, reconnecting ...")


def create_mqtt_client():
    if hasattr(mqtt, "CallbackAPIVersion"):  # paho-mqtt >= 2.0
        client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=config.MQTT_CLIENT_ID)
    else:  # paho-mqtt 1.x
        client = mqtt.Client(client_id=config.MQTT_CLIENT_ID)

    client.username_pw_set(config.MQTT_USER, config.MQTT_PASSWORD)
    # Last Will: the broker publishes "offline" if this Pi disappears without saying goodbye
    client.will_set(config.TOPIC_STATUS, "offline", qos=config.MQTT_QOS, retain=True)
    client.on_connect = on_connect
    client.on_disconnect = on_disconnect
    client.reconnect_delay_set(min_delay=1, max_delay=60)

    # connect_async + loop_start: keeps retrying in the background if the broker is not reachable
    client.connect_async(config.BROKER_HOST, config.BROKER_PORT, config.MQTT_KEEPALIVE_S)
    client.loop_start()
    return client


def wait_published(info, timeout=5.0):
    deadline = time.monotonic() + timeout
    while not info.is_published() and time.monotonic() < deadline:
        time.sleep(0.05)


def main():
    parser = argparse.ArgumentParser(description="Planter 3000 Room Pi")
    parser.add_argument("--once", action="store_true", help="read + publish once, then exit")
    parser.add_argument("--dry-run", action="store_true", help="read and print only, no MQTT")
    parser.add_argument("-v", "--verbose", action="store_true", help="debug logging")
    args = parser.parse_args()

    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(asctime)s %(levelname)-7s %(message)s",
        stream=sys.stdout,
    )

    stop = threading.Event()
    signal.signal(signal.SIGTERM, lambda *_: stop.set())  # systemctl stop
    signal.signal(signal.SIGINT, lambda *_: stop.set())  # Ctrl+C

    client = None
    if not args.dry_run:
        client = create_mqtt_client()
        if not connected.wait(10):
            log.warning("broker not reachable yet, readings are dropped until it is (QoS 0)")

    if client is not None:
        log.info("publishing to %s every %d s", config.TOPIC_DATA, config.PUBLISH_INTERVAL_S)

    while not stop.is_set():
        started = time.monotonic()
        payload = json.dumps(read_all())

        if client is None:
            print(payload)
        else:
            info = client.publish(config.TOPIC_DATA, payload, qos=config.MQTT_QOS)
            log.info("published: %s", payload)
            if args.once:
                wait_published(info)

        if args.once:
            break
        stop.wait(max(0.0, config.PUBLISH_INTERVAL_S - (time.monotonic() - started)))

    if client is not None:
        # a clean disconnect does not trigger the Last Will, so say goodbye ourselves
        info = client.publish(config.TOPIC_STATUS, "offline", qos=config.MQTT_QOS, retain=True)
        wait_published(info, timeout=2.0)
        client.disconnect()
        client.loop_stop()
    log.info("stopped")


if __name__ == "__main__":
    main()
