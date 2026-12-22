"""Envío de alertas formateadas con gráfico adjunto vía Telegram Bot API."""

from __future__ import annotations

import html
import logging

import httpx

from src.models import ConfluenceSignal

logger = logging.getLogger(__name__)

BIAS_LABELS = {
    "BULLISH": "Alcista",
    "BEARISH": "Bajista",
    "NEUTRAL": "Lateral",
}

GRADE_EMOJI = {
    "A+": "🏆",
    "A": "⭐",
    "B": "🟡",
    "C": "🟠",
}

PROFILE_LABELS = {
    "VOLATILITY": "📈 Volatility",
    "BOOM": "⚡ Boom (a favor del spike)",
    "CRASH": "⚡ Crash (a favor del spike)",
    "JUMP": "🦘 Jump (saltos simétricos)",
    "STEP": "🪜 Step Index",
}


def format_signal_caption(signal: ConfluenceSignal) -> str:
    """Construye el mensaje HTML claro y accionable para leer rápido en el celular."""
    is_buy = signal.direction == "BUY"
    header_emoji = "🟢" if is_buy else "🔴"
    dir_text = "POSIBLE COMPRA" if is_buy else "POSIBLE VENTA"
    grade_icon = GRADE_EMOJI.get(signal.grade, "✅")
    profile_text = PROFILE_LABELS.get(signal.profile, signal.profile)
    local_bias = BIAS_LABELS.get(signal.trend_bias, signal.trend_bias)
    htf_bias = BIAS_LABELS.get(signal.htf_bias, signal.htf_bias)
    htf_str = f"{signal.htf_timeframe}: {htf_bias}" if signal.htf_timeframe else htf_bias
    plan = signal.trade_plan
    ts = signal.timestamp.strftime("%Y-%m-%d %H:%M UTC")

    lines = [
        f"{header_emoji} <b>{dir_text} — {html.escape(signal.symbol_name)} ({signal.timeframe})</b>",
        f"{grade_icon} <b>Calidad:</b> Grado <b>{signal.grade}</b> ({signal.quality_score}/100) | <b>R:R 1:{plan.risk_reward:.1f}</b>",
        f"{profile_text} | <b>Tendencia:</b> {local_bias} | <b>Mayor ({htf_str})</b>",
        "",
        f"🎯 <b>Confluencias ({signal.score}):</b>",
    ]
    for hit in signal.hits:
        lines.append(f"  • <b>{html.escape(hit.label)}:</b> {html.escape(hit.detail)}")

    if signal.confirmation is not None:
        lines.append(
            f"🕯️ <b>Confirmación:</b> {html.escape(signal.confirmation.pattern)}"
        )

    lines.extend(
        [
            "",
            "📐 <b>Referencias orientativas:</b>",
            f"  • Zona entrada: <code>{plan.entry:.2f}</code>",
            f"  • Invalidación (SL): <code>{plan.stop_loss:.2f}</code>",
            f"  • Objetivo TP1: <code>{plan.take_profit_1:.2f}</code> | TP2: <code>{plan.take_profit_2:.2f}</code>",
            "🎯 <i>Plan v6: TP1 calibrado en 1:1.4 para 1 sola posición; evita mover SL a breakeven demasiado pronto (riesgo máx. 1%).</i>",
            "",
            f"🕒 <i>Vela cerrada: {ts}</i>",
            "⚠️ <i>Solo alerta informativa. Valida siempre en MT5.</i>",
        ]
    )
    return "\n".join(lines)


class TelegramNotifier:
    """Cliente asíncrono para enviar alertas y gráficos a Telegram."""

    def __init__(self, bot_token: str, chat_id: str, timeout: float = 20.0) -> None:
        self.bot_token = bot_token
        self.chat_id = chat_id
        self.timeout = timeout
        self._base_url = f"https://api.telegram.org/bot{bot_token}"

    @property
    def is_configured(self) -> bool:
        return bool(self.bot_token and self.chat_id)

    async def send_signal(self, signal: ConfluenceSignal, chart_png: bytes) -> bool:
        """Envía el gráfico con la descripción de la confluencia a Telegram."""
        caption = format_signal_caption(signal)
        if not self.is_configured:
            logger.info("Telegram no configurado aún. Mensaje generado:\n%s", caption)
            return False

        url = f"{self._base_url}/sendPhoto"
        files = {
            "photo": (f"{signal.symbol}_{signal.timeframe}.png", chart_png, "image/png"),
        }
        data = {
            "chat_id": self.chat_id,
            "caption": caption[:1024],
            "parse_mode": "HTML",
        }

        async with httpx.AsyncClient(timeout=self.timeout) as client:
            resp = await client.post(url, data=data, files=files)
            if resp.status_code != 200:
                logger.error("Error enviando foto a Telegram (%d): %s", resp.status_code, resp.text)
                return False

        logger.info("Alerta enviada a Telegram: %s %s (%s, Grado %s)", signal.symbol, signal.timeframe, signal.direction, signal.grade)
        return True

    async def send_test_message(self) -> bool:
        """Envía un mensaje de prueba para validar token y chat_id."""
        if not self.is_configured:
            raise ValueError("Configura TELEGRAM_BOT_TOKEN y TELEGRAM_CHAT_ID en el archivo .env primero.")

        url = f"{self._base_url}/sendMessage"
        payload = {
            "chat_id": self.chat_id,
            "text": "✅ <b>Conexión exitosa</b>\nTu bot de alertas para índices sintéticos de Deriv está listo.",
            "parse_mode": "HTML",
        }
        async with httpx.AsyncClient(timeout=self.timeout) as client:
            resp = await client.post(url, json=payload)
            if resp.status_code != 200:
                raise RuntimeError(f"Telegram respondió {resp.status_code}: {resp.text}")
        return True
