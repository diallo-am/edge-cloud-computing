# Hybrid Edge–Cloud Computing

A small, runnable reference implementation of authenticated Edge and Cloud
processing services. The Edge service handles requests locally and can forward
work to the Cloud over verified HTTPS. Both services run on Python's standard
library and are suitable for an ARM64 Raspberry Pi 5.

## Run with Docker Compose

Create a local self-signed certificate trusted by both services. The DNS names
must include `edge` and `cloud` so TLS hostname verification succeeds:

```sh
mkdir -p certs
openssl req -x509 -newkey rsa:3072 -nodes -days 365 \
  -keyout certs/server.key -out certs/server.crt \
  -subj '/CN=edge-cloud' \
  -addext 'subjectAltName=DNS:edge,DNS:cloud,IP:127.0.0.1'
chmod 600 certs/server.key
export DOCKER_UID="$(id -u)"
export DOCKER_GID="$(id -g)"
export API_TOKEN="$(python3 -c 'import secrets; print(secrets.token_urlsafe(32))')"
docker compose up --build
```

The certificate and key are mounted read-only and are excluded from Git. For
production, replace this certificate with one issued by your private or public
certificate authority and keep `API_TOKEN` in a secrets manager. Do not expose
the development certificate or reuse its token in production.
Tokens must contain at least 32 ASCII characters. Set `CLOUD_API_TOKEN` to a
separate value when the Edge and Cloud should use different credentials.

The Edge API listens on HTTPS port `8443` and the Cloud API on `8444`. All
routes require a valid bearer token in the `Authorization` header, and the Edge
verifies the Cloud certificate chain and hostname. The Cloud URL is required to
use HTTPS.

## API

Send a list of numeric values for local processing:

```sh
curl --cacert certs/server.crt --oauth2-bearer "$API_TOKEN" \
  -H 'Content-Type: application/json' \
  -d '{"values":[1,2,3]}' https://localhost:8443/process
```

- `GET /health` reports the service role (authentication required).
- `POST /process` computes count, sum, mean, and local processing time.
- `POST /process/cloud` (Edge only) forwards the same payload to Cloud and
  reports the Cloud result and measured network round-trip time.
- `POST /benchmark` (Edge only) accepts `{"values":[...],"iterations":3}` and
  compares local processing time with Cloud round-trip time. Iterations are
  limited to 1–10. The `<10 ms` and `>100 ms` indicators report measured results;
  they are not guaranteed thresholds because actual latency depends on the
  Edge hardware, network, and Cloud deployment.

## Tests

Run the standard-library tests with:

```sh
python3 -m unittest discover -s tests -v
```

The service can also be started directly with `python3 service.py` after
setting `SERVICE_ROLE`, `API_TOKEN`, `TLS_CERT_FILE`, and `TLS_KEY_FILE`. The
Edge role additionally requires `CLOUD_URL` (HTTPS); use `CLOUD_API_TOKEN` to
set a separate Cloud credential and `CLOUD_CA_FILE` to configure the trusted
CA bundle. The TLS server certificate and private key must be available at
`TLS_CERT_FILE` and `TLS_KEY_FILE`.
