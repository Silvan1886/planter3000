"""Configuration of the Room Pi (Schwarz 1)."""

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

# I2C sensors, plugged into any I2C port of the GrovePi (Raspberry Pi I2C bus 1)
I2C_BUS = 1
BME280_ADDRESSES = (0x76, 0x77)  # Grove BME280 default is 0x76
SI1145_ADDRESS = 0x60
