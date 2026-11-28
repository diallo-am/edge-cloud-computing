import asyncio
import json
import logging
import os
import sqlite3
import time
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import AsyncIterator

import httpx
from fastapi import FastAPI
from pydantic import BaseModel, ValidationError


logging.basicConfig(level=os.getenv("LOG_LEVEL", "INFO"))
logger = logging.getLogger("microservice-c")


def positive_float(name: str, default: str) -> float:
    value = float(os.getenv(name, default))
    if value <= 0:
        raise ValueError(f"{name} doit être strictement positif")
    return value


EDGE_AGGREGATE_URL = os.getenv(
    "EDGE_AGGREGATE_URL",
    "http://localhost:8001/agregat",
)
CLOUD_DATA_URL = os.getenv("CLOUD_DATA_URL", "http://localhost:8000/data")
SPOOL_DB_PATH = Path(os.getenv("SPOOL_DB_PATH", "data/pending.sqlite3"))
POLL_INTERVAL_SECONDS = positive_float("POLL_INTERVAL_SECONDS", "300")
RETRY_INTERVAL_SECONDS = positive_float("RETRY_INTERVAL_SECONDS", "10")
HTTP_TIMEOUT_SECONDS = positive_float("HTTP_TIMEOUT_SECONDS", "10")
API_KEY = os.getenv("API_KEY", "")


class Vec3(BaseModel):
    x: float
    y: float
    z: float


class GPS(BaseModel):
    lat: float
    lon: float


class CloudSensorPayload(BaseModel):
    device_id: str
    timestamp: datetime
    temperature: float
    humidity: float
    pressure: float
    acceleration: Vec3
    gyroscope: Vec3
    voltage: float
    current: float
    gps: GPS


@dataclass(frozen=True)
class PendingAggregate:
    id: int
    payload: dict


