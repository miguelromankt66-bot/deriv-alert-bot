"""Confirmación estricta de acción del precio: Liquidity Sweep, Pin Bar limpio y Envolvente real."""

from __future__ import annotations

from src.models import Candle, CandleConfirmation, SymbolProfile


def detect_candle_confirmation(
    candles: list[Candle],
    atr: float,
    profile: SymbolProfile = "VOLATILITY",
) -> tuple[CandleConfirmation | None, CandleConfirmation | None]:
    """Exige señal institucional clara en la última vela cerrada (sin perseguir spikes)."""
    _ = profile
    if len(candles) < 5:
        return None, None

    curr = candles[-1]
    prev = candles[-2]
    prev_window = candles[-4:-1]
    rng = max(curr.range, 1e-6)
    body = curr.body

    prev_min_low = min(c.low for c in prev_window)
    prev_max_high = max(c.high for c in prev_window)

    buy_conf: CandleConfirmation | None = None
    sell_conf: CandleConfirmation | None = None

    # --- 1. Confirmaciones ALCISTAS (BUY) ---
    lower_ratio = curr.lower_wick / rng
    close_pos = (curr.close - curr.low) / rng

    swept_low = curr.low < prev_min_low and curr.close > prev.low
    if swept_low and close_pos >= 0.62 and (curr.is_bullish or lower_ratio >= 0.45):
        buy_conf = CandleConfirmation(
            direction="BUY",
            pattern="Barrido de liquidez (Sweep alcista)",
            detail="Barrió mínimos recientes y recuperó con cierre alcista firme",
            strength=0.95,
        )
    elif lower_ratio >= 0.50 and close_pos >= 0.62 and curr.lower_wick >= 0.40 * atr:
        buy_conf = CandleConfirmation(
            direction="BUY",
            pattern="Pin Bar de rechazo alcista",
            detail=f"Mecha inferior {lower_ratio * 100:.0f}% del rango, cierre firme arriba",
            strength=min(1.0, lower_ratio + 0.28),
        )
    elif (
        prev.is_bearish
        and curr.is_bullish
        and curr.close > prev.open
        and curr.open <= prev.close + 0.12 * atr
        and body >= 0.50 * atr
        and close_pos >= 0.68
    ):
        buy_conf = CandleConfirmation(
            direction="BUY",
            pattern="Envolvente alcista",
            detail="Absorbe completamente el cuerpo bajista previo con cierre fuerte",
            strength=0.88,
        )

    # --- 2. Confirmaciones BAJISTAS (SELL) ---
    upper_ratio = curr.upper_wick / rng
    close_pos_down = (curr.high - curr.close) / rng

    swept_high = curr.high > prev_max_high and curr.close < prev.high
    if swept_high and close_pos_down >= 0.62 and (curr.is_bearish or upper_ratio >= 0.45):
        sell_conf = CandleConfirmation(
            direction="SELL",
            pattern="Barrido de liquidez (Sweep bajista)",
            detail="Barrió máximos recientes y rechazó con cierre bajista firme",
            strength=0.95,
        )
    elif upper_ratio >= 0.50 and close_pos_down >= 0.62 and curr.upper_wick >= 0.40 * atr:
        sell_conf = CandleConfirmation(
            direction="SELL",
            pattern="Pin Bar de rechazo bajista",
            detail=f"Mecha superior {upper_ratio * 100:.0f}% del rango, cierre firme abajo",
            strength=min(1.0, upper_ratio + 0.28),
        )
    elif (
        prev.is_bullish
        and curr.is_bearish
        and curr.close < prev.open
        and curr.open >= prev.close - 0.12 * atr
        and body >= 0.50 * atr
        and close_pos_down >= 0.68
    ):
        sell_conf = CandleConfirmation(
            direction="SELL",
            pattern="Envolvente bajista",
            detail="Absorbe completamente el cuerpo alcista previo con cierre fuerte",
            strength=0.88,
        )

    return buy_conf, sell_conf
