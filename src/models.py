"""Modelos de datos para velas, estructuras técnicas, FVG, filtros y señales de alta calidad."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Literal

Direction = Literal["BUY", "SELL"]
TrendBias = Literal["BULLISH", "BEARISH", "NEUTRAL"]
Grade = Literal["A+", "A", "B", "C"]
SymbolProfile = Literal["VOLATILITY", "BOOM", "CRASH", "JUMP", "STEP"]

GRADE_RANK: dict[str, int] = {"C": 0, "B": 1, "A": 2, "A+": 3}


@dataclass(frozen=True)
class Candle:
    epoch: int
    open: float
    high: float
    low: float
    close: float

    @property
    def timestamp(self) -> datetime:
        return datetime.fromtimestamp(self.epoch, tz=timezone.utc)

    @property
    def is_bullish(self) -> bool:
        return self.close >= self.open

    @property
    def is_bearish(self) -> bool:
        return self.close < self.open

    @property
    def body(self) -> float:
        return abs(self.close - self.open)

    @property
    def range(self) -> float:
        return self.high - self.low

    @property
    def upper_wick(self) -> float:
        return self.high - max(self.open, self.close)

    @property
    def lower_wick(self) -> float:
        return min(self.open, self.close) - self.low


@dataclass(frozen=True)
class SwingPoint:
    index: int
    epoch: int
    price: float
    kind: Literal["HIGH", "LOW"]


@dataclass(frozen=True)
class SRZone:
    low: float
    high: float
    mid: float
    touches: int
    role: Literal["SUPPORT", "RESISTANCE"]
    last_touch_index: int
    is_role_reversal: bool = False


@dataclass(frozen=True)
class FibSetup:
    direction: Direction
    start_index: int
    end_index: int
    start_price: float
    end_price: float
    levels: dict[float, float]
    active_ratio: float | None = None
    active_price: float | None = None


@dataclass(frozen=True)
class OrderBlock:
    direction: Direction
    index: int
    epoch: int
    low: float
    high: float
    bos_index: int
    impulse_atr: float
    has_fvg: bool = False
    touch_count: int = 0
    mitigated: bool = False


@dataclass(frozen=True)
class FairValueGap:
    direction: Direction  # BUY = FVG alcista (demanda); SELL = FVG bajista (oferta)
    index: int  # índice de la vela de desplazamiento central
    epoch: int
    low: float
    high: float
    size_atr: float


@dataclass(frozen=True)
class Trendline:
    direction: Direction
    start_index: int
    end_index: int
    start_price: float
    end_price: float
    slope: float
    projected_price: float
    touches: int


@dataclass(frozen=True)
class CandleConfirmation:
    direction: Direction
    pattern: str
    detail: str
    strength: float


@dataclass(frozen=True)
class TradePlan:
    """Niveles orientativos para evaluar espacio libre y relación Riesgo:Beneficio."""

    entry: float
    stop_loss: float
    take_profit_1: float
    take_profit_2: float
    risk_reward: float


@dataclass(frozen=True)
class ConfluenceHit:
    category: Literal["SR_ZONE", "FIBONACCI", "ORDER_BLOCK", "FVG", "TRENDLINE"]
    label: str
    detail: str
    weight: int = 20


@dataclass
class AnalysisSnapshot:
    symbol: str
    symbol_name: str
    timeframe: str
    candles: list[Candle]
    atr: float
    trend_bias: TrendBias
    profile: SymbolProfile = "VOLATILITY"
    htf_timeframe: str | None = None
    htf_bias: TrendBias = "NEUTRAL"
    swings: list[SwingPoint] = field(default_factory=list)
    sr_zones: list[SRZone] = field(default_factory=list)
    fib_setup: FibSetup | None = None
    order_blocks: list[OrderBlock] = field(default_factory=list)
    fvgs: list[FairValueGap] = field(default_factory=list)
    trendlines: list[Trendline] = field(default_factory=list)
    buy_hits: list[ConfluenceHit] = field(default_factory=list)
    sell_hits: list[ConfluenceHit] = field(default_factory=list)
    buy_confirmation: CandleConfirmation | None = None
    sell_confirmation: CandleConfirmation | None = None
    ema200_values: list[float] = field(default_factory=list)
    rejection_reason: str | None = None


@dataclass
class ConfluenceSignal:
    symbol: str
    symbol_name: str
    timeframe: str
    direction: Direction
    current_price: float
    candle_epoch: int
    trend_bias: TrendBias
    htf_timeframe: str | None
    htf_bias: TrendBias
    hits: list[ConfluenceHit]
    confirmation: CandleConfirmation | None
    trade_plan: TradePlan
    quality_score: int
    grade: Grade
    atr: float
    snapshot: AnalysisSnapshot
    profile: SymbolProfile = "VOLATILITY"
    risk_notes: list[str] = field(default_factory=list)

    @property
    def score(self) -> int:
        return len(self.hits)

    @property
    def timestamp(self) -> datetime:
        return datetime.fromtimestamp(self.candle_epoch, tz=timezone.utc)
