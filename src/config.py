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
    "1HZ15V": "Volatility 15 (1s)",
    "1HZ25V": "Volatility 25 (1s)",
    "1HZ30V": "Volatility 30 (1s)",
    "1HZ50V": "Volatility 50 (1s)",
    "1HZ75V": "Volatility 75 (1s)",
    "1HZ90V": "Volatility 90 (1s)",
    "1HZ100V": "Volatility 100 (1s)",
    "JD10": "Jump 10",
    "JD25": "Jump 25",
    "JD50": "Jump 50",
    "JD75": "Jump 75",
    "JD100": "Jump 100",
    "stpRNG": "Step Index 100",
    "stpRNG2": "Step Index 200",
    "stpRNG3": "Step Index 300",
    "stpRNG4": "Step Index 400",
    "stpRNG5": "Step Index 500",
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

_CANONICAL_SYMBOLS: dict[str, str] = {k.upper(): k for k in SYMBOL_LABELS}

DEFAULT_SYMBOLS: list[str] = [
    "R_10",
    "R_25",
    "R_50",
    "R_75",
    "R_100",
    "1HZ10V",
    "1HZ25V",
    "1HZ50V",
    "1HZ75V",
    "1HZ100V",
    "JD25",
    "JD75",
    "stpRNG2",
    "stpRNG5",
    "BOOM1000",
    "BOOM900",
    "BOOM500",
    "BOOM300N",
    "CRASH1000",
    "CRASH900",
    "CRASH600",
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
    if s.startswith("JD"):
        return "JUMP"
    if s.startswith("STPRNG"):
        return "STEP"
    return "VOLATILITY"


def _parse_csv(value: str, default: list[str]) -> list[str]:
    items = [item.strip().upper() for item in value.split(",") if item.strip()]
    return items if items else default


def _parse_symbols_csv(value: str, default: list[str]) -> list[str]:
    """Respeta la capitalización exacta de Deriv (ej. stpRNG2, stpRNG5) incluso si se escribe en mayúsculas."""
    items: list[str] = []
    for raw in value.split(","):
        cleaned = raw.strip()
        if not cleaned:
            continue
        items.append(_CANONICAL_SYMBOLS.get(cleaned.upper(), cleaned))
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

    # Filtros de seguridad de entrada (Grados A+, A, B, C)
    min_confluences: int = 2
    min_grade: str = "A+"  # Grado mínimo para emitir señal directa ("A+", "A", "B", "C")
    min_quality_score: int = 82  # Estrictamente Grado A+ cuando min_grade == "A+"
    require_confirmation_candle: bool = True
    require_htf_alignment: bool = True
    require_directional_htf_intraday: bool = True
    block_ambiguous_ties: bool = True
    max_entry_candle_atr: float = 2.3
    max_entry_candle_atr_bc: float = 3.2
    rsi_period: int = 14
    rsi_buy_max: float = 64.0
    rsi_sell_min: float = 36.0
    min_rr_ratio: float = 1.6  # Espacio estructural libre mínimo antes de obstáculo S/R u OB
    tp1_max_rr: float = 1.4  # TP1 calibrado v6 (óptimo para 1 sola posición y cuenta pequeña)
    tp2_target_rr: float = 2.2  # TP2 extendido de referencia
    min_atr_ratio: float = 0.85  # Bloquea entradas en mercados dormidos/comprimidos
    require_ema200_alignment: bool = True  # Alineación macro con EMA 200
    block_ob_trendline_only: bool = True  # Bloquea pareja OB + Trendline sola en A+
    allow_m15_local_ema200_impulse: bool = True  # Habilita M15 A+ si M15 local + EMA 200 alinean
    sl_buffer_atr: float = 0.35
    min_sl_atr: float = 0.95
    max_sl_atr: float = 2.80

    candles_count: int = 260


@dataclass
class BotConfig:
    """Configuración global del bot."""

    deriv_ws_url: str = "wss://api.derivws.com/trading/v1/options/ws/public"
    telegram_bot_token: str = ""
    telegram_chat_id: str = ""
    ntfy_topic: str = ""
    ntfy_server_url: str = "https://ntfy.sh"
    ntfy_min_grade: str = "A+"
    pwa_url: str = ""
    symbols: list[str] = field(default_factory=lambda: list(DEFAULT_SYMBOLS))
    timeframes: list[str] = field(default_factory=lambda: ["M15", "M30", "H1"])
    scan_interval_seconds: int = 60
    cooldown_minutes: int = 60
    save_charts_locally: bool = True
    charts_output_dir: Path = field(default_factory=lambda: BASE_DIR / "alerts_output")
    export_dashboard: bool = True
    dashboard_min_grade: str = "C"  # La PWA recibe A+, A, B y C para filtrar en el celular
    telegram_min_grade: str = "A+"  # Telegram recibe por defecto solo A+ (configurable en .env/Actions)
    docs_dir: Path = field(default_factory=lambda: BASE_DIR / "docs")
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

        raw_tg_grade = os.getenv("TELEGRAM_MIN_GRADE", "A+").strip().upper()
        tg_grade = raw_tg_grade if raw_tg_grade in ("A+", "A", "B", "C") else "A+"
        raw_ntfy_grade = os.getenv("NTFY_MIN_GRADE", tg_grade).strip().upper()
        ntfy_grade = raw_ntfy_grade if raw_ntfy_grade in ("A+", "A", "B", "C") else tg_grade
        raw_dash_grade = os.getenv("DASHBOARD_MIN_GRADE", "C").strip().upper()
        dash_grade = raw_dash_grade if raw_dash_grade in ("A+", "A", "B", "C") else "C"

        return cls(
            deriv_ws_url=ws_url,
            telegram_bot_token=os.getenv("TELEGRAM_BOT_TOKEN", "").strip(),
            telegram_chat_id=os.getenv("TELEGRAM_CHAT_ID", "").strip(),
            ntfy_topic=os.getenv("NTFY_TOPIC", "").strip(),
            ntfy_server_url=os.getenv("NTFY_SERVER_URL", "https://ntfy.sh").strip() or "https://ntfy.sh",
            ntfy_min_grade=ntfy_grade,
            pwa_url=os.getenv("PWA_URL", "").strip(),
            symbols=_parse_symbols_csv(os.getenv("SYMBOLS", ""), list(DEFAULT_SYMBOLS)),
            timeframes=valid_tfs,
            scan_interval_seconds=int(os.getenv("SCAN_INTERVAL_SECONDS", "60")),
            cooldown_minutes=int(os.getenv("COOLDOWN_MINUTES", "60")),
            save_charts_locally=_parse_bool(os.getenv("SAVE_CHARTS_LOCALLY", ""), True),
            export_dashboard=_parse_bool(os.getenv("EXPORT_DASHBOARD", ""), True),
            dashboard_min_grade=dash_grade,
            telegram_min_grade=tg_grade,
            analysis=analysis,
        )
