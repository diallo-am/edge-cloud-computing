import random
import unittest

from main import SensorSimulator


class SensorSimulatorTests(unittest.TestCase):
    def test_generated_reading_matches_edge_payload(self) -> None:
        reading = SensorSimulator(
            device_id="test-device",
            anomaly_rate=0,
            rng=random.Random(1),
        ).generate()
        payload = reading.model_dump(mode="json")

        self.assertEqual(payload["device_id"], "test-device")
        self.assertIn("timestamp", payload)
        self.assertEqual(
            set(payload),
            {
                "device_id",
                "timestamp",
                "temperature",
                "humidity",
                "pressure",
                "acceleration",
                "gyroscope",
                "voltage",
                "current",
                "gps",
            },
        )
        self.assertEqual(set(payload["acceleration"]), {"x", "y", "z"})
        self.assertEqual(set(payload["gyroscope"]), {"x", "y", "z"})
        self.assertEqual(set(payload["gps"]), {"lat", "lon"})

    def test_anomaly_rate_one_generates_an_out_of_range_value(self) -> None:
        reading = SensorSimulator(
            anomaly_rate=1,
            rng=random.Random(2),
        ).generate()

        self.assertTrue(
            reading.temperature < 10 or reading.temperature > 30
            or reading.humidity < 20 or reading.humidity > 85
            or reading.pressure < 950 or reading.pressure > 1050
            or reading.voltage < 2.5 or reading.voltage > 5.5
            or reading.current < 0 or reading.current > 3
        )

    def test_exponential_filter_smooths_vector_readings(self) -> None:
        simulator = SensorSimulator(anomaly_rate=0, rng=random.Random(3))
        first = simulator.generate()
        second = simulator.generate()

        self.assertNotEqual(first.acceleration.x, second.acceleration.x)
        self.assertLess(abs(second.acceleration.x), 0.2)


if __name__ == "__main__":
    unittest.main()
