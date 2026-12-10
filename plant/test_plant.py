"""Run from the project root with python -m unittest discover -s plant -v -b.

The tests replace GrovePi and the MQTT client with mocks. They check the
software contract without a Raspberry Pi, broker, network or real delays.
They cannot verify wiring, the physical soil response or broker permissions.
"""

import json
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, call, patch

if __package__:
    from . import plant
else:
    import plant


class SensorTests(unittest.TestCase):
    def setUp(self):
        self.grove = Mock()
        modules = patch.dict("sys.modules", grovepi=self.grove)
        modules.start()
        self.addCleanup(modules.stop)

    def test_scale(self):
        """Map ADC endpoints and Seeed's reference readings to one decimal place."""
        for raw, expected in [
            (0, 0.0),
            (300, 29.3),
            (512, 50.0),
            (700, 68.4),
            (950, 92.9),
            (1023, 100.0),
        ]:
            with self.subTest(raw=raw):
                self.grove.analogRead.return_value = raw
                self.assertEqual(plant.read_moisture(), expected)
                self.grove.analogRead.assert_called_with(0)

    def test_full_range(self):
        """A higher valid reading must never reduce the reported percentage."""
        values = [plant.moisture_percent(raw) for raw in range(1024)]
        self.assertEqual(values, sorted(values))
        self.assertTrue(all(0 <= value <= 100 for value in values))

    def test_server_threshold(self):
        """306 is below the server's 30% threshold, while 307 rounds to 30.0%."""
        self.assertEqual(plant.moisture_percent(306), 29.9)
        self.assertEqual(plant.moisture_percent(307), 30.0)

    def test_invalid_analog_readings(self):
        """Reject driver error codes and invalid types before publishing."""
        for raw in (-1, 1024, None, "500", 3.5, True):
            with self.subTest(raw=raw), self.assertRaises(ValueError):
                self.grove.analogRead.return_value = raw
                plant.read_moisture()

    def test_active_low_flame_sensor(self):
        """D2 low means flame detected. MQTT needs a boolean for either state."""
        for signal, expected in [(0, True), (1, False)]:
            self.grove.digitalRead.return_value = signal
            self.assertIs(plant.read_fire(), expected)
            self.grove.digitalRead.assert_called_with(2)

    def test_invalid_digital_readings(self):
        """An invalid D2 signal must not produce a false all-clear."""
        for signal in (-1, 2, None, "0"):
            with self.subTest(signal=signal), self.assertRaises(ValueError):
                self.grove.digitalRead.return_value = signal
                plant.read_fire()

    def run_cycles(self, count=1):
        """Interrupt the loop after the requested number of sensor cycles."""
        self.now = 0

        def wait(timeout):
            self.now += timeout
            if self.now >= count * 2:
                raise KeyboardInterrupt
            raise plant.Empty

        with patch("sys.argv", ["plant.py", "--mqtt"]), patch.object(
            plant, "start_mqtt"
        ) as start, patch.object(
            plant.time, "monotonic", side_effect=lambda: self.now
        ), patch.object(plant.Queue, "get", side_effect=wait) as get:
            plant.main()
        self.assertEqual(get.call_args_list, [call(timeout=2)] * count)
        return start.return_value

    def test_sensor_payloads(self):
        """Publish percentages and booleans as UTF-8 JSON on the agreed topics."""
        self.grove.analogRead.return_value = 700
        self.grove.digitalRead.return_value = 0
        client = self.run_cycles()
        self.grove.pinMode.assert_any_call(2, "INPUT")
        self.grove.pinMode.assert_any_call(3, "OUTPUT")
        soil, fire, _ = client.publish.call_args_list
        self.assertEqual(soil[0][0], "planter3000/1/1/soilSensor")
        self.assertEqual(json.loads(soil[0][1].decode("utf-8")), {"moisture": 68.4})
        self.assertEqual(fire[0][0], "planter3000/1/1/onFire")
        self.assertIs(json.loads(fire[0][1].decode("utf-8"))["fire"], True)

    def test_sensor_recovery(self):
        """Skip only the failed sensor and retry it on the next cycle."""
        self.grove.analogRead.side_effect = [OSError("I2C"), 512]
        self.grove.digitalRead.side_effect = [1, -1]
        client = self.run_cycles(2)
        topics = [entry[0][0] for entry in client.publish.call_args_list]
        self.assertEqual(
            topics,
            ["planter3000/1/1/onFire", "planter3000/1/1/soilSensor", "planter3000/status/plant"],
        )

    def test_shutdown(self):
        """A normal interrupt publishes retained offline status and ends the loop."""
        self.grove.analogRead.return_value = 0
        self.grove.digitalRead.return_value = 1
        client = self.run_cycles()
        client.publish.assert_called_with("planter3000/status/plant", "offline", qos=0, retain=True)
        client.publish.return_value.wait_for_publish.assert_called_once_with(timeout=2)
        client.disconnect.assert_called_once_with()
        client.loop_stop.assert_called_once_with()


