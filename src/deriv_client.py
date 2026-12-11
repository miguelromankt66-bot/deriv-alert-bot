"""Cliente WebSocket asíncrono para leer velas históricas desde la API oficial de Deriv."""

from __future__ import annotations

import asyncio
import json
import logging
from typing import Any

import websockets

from src.config import TIMEFRAME_SECONDS
from src.models import Candle

logger = logging.getLogger(__name__)


class DerivAPIError(RuntimeError):
    """Error devuelto por la API de Deriv."""


class DerivClient:
    """Cliente ligero de solo lectura para la API WebSocket de Deriv."""

    def __init__(self, ws_url: str, timeout: float = 15.0) -> None:
        self.ws_url = ws_url
        self.timeout = timeout
        self._ws: Any = None
        self._req_id = 0
        self._lock = asyncio.Lock()

    async def __aenter__(self) -> "DerivClient":
        await self.connect()
        return self

    async def __aexit__(self, exc_type, exc, tb) -> None:
        await self.close()

    async def connect(self) -> None:
        if self._ws is not None:
            return
        logger.info("Conectando a Deriv WebSocket: %s", self.ws_url)
        self._ws = await asyncio.wait_for(
            websockets.connect(
                self.ws_url,
                ping_interval=25,
                ping_timeout=15,
            ),
            timeout=self.timeout,
        )

    async def close(self) -> None:
        if self._ws is not None:
            try:
                await self._ws.close()
            finally:
                self._ws = None

    async def _send_request(self, payload: dict[str, Any]) -> dict[str, Any]:
        async with self._lock:
            if self._ws is None:
                await self.connect()

            self._req_id += 1
            request_id = self._req_id
            req = {**payload, "req_id": request_id}

            try:
                await self._ws.send(json.dumps(req))
                while True:
                    raw = await asyncio.wait_for(self._ws.recv(), timeout=self.timeout)
                    data = json.loads(raw)
                    if data.get("req_id") == request_id:
                        if "error" in data:
                            err = data["error"]
                            raise DerivAPIError(f"{err.get('code', 'ERROR')}: {err.get('message', 'Error desconocido')}")
                        return data
            except (websockets.ConnectionClosed, OSError):
                await self.close()
                raise

    async def get_candles(
        self,
        symbol: str,
        timeframe: str,
        count: int = 180,
        retries: int = 2,
    ) -> list[Candle]:
        """Obtiene las últimas `count` velas OHLC para un índice y temporalidad."""
        granularity = TIMEFRAME_SECONDS.get(timeframe.upper())
        if granularity is None:
            raise ValueError(f"Temporalidad no soportada: {timeframe}. Usa: {', '.join(TIMEFRAME_SECONDS)}")

        payload = {
            "ticks_history": symbol,
            "adjust_start_time": 1,
            "count": count,
            "end": "latest",
            "granularity": granularity,
            "style": "candles",
        }

        last_err: Exception | None = None
        for attempt in range(retries + 1):
            try:
                data = await self._send_request(payload)
                raw_candles = data.get("candles") or []
                candles = [
                    Candle(
                        epoch=int(c["epoch"]),
                        open=float(c["open"]),
                        high=float(c["high"]),
                        low=float(c["low"]),
                        close=float(c["close"]),
                    )
                    for c in raw_candles
                ]
                candles.sort(key=lambda c: c.epoch)
                return candles
            except DerivAPIError:
                raise
            except Exception as exc:  # noqa: BLE001
                last_err = exc
                logger.warning("Fallo obteniendo %s %s (intento %d/%d): %s", symbol, timeframe, attempt + 1, retries + 1, exc)
                await self.close()
                await asyncio.sleep(1.5 * (attempt + 1))

        raise RuntimeError(f"No se pudieron obtener velas para {symbol} {timeframe}: {last_err}")
