import tempfile
import unittest
from pathlib import Path

from main import AggregateSpool, normalize_aggregate


def aggregate() -> dict:
    return {
        "device_id": "edge-node-01",
        "timestamp": "2026-05-05T14:32:01.123Z",
        "temperature": 25.0,
        "humidity": 60.0,
        "pressure": 1013.0,
        "acceleration": {"x": 0.12, "y": -0.03, "z": 9.81},
        "gyroscope": {"x": 0.001, "y": 0.002, "z": -0.001},
        "voltage": 3.3,
        "current": 0.5,
        "gps": {"lat": 35.5765, "lon": -5.3682},
        "nb_mesures": 5,
    }


class MicroserviceCTests(unittest.TestCase):
    def test_normalize_removes_edge_only_metadata(self) -> None:
        normalized = normalize_aggregate(aggregate())

        self.assertNotIn("nb_mesures", normalized)
        self.assertEqual(normalized["device_id"], "edge-node-01")
        self.assertEqual(normalized["temperature"], 25.0)

    def test_spool_persists_pending_aggregates_in_order(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "pending.sqlite3"
            first = normalize_aggregate(aggregate())
            second = {**first, "temperature": 26.0}
            queue = AggregateSpool(path)
            queue.enqueue(first)
            queue.enqueue(second)

            restarted_queue = AggregateSpool(path)
            queued_first = restarted_queue.next()
            self.assertIsNotNone(queued_first)
            assert queued_first is not None
            self.assertEqual(queued_first.payload["temperature"], 25.0)
            restarted_queue.acknowledge(queued_first.id)
            queued_second = restarted_queue.next()
            self.assertIsNotNone(queued_second)
            assert queued_second is not None
            self.assertEqual(queued_second.payload["temperature"], 26.0)
            self.assertEqual(restarted_queue.count(), 1)

    def test_normalize_rejects_missing_cloud_fields(self) -> None:
        invalid = aggregate()
        invalid.pop("gps")

        with self.assertRaises(ValueError):
            normalize_aggregate(invalid)


if __name__ == "__main__":
    unittest.main()