class PumpTests(unittest.TestCase):
    """Exercise the real MQTT callback and pump loop with a simulated clock."""

    def setUp(self):
        self.grove = Mock()
        self.grove.analogRead.return_value = 500
        self.grove.digitalRead.return_value = 1
        self.now = 0
        self.writes = []
        self.grove.digitalWrite.side_effect = lambda pin, value: self.writes.append(
            (self.now, pin, value)
        )

    def run_commands(self, commands, end):
        """Deliver (arrival time, seconds) pairs while simulating queue timeouts."""
        queue = plant.Queue(maxsize=1)
        receive = queue.get

        def wait(timeout):
            deadline = self.now + timeout
            if commands and commands[0][0] <= min(end, deadline):
                self.now, seconds = commands.pop(0)
                message = SimpleNamespace(
                    topic=plant.WATER_TOPIC,
                    retain=False,
                    payload=json.dumps({"seconds": seconds}).encode(),
                )
                plant.handle_watering(None, queue, message)
                return receive(block=False)
            if deadline >= end:
                self.now = end
                raise KeyboardInterrupt
            self.now = deadline
            raise plant.Empty

        with patch.dict("sys.modules", grovepi=self.grove), patch(
            "sys.argv", ["plant.py", "--mqtt"]
        ), patch.object(plant, "start_mqtt"), patch.object(
            plant.time, "monotonic", side_effect=lambda: self.now
        ), patch.object(plant, "Queue", return_value=queue), patch.object(
            queue, "get", side_effect=wait
        ):
            plant.main()

    def test_timing(self):
        """Ignore overlap, keep polling sensors and accept a later fractional run."""
        self.run_commands([(0.5, 3), (2, 3), (4, 0.25)], end=5)
        self.assertEqual(
            self.writes, [(0, 3, 0), (0.5, 3, 1), (3.5, 3, 0), (4, 3, 1), (4.25, 3, 0), (5, 3, 0)]
        )
        self.assertEqual(self.grove.analogRead.call_count, 3)

    def test_interrupted_run(self):
        """Stopping the service during watering must immediately drive D3 low."""
        self.run_commands([(1, 3)], end=1.5)
        self.assertEqual(self.writes, [(0, 3, 0), (1, 3, 1), (1.5, 3, 0)])

    def test_invalid_requests(self):
        """Ignore retained, misdirected, malformed or out-of-bounds commands."""
        queue = plant.Queue(maxsize=1)
        message = SimpleNamespace(topic=plant.WATER_TOPIC, retain=False)
        for payload in [b"{", b"{}", b"[]", b"null"] + [
            json.dumps({"seconds": value}).encode()
            for value in (0, -1, 61, True, "3", None, float("nan"), float("inf"))
        ]:
            message.payload = payload
            plant.handle_watering(None, queue, message)
            self.assertTrue(queue.empty(), payload)
        message.payload = b'{"seconds": 3}'
        message.retain = True
        plant.handle_watering(None, queue, message)
        message.retain = False
        message.topic = "planter3000/1/2/waterPlant"
        plant.handle_watering(None, queue, message)
        self.assertTrue(queue.empty())


class MqttTests(unittest.TestCase):
    def test_connect(self):
        """Subscribe to watering requests and retain online status on connection."""
        client = Mock()
        plant.on_connect(client, None, None, SimpleNamespace(is_failure=False), None)
        client.subscribe.assert_called_once_with("planter3000/1/1/waterPlant", qos=0)
        client.publish.assert_called_once_with(
            "planter3000/status/plant", "online", qos=0, retain=True
        )

    def test_refused_connection(self):
        """Do not announce online status when the broker refuses the connection."""
        client = Mock()
        plant.on_connect(client, None, None, SimpleNamespace(is_failure=True), None)
        client.subscribe.assert_not_called()
        client.publish.assert_not_called()

    def test_disconnected(self):
        """Keep readings visible locally while the broker is unavailable."""
        client = Mock()
        client.is_connected.return_value = False
        with patch("builtins.print") as output:
            plant.report_sensor(client, "soil", "moisture", 50.0)
        output.assert_called_once_with("soil", '{"moisture": 50.0}')
        client.publish.assert_not_called()

    def test_simulation(self):
        """Simulation prints both example readings without a driver or broker."""
        with patch.dict("sys.modules", grovepi=None), patch(
            "sys.argv", ["plant.py", "--simulate"]
        ), patch.object(plant, "start_mqtt") as start, patch("builtins.print") as output:
            plant.main()
        start.assert_not_called()
        output.assert_any_call("planter3000/1/1/soilSensor", '{"moisture": 50.0}')
        output.assert_any_call("planter3000/1/1/onFire", '{"fire": false}')
