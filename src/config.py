"""Configuración centralizada del bot de alertas de Deriv (Volatility + Boom & Crash)."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from dotenv import load_dotenv

from src.models import SymbolProfile

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")

SYMBOL_LABELS: dict[str, str] = {
    "R_10": "Volatility 10",
    "R_25": "Volatility 25",
    "R_50": "Volatility 50",
    "R_75": "Volatility 75",
    "R_100": "Volatility 100",
    "1HZ10V": "Volatility 10 (1s)",
    "1HZ25V": "Volatility 25 (1s)",
    "1HZ50V": "Volatility 50 (1s)",
    "1HZ75V": "Volatility 75 (1s)",
    "1HZ100V": "Volatility 100 (1s)",
    "BOOM1000": "Boom 1000",
    "BOOM900": "Boom 900",
    "BOOM600": "Boom 600",
    "BOOM500": "Boom 500",
    "BOOM300N": "Boom 300",
    "CRASH1000": "Crash 1000",
    "CRASH900": "Crash 900",
    "CRASH600": "Crash 600",
    "CRASH500": "Crash 500",
    "CRASH300N": "Crash 300",
}

DEFAULT_SYMBOLS: list[str] = [
    "R_10",
    "R_25",
    "R_50",
    "R_75",
    "R_100",
    "BOOM1000",
    "BOOM500",
    "BOOM300N",
    "CRASH1000",
    "CRASH500",
    "CRASH300N",
]

TIMEFRAME_SECONDS: dict[str, int] = {
    "M15": 900,
    "M30": 1800,
    "H1": 3600,
    "H4": 14400,
    "D1": 86400,
}

HTF_MAP: dict[str, str] = {
    "M15": "H1",
    "M30": "H4",
    "H1": "H4",
    "H4": "D1",
    "D1": "D1",
}


def get_symbol_profile(symbol: str) -> SymbolProfile:
    """Clasifica un índice de Deriv según su mecánica de movimiento."""
    s = symbol.strip().upper()
    if s.startswith("BOOM"):
        return "BOOM"
    if s.startswith("CRASH"):
        return "CRASH"
    return "VOLATILITY"


def _parse_csv(value: str, default: list[str]) -> list[str]:
    items = [item.strip().upper() for item in value.split(",") if item.strip()]
    return items if items else default


def _parse_bool(value: str, default: bool) -> bool:
    if not value:
        return default
    return value.strip().lower() in ("1", "true", "yes", "si", "sí")


@dataclass
class AnalysisConfig:
    """Parámetros estrictos de alta probabilidad (todos relativos al ATR)."""

    atr_period: int = 14
    swing_left: int = 4
    swing_right: int = 4

    # Evaluar sobre la última vela cerrada para evitar repintado
    use_closed_candle: bool = True

    # Soportes y Resistencias
    sr_cluster_atr: float = 0.60
    sr_touch_atr: float = 0.40
    sr_min_touches: int = 2
    sr_max_zones: int = 5

    # Fibonacci (zona óptima de descuento/premium)
    fib_min_leg_atr: float = 2.8
    fib_touch_atr: float = 0.38
    fib_key_levels: tuple[float, ...] = (0.5, 0.618, 0.705, 0.786)

    # Order Blocks institucionales (frescos + desplazamiento fuerte + FVG preferido)
    ob_min_impulse_atr: float = 1.8
    ob_touch_atr: float = 0.28
    ob_lookahead_bars: int = 4
    ob_require_fresh: bool = True
    ob_prefer_fvg: bool = True

    # Fair Value Gaps (5.º pilar institucional)
    fvg_min_size_atr: float = 0.28
    fvg_min_body_atr: float = 0.75
    fvg_touch_atr: float = 0.22
    fvg_max_per_side: int = 2

    # Líneas de tendencia
    tl_touch_atr: float = 0.42
    tl_break_tolerance_atr: float = 0.30
    tl_min_bars_apart: int = 10

    # Boom & Crash: por seguridad, operar solo a favor del spike (BUY en Boom, SELL en Crash)
    boom_crash_with_spike_only: bool = True

    # Filtros de seguridad de entrada (Modelo v4 — alta selectividad)
    min_confluences: int = 2
    min_quality_score: int = 82  # Estrictamente Grado A+
    require_confirmation_candle: bool = True
    require_htf_alignment: bool = True
    require_directional_htf_intraday: bool = True
    block_ambiguous_ties: bool = True
    max_entry_candle_atr: float = 2.3
    max_entry_candle_atr_bc: float = 3.2  # Boom/Crash permite velas de reacción con spike
    rsi_period: int = 14
    rsi_buy_max: float = 64.0
    rsi_sell_min: float = 36.0
    min_rr_ratio: float = 1.6
    tp1_max_rr: float = 2.2
    sl_buffer_atr: float = 0.35
    min_sl_atr: float = 0.95
    max_sl_atr: float = 2.80

    candles_count: int = 220


@dataclass
class BotConfig:
    """Configuración global del bot."""

    deriv_ws_url: str = "wss://api.derivws.com/trading/v1/options/ws/public"
    telegram_bot_token: str = ""
    telegram_chat_id: str = ""
    symbols: list[str] = field(default_factory=lambda: list(DEFAULT_SYMBOLS))
    timeframes: list[str] = field(default_factory=lambda: ["M15", "M30", "H1"])
    scan_interval_seconds: int = 60
    cooldown_minutes: int = 60
    save_charts_locally: bool = True
    charts_output_dir: Path = field(default_factory=lambda: BASE_DIR / "alerts_output")
    analysis: AnalysisConfig = field(default_factory=AnalysisConfig)

    @property
    def telegram_enabled(self) -> bool:
        return bool(self.telegram_bot_token and self.telegram_chat_id)

    def display_name(self, symbol: str) -> str:
        return SYMBOL_LABELS.get(symbol, symbol)

    @classmethod
    def from_env(cls) -> "BotConfig":
        analysis = AnalysisConfig(
            min_confluences=int(os.getenv("MIN_CONFLUENCES", "2")),
            min_quality_score=int(os.getenv("MIN_QUALITY_SCORE", "82")),
            require_confirmation_candle=_parse_bool(os.getenv("REQUIRE_CONFIRMATION", ""), True),
            require_htf_alignment=_parse_bool(os.getenv("REQUIRE_HTF_ALIGNMENT", ""), True),
            boom_crash_with_spike_only=_parse_bool(os.getenv("BOOM_CRASH_WITH_SPIKE_ONLY", ""), True),
            min_rr_ratio=float(os.getenv("MIN_RR_RATIO", "1.6")),
        )
        raw_tfs = _parse_csv(os.getenv("TIMEFRAMES", ""), ["M15", "M30", "H1"])
        valid_tfs = [tf for tf in raw_tfs if tf in TIMEFRAME_SECONDS]
        if not valid_tfs:
            valid_tfs = ["M15", "M30", "H1"]

        ws_url = os.getenv(
            "DERIV_WS_URL",
            "wss://api.derivws.com/trading/v1/options/ws/public",
        ).strip() or "wss://api.derivws.com/trading/v1/options/ws/public"

        return cls(
            deriv_ws_url=ws_url,
            telegram_bot_token=os.getenv("TELEGRAM_BOT_TOKEN", "").strip(),
            telegram_chat_id=os.getenv("TELEGRAM_CHAT_ID", "").strip(),
            symbols=_parse_csv(os.getenv("SYMBOLS", ""), list(DEFAULT_SYMBOLS)),
            timeframes=valid_tfs,
            scan_interval_seconds=int(os.getenv("SCAN_INTERVAL_SECONDS", "60")),
            cooldown_minutes=int(os.getenv("COOLDOWN_MINUTES", "60")),
            save_charts_locally=_parse_bool(os.getenv("SAVE_CHARTS_LOCALLY", ""), True),
            analysis=analysis,
        )
