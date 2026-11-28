import asyncio
import logging
import os
import random
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from typing import AsyncIterator

import httpx
from fastapi import FastAPI
from pydantic import BaseModel


logging.basicConfig(level=os.getenv("LOG_LEVEL", "INFO"))
logger = logging.getLogger("microservice-a")


def positive_float(name: str, default: str) -> float:
    value = float(os.getenv(name, default))
    if value <= 0:
        raise ValueError(f"{name} doit être strictement positif")
    return value


EDGE_URL = os.getenv("EDGE_URL", "http://localhost:8001/traiter")
DEVICE_ID = os.getenv("DEVICE_ID", "edge-node-01")
INTERVAL_SECONDS = positive_float("INTERVAL_SECONDS", "1")
HTTP_TIMEOUT_SECONDS = positive_float("HTTP_TIMEOUT_SECONDS", "5")
ANOMALY_RATE = float(os.getenv("ANOMALY_RATE", "0.02"))
if not 0 <= ANOMALY_RATE <= 1:
    raise ValueError("ANOMALY_RATE doit être compris entre 0 et 1")


class Vec3(BaseModel):
    x: float
    y: float
    z: float


class GPS(BaseModel):
    lat: float
    lon: float


class SensorReading(BaseModel):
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


class ExponentialFilter:
    def __init__(self, alpha: float = 0.25) -> None:
        self.alpha = alpha
        self.value: float | None = None

    def update(self, value: float) -> float:
        if self.value is None:
            self.value = value
        else:
            self.value = self.alpha * value + (1 - self.alpha) * self.value
        return self.value


class SensorSimulator:
    def __init__(
        self,
        device_id: str = DEVICE_ID,
        anomaly_rate: float = ANOMALY_RATE,
        rng: random.Random | None = None,
    ) -> None:
        self.device_id = device_id
        self.anomaly_rate = anomaly_rate
        self.rng = rng or random.Random()
        self.vector_filters = {
            name: {axis: ExponentialFilter() for axis in ("x", "y", "z")}
            for name in ("acceleration", "gyroscope")
        }

    def _filtered_vector(self, name: str, values: dict[str, float]) -> dict[str, float]:
        return {
            axis: self.vector_filters[name][axis].update(value)
            for axis, value in values.items()
        }

    def generate(self) -> SensorReading:
        values = {
            "temperature": self.rng.gauss(22.0, 1.5),
            "humidity": self.rng.gauss(60.0, 6.0),
            "pressure": self.rng.gauss(1013.0, 4.0),
            "voltage": self.rng.gauss(3.3, 0.04),
            "current": max(0.0, self.rng.gauss(0.5, 0.1)),
        }

        if self.rng.random() < self.anomaly_rate:
            field = self.rng.choice(tuple(values))
            thresholds = {
                "temperature": (10.0, 30.0),
                "humidity": (20.0, 85.0),
                "pressure": (950.0, 1050.0),
                "voltage": (2.5, 5.5),
                "current": (0.0, 3.0),
            }
            minimum, maximum = thresholds[field]
            values[field] = maximum + 5.0 if self.rng.random() < 0.5 else minimum - 1.0

        acceleration = self._filtered_vector(
            "acceleration",
            {
                "x": self.rng.gauss(0.0, 0.05),
                "y": self.rng.gauss(0.0, 0.05),
                "z": self.rng.gauss(9.81, 0.05),
            },
        )
        gyroscope = self._filtered_vector(
            "gyroscope",
            {
                "x": self.rng.gauss(0.0, 0.003),
                "y": self.rng.gauss(0.0, 0.003),
                "z": self.rng.gauss(0.0, 0.003),
            },
        )

        return SensorReading(
            device_id=self.device_id,
            timestamp=datetime.now(timezone.utc),
            **values,
            acceleration=acceleration,
            gyroscope=gyroscope,
            gps={
                "lat": self.rng.gauss(35.5765, 0.00005),
                "lon": self.rng.gauss(-5.3682, 0.00005),
            },
        )


state = {
    "mesures_envoyees": 0,
    "erreurs_envoi": 0,
    "derniere_mesure": None,
    "derniere_erreur": None,
}


async def produce_and_send() -> None:
    simulator = SensorSimulator()
    async with httpx.AsyncClient(timeout=HTTP_TIMEOUT_SECONDS) as client:
        while True:
            reading = simulator.generate()
            try:
                response = await client.post(
                    EDGE_URL,
                    json=reading.model_dump(mode="json"),
                )
                response.raise_for_status()
            except httpx.HTTPError as error:
                state["erreurs_envoi"] += 1
                state["derniere_erreur"] = type(error).__name__
                logger.warning("Échec d’envoi vers le service Edge : %s", error)
            else:
                state["mesures_envoyees"] += 1
                state["derniere_mesure"] = reading.timestamp.isoformat()
                state["derniere_erreur"] = None
            await asyncio.sleep(INTERVAL_SECONDS)


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    task = asyncio.create_task(produce_and_send())
    try:
        yield
    finally:
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass


app = FastAPI(title="Microservice A - Simulateur IoT", lifespan=lifespan)


@app.get("/health")
def health() -> dict:
    return {
        "status": "ok",
        "device_id": DEVICE_ID,
        "edge_url": EDGE_URL,
        **state,
    }


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="0.0.0.0", port=8002)
