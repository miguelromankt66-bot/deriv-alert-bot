"""Auditoría histórica (backtest rápido) para medir la precisión real del motor sobre Deriv."""

from __future__ import annotations

from dataclasses import dataclass

from src.analysis.confluence import analyze_market, compute_htf_bias
from src.config import AnalysisConfig
from src.models import Candle, TrendBias


@dataclass
class AuditTrade:
    symbol: str
    timeframe: str
    direction: str
    grade: str
    entry: float
    sl: float
    tp1: float
    rr: float
    outcome: str  # "WIN" | "LOSS" | "OPEN"
    bars_held: int


@dataclass
class AuditSummary:
    total_signals: int
    wins: int
    losses: int
    open_trades: int
    win_rate: float
    expectancy_r: float
    trades: list[AuditTrade]


def _htf_bias_at_epoch(
    htf_candles: list[Candle],
    epoch: int,
    cfg: AnalysisConfig,
) -> TrendBias:
    """Obtiene el sesgo HTF usando solo velas cerradas hasta `epoch` (cero fuga al futuro)."""
    past = [c for c in htf_candles if c.epoch <= epoch]
    if len(past) < 35:
        return "NEUTRAL"
    return compute_htf_bias(past[-180:], cfg)


def audit_candles(
    symbol: str,
    symbol_name: str,
    timeframe: str,
    candles: list[Candle],
    htf_timeframe: str | None = None,
    htf_candles: list[Candle] | None = None,
    cfg: AnalysisConfig | None = None,
    window_size: int = 210,
    max_hold_bars: int = 36,
    cooldown_bars: int = 6,
) -> AuditSummary:
    """Recorre velas históricas barra a barra sin mirar al futuro y mide TP1 vs SL."""
    base_cfg = cfg or AnalysisConfig()
    # En la auditoría cada slice ya representa la última vela cerrada
    eval_cfg = AnalysisConfig(**{**base_cfg.__dict__, "use_closed_candle": False})

    trades: list[AuditTrade] = []
    last_signal_bar = -999
    n = len(candles)
    eff_window = min(window_size, max(35, n - 10))

    for idx in range(eff_window, n - 3):
        if idx - last_signal_bar < cooldown_bars:
            continue

        window = candles[idx - eff_window : idx + 1]
        htf_bias: TrendBias = "NEUTRAL"
        if htf_candles and htf_timeframe:
            htf_bias = _htf_bias_at_epoch(htf_candles, window[-1].epoch, eval_cfg)

        _, signal = analyze_market(
            symbol=symbol,
            symbol_name=symbol_name,
            timeframe=timeframe,
            candles=window,
            config=eval_cfg,
            htf_timeframe=htf_timeframe,
            htf_bias=htf_bias,
        )
        if signal is None:
            continue

        plan = signal.trade_plan
        outcome = "OPEN"
        bars_held = 0
        future = candles[idx + 1 : min(n, idx + 1 + max_hold_bars)]

        for step, bar in enumerate(future, start=1):
            bars_held = step
            if signal.direction == "BUY":
                hit_sl = bar.low <= plan.stop_loss
                hit_tp = bar.high >= plan.take_profit_1
            else:
                hit_sl = bar.high >= plan.stop_loss
                hit_tp = bar.low <= plan.take_profit_1

            # Conservador: si toca ambos en la misma vela, cuenta como LOSS
            if hit_sl:
                outcome = "LOSS"
                break
            if hit_tp:
                outcome = "WIN"
                break

        trades.append(
            AuditTrade(
                symbol=symbol,
                timeframe=timeframe,
                direction=signal.direction,
                grade=signal.grade,
                entry=plan.entry,
                sl=plan.stop_loss,
                tp1=plan.take_profit_1,
                rr=plan.risk_reward,
                outcome=outcome,
                bars_held=bars_held,
            )
        )
        last_signal_bar = idx

    wins = sum(1 for t in trades if t.outcome == "WIN")
    losses = sum(1 for t in trades if t.outcome == "LOSS")
    open_trades = sum(1 for t in trades if t.outcome == "OPEN")
    closed = wins + losses
    win_rate = (wins / closed * 100.0) if closed > 0 else 0.0
    total_r = sum(t.rr for t in trades if t.outcome == "WIN") - losses
    expectancy_r = (total_r / closed) if closed > 0 else 0.0

    return AuditSummary(
        total_signals=len(trades),
        wins=wins,
        losses=losses,
        open_trades=open_trades,
        win_rate=round(win_rate, 1),
        expectancy_r=round(expectancy_r, 2),
        trades=trades,
    )
