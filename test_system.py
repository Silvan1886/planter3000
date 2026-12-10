"""Run with python -m unittest -b plant.test_plant test_system from the repo root.

Install the three Python requirements files first. MQTT transport and sensor
drivers are mocked so no hardware, live broker or metrics endpoint is needed.
"""

import json
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from plant import plant

ROOT = Path(__file__).resolve().parent
# Match the import paths used when each Pi starts its own script.
with patch.object(sys, "path", [str(ROOT / "server"), str(ROOT / "room"), *sys.path]):
    import main as server
    import room_pi

    import telemetry


class SystemTests(unittest.TestCase):
    def setUp(self):
        self.client = Mock()
        self.metrics = Mock()
        self.state = server.ServerState(self.metrics, {("1", "1"): 30})

    def deliver(self, topic, payload, qos=0, retain=False):
        message = SimpleNamespace(topic=topic, payload=payload)
        server.on_mqtt_message(self.client, self.state, message)

    def test_plant_to_server(self):
        """A dry reading triggers one command. The next reading at 30% does not."""
        publisher = Mock()
        publisher.publish.side_effect = self.deliver
        for raw in (306, 307):
            plant.report_sensor(
                publisher,
                f"{plant.PLANT_TOPIC}/soilSensor",
                "moisture",
                plant.moisture_percent(raw),
            )
        self.client.publish.assert_called_once_with(plant.WATER_TOPIC, '{"seconds": 3}', qos=0)
        self.metrics.record_watering.assert_called_once_with("1", "1")

    def test_invalid_soil(self):
        """Malformed or out-of-range readings must never request water."""
        for value in ("false", "NaN", "-Infinity", "-1", "101", "null", "1" * 400, '"dry"'):
            with self.subTest(value=value):
                self.deliver("planter3000/1/1/soilSensor", ('{"moisture":' + value + "}").encode())
                self.client.publish.assert_not_called()

    def test_invalid_payload(self):
        """Record malformed JSON without terminating the MQTT callback."""
        self.deliver("planter3000/1/1/soilSensor", b"{")
        self.metrics.record_invalid_message.assert_called_once_with("soilSensor")
        self.client.publish.assert_not_called()

    def test_unknown_plant(self):
        """An unconfigured plant reports metrics only."""
        self.deliver("planter3000/1/99/soilSensor", b'{"moisture":0}')
        self.metrics.record_reading.assert_called_once_with("soilSensor", "moisture", 0, "1", "99")
        self.client.publish.assert_not_called()

    def test_fire_and_status(self):
        """Keep boolean fire readings separate from plain-text status messages."""
        self.deliver(f"{plant.PLANT_TOPIC}/onFire", b'{"fire":true}')
        self.deliver(plant.STATUS_TOPIC, b"offline")
        self.metrics.record_reading.assert_called_once_with("onFire", "fire", 1, "1", "1")
        self.metrics.record_status.assert_called_once_with("plant", False)
        self.client.publish.assert_not_called()

    def test_room_fallback(self):
        """Use BME280 climate data if DHT fails. Ignore missing UV and timestamps."""
        fallback = {"temperature_c": 21.22, "humidity_pct": 41, "pressure_hpa": 980}
        with patch.object(room_pi.dht, "read", return_value=None), patch.object(
            room_pi.bme, "read", return_value=fallback
        ), patch.object(room_pi.sunlight_sensor, "read", return_value=None):
            data = room_pi.read_all()
        self.deliver(room_pi.config.TOPIC_DATA, json.dumps(data).encode())
        self.assertEqual(self.metrics.record_reading.call_count, 3)
        self.metrics.record_reading.assert_any_call(
            "roomSensorData", "temperature", 21.2, "1", None
        )
        self.client.publish.assert_not_called()

    def test_room_retry(self):
        """Recreate a failed driver on the next reading."""
        factory = Mock(side_effect=[OSError("I2C"), Mock()])
        sensor = room_pi.Sensor("test", factory)
        self.assertIsNone(sensor.read())
        self.assertIsNotNone(sensor.read())
        self.assertEqual(factory.call_count, 2)

    def test_configuration(self):
        """Check broker settings, server subscriptions and plant identifiers together."""
        broker, plants = server.load_config(server.DEFAULT_CONFIG_PATH)
        for module in (plant, room_pi.config):
            self.assertEqual(
                (module.BROKER_HOST, module.BROKER_PORT), (broker["host"], broker["port"])
            )
        self.assertIn((str(plant.ROOM_ID), str(plant.PLANT_ID)), plants)
        topics = [
            room_pi.config.TOPIC_DATA,
            plant.STATUS_TOPIC,
            f"{plant.PLANT_TOPIC}/soilSensor",
            f"{plant.PLANT_TOPIC}/onFire",
        ]
        for topic in topics:
            self.assertTrue(
                any(server.mqtt.topic_matches_sub(sub, topic) for sub, _ in server.SUBSCRIPTIONS)
            )

    def test_server_shutdown(self):
        """Publish offline before disconnecting and flush pending metrics."""
        with patch("sys.argv", ["main.py"]), patch.object(
            server, "setup_mqtt_client", return_value=(self.client, self.metrics)
        ), patch.object(server.time, "sleep", side_effect=KeyboardInterrupt):
            server.main()
        self.client.publish.assert_called_once_with(
            server.STATUS_TOPIC, "offline", qos=0, retain=True
        )
        self.client.disconnect.assert_called_once_with()
        self.metrics.shutdown.assert_called_once_with()

    def test_metric_names(self):
        """Keep existing dashboard names stable when converting MQTT topic names."""
        self.assertEqual(telemetry.metric_name_part("soilSensor"), "soil_sensor")
        self.assertEqual(telemetry.metric_name_part("roomSensorData"), "room_sensor_data")

    def test_sensor_gauge(self):
        """Collect real OpenTelemetry data in memory without contacting Prometheus."""
        from opentelemetry.sdk.metrics.export import InMemoryMetricReader

        reader = InMemoryMetricReader()
        with patch.object(telemetry, "OTLPMetricExporter"), patch.object(
            telemetry, "PeriodicExportingMetricReader", return_value=reader
        ):
            metrics = telemetry.Telemetry()
        self.addCleanup(metrics.shutdown)
        self.state.telemetry = metrics
        self.deliver("planter3000/1/1/soilSensor", b'{"moisture":42}')
        scope = reader.get_metrics_data().resource_metrics[0].scope_metrics[0]
        gauge = next(
            m for m in scope.metrics if m.name == "planter3000.telemetry.soil_sensor.moisture"
        )
        point = gauge.data.data_points[0]
        self.assertEqual(point.value, 42)
        self.assertEqual(point.attributes, {"room": "1", "plant": "1"})

    def test_moisture_threshold_gauge(self):
        """Expose the configured thresholds with room and plant labels."""
        from opentelemetry.sdk.metrics.export import InMemoryMetricReader

        reader = InMemoryMetricReader()
        with patch.object(telemetry, "OTLPMetricExporter"), patch.object(
            telemetry, "PeriodicExportingMetricReader", return_value=reader
        ):
            metrics = telemetry.Telemetry()
        self.addCleanup(metrics.shutdown)
        metrics.record_thresholds({("1", "1"): 30.0, ("2", "1"): 45.0})
        scope = reader.get_metrics_data().resource_metrics[0].scope_metrics[0]
        gauge = next(m for m in scope.metrics if m.name == "planter3000.moisture.threshold")
        points = sorted(
            gauge.data.data_points,
            key=lambda point: (point.attributes["room"], point.attributes["plant"]),
        )
        self.assertEqual(
            [(p.attributes["room"], p.attributes["plant"], p.value) for p in points],
            [("1", "1", 30.0), ("2", "1", 45.0)],
        )
