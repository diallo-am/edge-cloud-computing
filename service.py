import hmac
import json
import math
import os
import ssl
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit


MAX_BODY_BYTES = 1_048_576
MAX_VALUES = 10_000


@dataclass(frozen=True)
class Config:
    role: str
    token: str
    cloud_url: str = ""
    cloud_token: str = ""
    cloud_ca_file: str = ""
    certificate_file: str = ""
    key_file: str = ""
    host: str = "0.0.0.0"
    port: int = 8443


def load_config():
    role = os.environ.get("SERVICE_ROLE", "edge").lower()
    token = os.environ.get("API_TOKEN", "")
    cert = os.environ.get("TLS_CERT_FILE", "/certs/server.crt")
    key = os.environ.get("TLS_KEY_FILE", "/certs/server.key")
    if role not in {"edge", "cloud"}:
        raise ValueError("SERVICE_ROLE must be 'edge' or 'cloud'")
    if len(token) < 32 or not token.isascii():
        raise ValueError("API_TOKEN must be at least 32 ASCII characters")
    if not os.path.isfile(cert) or not os.path.isfile(key):
        raise ValueError("TLS certificate and key files must exist")
    cloud_url = os.environ.get("CLOUD_URL", "").rstrip("/")
    if role == "edge":
        validate_cloud_url(cloud_url)
    cloud_token = os.environ.get("CLOUD_API_TOKEN", token)
    if len(cloud_token) < 32 or not cloud_token.isascii():
        raise ValueError("CLOUD_API_TOKEN must be at least 32 ASCII characters")
    return Config(
        role=role,
        token=token,
        cloud_url=cloud_url,
        cloud_token=cloud_token,
        cloud_ca_file=os.environ.get("CLOUD_CA_FILE", ""),
        certificate_file=cert,
        key_file=key,
        host=os.environ.get("HOST", "0.0.0.0"),
        port=int(os.environ.get("PORT", "8443")),
    )


def validate_cloud_url(url):
    parsed = urlsplit(url)
    if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password:
        raise ValueError("CLOUD_URL must be an HTTPS URL without embedded credentials")
    if parsed.query or parsed.fragment:
        raise ValueError("CLOUD_URL must not contain a query or fragment")


def is_finite_number(value):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return False
    try:
        return math.isfinite(value)
    except OverflowError:
        return False


def process_values(payload):
    values = payload.get("values")
    if (
        not isinstance(values, list)
        or not values
        or len(values) > MAX_VALUES
        or any(not is_finite_number(value) for value in values)
    ):
        raise ValueError(f"values must contain 1 to {MAX_VALUES} finite numbers")
    started = time.perf_counter()
    total = sum(values)
    if not is_finite_number(total):
        raise ValueError("the sum of values must be finite")
    return {
        "count": len(values),
        "sum": total,
        "mean": total / len(values),
        "processing_time_ms": (time.perf_counter() - started) * 1000,
    }


def cloud_process(config, payload):
    context = ssl.create_default_context(cafile=config.cloud_ca_file or None)
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    request = urllib.request.Request(
        f"{config.cloud_url}/process",
        data=json.dumps(payload, allow_nan=False).encode(),
        headers={
            "Authorization": "Bearer " + config.cloud_token,
            "Content-Type": "application/json",
        },
        method="POST",
    )
    started = time.perf_counter()
    try:
        with urllib.request.urlopen(request, context=context, timeout=5) as response:
            data = response.read(MAX_BODY_BYTES + 1)
            if len(data) > MAX_BODY_BYTES:
                raise ValueError("Cloud response is too large")
            result = json.loads(data)
    except (urllib.error.URLError, TimeoutError, ValueError) as error:
        raise RuntimeError("Cloud service request failed") from error
    return {
        "result": result,
        "round_trip_ms": (time.perf_counter() - started) * 1000,
    }


def make_handler(config):
    class Handler(BaseHTTPRequestHandler):
        def _json(self, status, body):
            encoded = json.dumps(body, allow_nan=False).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(encoded)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(encoded)

        def _authorized(self):
            supplied = self.headers.get("Authorization", "")
            expected = "Bearer " + config.token
            return hmac.compare_digest(supplied.encode(), expected.encode())

        def _payload(self):
            try:
                length = int(self.headers.get("Content-Length", ""))
            except ValueError:
                raise ValueError("A valid Content-Length header is required") from None
            if length < 0 or length > MAX_BODY_BYTES:
                raise ValueError("Request body is too large")
            try:
                payload = json.loads(self.rfile.read(length))
            except (json.JSONDecodeError, UnicodeDecodeError):
                raise ValueError("Request body must be valid JSON") from None
            if not isinstance(payload, dict):
                raise ValueError("Request body must be a JSON object")
            return payload

        def do_GET(self):
            if not self._authorized():
                self._json(401, {"error": "unauthorized"})
                return
            if self.path == "/health":
                self._json(200, {"status": "ok", "role": config.role})
            else:
                self._json(404, {"error": "not found"})

        def do_POST(self):
            if not self._authorized():
                self._json(401, {"error": "unauthorized"})
                return
            try:
                payload = self._payload()
                if self.path == "/process":
                    self._json(200, process_values(payload))
                elif self.path == "/process/cloud" and config.role == "edge":
                    self._json(200, cloud_process(config, payload))
                elif self.path == "/benchmark" and config.role == "edge":
                    self._benchmark(payload)
                else:
                    self._json(404, {"error": "not found"})
            except ValueError as error:
                self._json(400, {"error": str(error)})
            except RuntimeError as error:
                self._json(502, {"error": str(error)})

        def _benchmark(self, payload):
            values = payload.get("values")
            iterations = payload.get("iterations", 3)
            if isinstance(iterations, bool) or not isinstance(iterations, int) or not 1 <= iterations <= 10:
                raise ValueError("iterations must be an integer from 1 to 10")
            process_values({"values": values})
            edge_times = []
            cloud_times = []
            for _ in range(iterations):
                started = time.perf_counter()
                process_values({"values": values})
                edge_times.append((time.perf_counter() - started) * 1000)
                cloud_times.append(cloud_process(config, {"values": values})["round_trip_ms"])
            edge_avg = sum(edge_times) / iterations
            cloud_avg = sum(cloud_times) / iterations
            self._json(
                200,
                {
                    "iterations": iterations,
                    "edge_average_ms": edge_avg,
                    "cloud_round_trip_average_ms": cloud_avg,
                    "edge_under_10ms": edge_avg < 10,
                    "cloud_over_100ms": cloud_avg > 100,
                },
            )

        def log_message(self, _format, *_args):
            return

    return Handler


def serve(config):
    server = ThreadingHTTPServer((config.host, config.port), make_handler(config))
    server.daemon_threads = True
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    context.load_cert_chain(config.certificate_file, config.key_file)
    server.socket = context.wrap_socket(server.socket, server_side=True)
    print(f"Serving {config.role} API over HTTPS on {config.host}:{config.port}", flush=True)
    server.serve_forever()


if __name__ == "__main__":
    serve(load_config())