class AggregateSpool:
    def __init__(self, path: Path) -> None:
        self.path = path
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with sqlite3.connect(self.path) as connection:
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS pending_aggregates (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    payload TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    attempts INTEGER NOT NULL DEFAULT 0,
                    last_error TEXT
                )
                """
            )

    def enqueue(self, payload: dict) -> None:
        with sqlite3.connect(self.path) as connection:
            connection.execute(
                "INSERT INTO pending_aggregates (payload, created_at) VALUES (?, ?)",
                (
                    json.dumps(payload, separators=(",", ":"), allow_nan=False),
                    datetime.now(timezone.utc).isoformat(),
                ),
            )

    def next(self) -> PendingAggregate | None:
        with sqlite3.connect(self.path) as connection:
            row = connection.execute(
                "SELECT id, payload FROM pending_aggregates ORDER BY id LIMIT 1"
            ).fetchone()
        if row is None:
            return None
        return PendingAggregate(id=row[0], payload=json.loads(row[1]))

    def record_failure(self, aggregate_id: int, error_name: str) -> None:
        with sqlite3.connect(self.path) as connection:
            connection.execute(
                """
                UPDATE pending_aggregates
                SET attempts = attempts + 1, last_error = ?
                WHERE id = ?
                """,
                (error_name, aggregate_id),
            )

    def acknowledge(self, aggregate_id: int) -> None:
        with sqlite3.connect(self.path) as connection:
            connection.execute(
                "DELETE FROM pending_aggregates WHERE id = ?",
                (aggregate_id,),
            )

    def count(self) -> int:
        with sqlite3.connect(self.path) as connection:
            row = connection.execute(
                "SELECT COUNT(*) FROM pending_aggregates"
            ).fetchone()
        return int(row[0])


state = {
    "agregats_recus": 0,
    "agregats_transmis": 0,
    "erreurs_edge": 0,
    "erreurs_cloud": 0,
    "derniere_reception": None,
    "derniere_transmission": None,
    "derniere_erreur_edge": None,
    "derniere_erreur_cloud": None,
}
spool: AggregateSpool | None = None


def normalize_aggregate(data: dict) -> dict:
    payload = CloudSensorPayload.model_validate(data)
    return payload.model_dump(mode="json")


async def collect_aggregate(
    client: httpx.AsyncClient,
    queue: AggregateSpool,
) -> bool:
    try:
        response = await client.get(EDGE_AGGREGATE_URL)
        response.raise_for_status()
        result = response.json()
        if not isinstance(result, dict):
            raise ValueError("Réponse Edge invalide : un objet JSON était attendu")
        if result.get("statut") == "vide":
            state["derniere_erreur_edge"] = None
            return True
        aggregate = result.get("agregat")
        if result.get("statut") != "ok" or not isinstance(aggregate, dict):
            raise ValueError("Réponse Edge invalide : agrégat absent")
        queue.enqueue(normalize_aggregate(aggregate))
    except httpx.HTTPError as error:
        state["erreurs_edge"] += 1
        state["derniere_erreur_edge"] = type(error).__name__
        logger.warning("Échec de lecture de l’agrégat Edge : %s", error)
        return False
    except (ValueError, ValidationError, sqlite3.Error) as error:
        state["erreurs_edge"] += 1
        state["derniere_erreur_edge"] = type(error).__name__
        logger.exception("Impossible de mettre l’agrégat Edge en file d’attente")
        return False

    state["agregats_recus"] += 1
    state["derniere_reception"] = datetime.now(timezone.utc).isoformat()
    state["derniere_erreur_edge"] = None
    return True


async def deliver_pending(
    client: httpx.AsyncClient,
    queue: AggregateSpool,
) -> bool:
    while True:
        try:
            aggregate = queue.next()
        except (sqlite3.Error, ValueError, json.JSONDecodeError) as error:
            state["erreurs_cloud"] += 1
            state["derniere_erreur_cloud"] = type(error).__name__
            logger.exception("Impossible de lire la file d’attente persistante")
            return False
        if aggregate is None:
            return True

        try:
            response = await client.post(
                CLOUD_DATA_URL,
                json=aggregate.payload,
                headers={"X-API-Key": API_KEY},
            )
            response.raise_for_status()
            queue.acknowledge(aggregate.id)
        except httpx.HTTPError as error:
            try:
                queue.record_failure(aggregate.id, type(error).__name__)
            except sqlite3.Error:
                logger.exception("Impossible d’enregistrer l’échec de transmission")
            state["erreurs_cloud"] += 1
            state["derniere_erreur_cloud"] = type(error).__name__
            logger.warning("Échec de transmission vers l’API Cloud : %s", error)
            return False
        except sqlite3.Error as error:
            state["erreurs_cloud"] += 1
            state["derniere_erreur_cloud"] = type(error).__name__
            logger.exception("Impossible de confirmer la transmission Cloud")
            return False

        state["agregats_transmis"] += 1
        state["derniere_transmission"] = datetime.now(timezone.utc).isoformat()
        state["derniere_erreur_cloud"] = None


async def synchronize(queue: AggregateSpool) -> None:
    async with httpx.AsyncClient(timeout=HTTP_TIMEOUT_SECONDS) as client:
        next_poll = 0.0
        while True:
            now = time.monotonic()
            poll_succeeded = True
            if now >= next_poll:
                poll_succeeded = await collect_aggregate(client, queue)
                interval = POLL_INTERVAL_SECONDS if poll_succeeded else RETRY_INTERVAL_SECONDS
                next_poll = time.monotonic() + interval

            delivery_succeeded = await deliver_pending(client, queue)
            if not delivery_succeeded:
                next_poll = min(
                    next_poll,
                    time.monotonic() + RETRY_INTERVAL_SECONDS,
                )

            delay = max(0.1, next_poll - time.monotonic())
            await asyncio.sleep(delay)


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    global spool
    if not API_KEY.strip():
        raise RuntimeError("La variable API_KEY doit être définie pour le Microservice C")
    spool = AggregateSpool(SPOOL_DB_PATH)
    task = asyncio.create_task(synchronize(spool))
    try:
        yield
    finally:
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass


app = FastAPI(title="Microservice C - Synchronisation Edge-Cloud", lifespan=lifespan)


@app.get("/health")
def health() -> dict:
    pending = spool.count() if spool is not None else 0
    return {
        "status": "ok",
        "pending_aggregates": pending,
        **state,
    }


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="0.0.0.0", port=8003)
