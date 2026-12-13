"""Notificaciones push nativas para Android vía ntfy.sh (100% independiente de Telegram)."""

from __future__ import annotations

import logging

import httpx

from src.models import ConfluenceSignal

logger = logging.getLogger(__name__)


def format_ntfy_payload(signal: ConfluenceSignal, pwa_url: str = "") -> tuple[dict[str, str], str]:
    """Genera headers ASCII seguros y cuerpo UTF-8 para ntfy.sh."""
    is_buy = signal.direction == "BUY"
    dir_txt = "COMPRA" if is_buy else "VENTA"
    plan = signal.trade_plan
    confs = " + ".join(h.label for h in signal.hits)

    # Headers HTTP en ASCII puro (ntfy convierte `Tags` en emojis nativos en Android)
    title = f"{dir_txt} {signal.symbol_name} ({signal.timeframe}) - Grado {signal.grade} ({signal.quality_score}/100)"
    headers = {
        "Title": title.encode("ascii", "ignore").decode("ascii"),
        "Priority": "high" if signal.grade in ("A+", "A") else "default",
        "Tags": "green_circle,chart_with_upwards_trend" if is_buy else "red_circle,chart_with_downwards_trend",
    }
    if pwa_url:
        headers["Click"] = pwa_url

    lines = [
        f"Calidad: Grado {signal.grade} ({signal.quality_score}/100) | R:R 1:{plan.risk_reward:.1f}",
        f"Entrada: {plan.entry:.2f} | SL: {plan.stop_loss:.2f} | TP1: {plan.take_profit_1:.2f}",
        f"Confluencias: {confs}",
    ]
    if signal.confirmation is not None:
        lines.append(f"Confirmación: {signal.confirmation.pattern}")
    if signal.risk_notes:
        lines.append(f"Nota riesgo: {' · '.join(signal.risk_notes)}")
    if pwa_url:
        lines.append("Toca para abrir gráfico y calculadora en Astrotrading.")

    return headers, "\n".join(lines)


class NtfyNotifier:
    """Cliente asíncrono ligero para enviar alertas push a ntfy.sh en Android."""

    def __init__(
        self,
        topic: str,
        server_url: str = "https://ntfy.sh",
        pwa_url: str = "",
        timeout: float = 15.0,
    ) -> None:
        self.topic = topic.strip().strip("/")
        self.server_url = server_url.rstrip("/")
        self.pwa_url = pwa_url.strip()
        self.timeout = timeout

    @property
    def is_configured(self) -> bool:
        return bool(self.topic)

    @property
    def endpoint(self) -> str:
        return f"{self.server_url}/{self.topic}"

    async def send_signal(self, signal: ConfluenceSignal) -> bool:
        if not self.is_configured:
            return False

        headers, body = format_ntfy_payload(signal, pwa_url=self.pwa_url)
        async with httpx.AsyncClient(timeout=self.timeout) as client:
            resp = await client.post(self.endpoint, content=body.encode("utf-8"), headers=headers)
            if resp.status_code not in (200, 201, 204):
                logger.error("Error enviando push ntfy (%d): %s", resp.status_code, resp.text)
                return False

        logger.info("Push ntfy enviado: %s %s (%s, Grado %s)", signal.symbol, signal.timeframe, signal.direction, signal.grade)
        return True

    async def send_test_message(self) -> bool:
        if not self.is_configured:
            raise ValueError("Configura NTFY_TOPIC en .env o GitHub Secrets primero.")

        headers = {
            "Title": "Astrotrading - Conexion Push Exitosa",
            "Priority": "high",
            "Tags": "white_check_mark,bell",
        }
        if self.pwa_url:
            headers["Click"] = self.pwa_url

        body = (
            "Tus alertas push 24/7 con sonido y vibración están listas en Android.\n"
            "Toca esta notificación para abrir tu Web App Astrotrading."
        )
        async with httpx.AsyncClient(timeout=self.timeout) as client:
            resp = await client.post(self.endpoint, content=body.encode("utf-8"), headers=headers)
            if resp.status_code not in (200, 201, 204):
                raise RuntimeError(f"ntfy respondió {resp.status_code}: {resp.text}")
        return True
