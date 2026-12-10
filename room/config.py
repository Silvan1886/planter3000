"""Configuration of the Room Pi (Schwarz 1)."""

import os

# Room this Pi is installed in
ROOM_NR = 1

# How often the sensors are read and published [s]
PUBLISH_INTERVAL_S = 1

# MQTT broker (see ../broker)
BROKER_HOST = "172.16.33.53"
BROKER_PORT = 1883
MQTT_USER = "room"
MQTT_PASSWORD = "planter"
MQTT_CLIENT_ID = f"planter-room-{ROOM_NR}"
MQTT_KEEPALIVE_S = 30
MQTT_QOS = 0  # fire and forget: lost messages are replaced by the next reading

# Topics (must match ../broker/acl)
TOPIC_DATA = f"planter3000/{ROOM_NR}/roomSensorData"
TOPIC_STATUS = f"planter3000/status/{MQTT_USER}"

# Grove Temperature & Humidity Sensor Pro (white, DHT22) on digital port D2
DHT_PORT = 2
DHT_MODULE_TYPE = 1  # grovepi: 0 = DHT11 (blue), 1 = DHT22 (white)

# I2C sensors, plugged into any I2C port of the GrovePi.
# The grovepi library talks to the GrovePi board on bus 7 (software I2C on GPIO 2/3, set up in
# /boot/firmware/config.txt). Hardware bus 1 uses the same pins, and using both buses in one
# program makes one of them fail, so the sensors use bus 7 too. Bus 1 only if bus 7 does not exist.
I2C_BUS = 7 if os.path.exists("/dev/i2c-7") else 1
BME280_ADDRESSES = (0x76, 0x77)  # Grove BME280 default is 0x76
SI1145_ADDRESS = 0x60
