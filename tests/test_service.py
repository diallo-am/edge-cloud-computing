import json
import os
import threading
import unittest
from http.server import ThreadingHTTPServer
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from unittest.mock import patch

import service


class ServiceTests(unittest.TestCase):
    def setUp(self):
        self.config = service.Config(role="edge", token="test-token")
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), service.make_handler(self.config))
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.base_url = f"http://127.0.0.1:{self.server.server_port}"

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join()

    def request(self, path, body=None, token="test-token"):
        data = json.dumps(body).encode() if body is not None else None
        request = Request(self.base_url + path, data=data)
        if token is not None:
            request.add_header("Authorization", "Bearer " + token)
        if data is not None:
            request.add_header("Content-Type", "application/json")
        try:
            response = urlopen(request)
        except HTTPError as error:
            response = error
        return response.code, json.loads(response.read())

    def test_local_processing_requires_authentication_and_computes_result(self):
        status, _ = self.request("/process", {"values": [1, 2, 6]}, token=None)
        self.assertEqual(status, 401)

        status, result = self.request("/process", {"values": [1, 2, 6]})
        self.assertEqual(status, 200)
        self.assertEqual((result["count"], result["sum"], result["mean"]), (3, 9, 3))
        self.assertGreaterEqual(result["processing_time_ms"], 0)

    def test_invalid_values_are_rejected(self):
        status, _ = self.request("/process", {"values": [True]})
        self.assertEqual(status, 400)
        status, _ = self.request("/process", {"values": []})
        self.assertEqual(status, 400)
        status, _ = self.request("/process", {"values": [10**1000]})
        self.assertEqual(status, 400)
        status, _ = self.request("/process", {"values": [1e308, 1e308]})
        self.assertEqual(status, 400)

    def test_cloud_proxy_reports_round_trip_latency(self):
        with patch("service.cloud_process", return_value={"result": {"mean": 4}, "round_trip_ms": 125.0}):
            status, result = self.request("/process/cloud", {"values": [4]})
        self.assertEqual(status, 200)
        self.assertEqual(result["round_trip_ms"], 125.0)
        self.assertEqual(result["result"]["mean"], 4)

    def test_benchmark_reports_measured_thresholds(self):
        with patch("service.cloud_process", return_value={"result": {}, "round_trip_ms": 125.0}):
            status, result = self.request("/benchmark", {"values": [1, 2], "iterations": 2})
        self.assertEqual(status, 200)
        self.assertTrue(result["edge_under_10ms"])
        self.assertTrue(result["cloud_over_100ms"])

    def test_cloud_url_requires_https(self):
        for url in ("http://cloud.example", "ftp://cloud.example", ""):
            with self.subTest(url=url), self.assertRaises(ValueError):
                service.validate_cloud_url(url)

    def test_service_requires_a_strong_token(self):
        with patch.dict(os.environ, {"API_TOKEN": "short"}, clear=True):
            with self.assertRaisesRegex(ValueError, "at least 32 ASCII characters"):
                service.load_config()


if __name__ == "__main__":
    unittest.main()
