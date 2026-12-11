"""Detección de Order Blocks institucionales (frescos, con BOS, FVG y sin duplicados)."""

from __future__ import annotations

from src.models import Candle, ConfluenceHit, OrderBlock


def _has_bullish_fvg(candles: list[Candle], ob_idx: int) -> bool:
    """Detecta ineficiencia (Fair Value Gap) alcista en las 3 velas posteriores al OB."""
    n = len(candles)
    for k in (ob_idx, ob_idx + 1):
        if k + 2 < n and candles[k + 2].low > candles[k].high:
            return True
    return False


def _has_bearish_fvg(candles: list[Candle], ob_idx: int) -> bool:
    """Detecta ineficiencia (Fair Value Gap) bajista en las 3 velas posteriores al OB."""
    n = len(candles)
    for k in (ob_idx, ob_idx + 1):
        if k + 2 < n and candles[k + 2].high < candles[k].low:
            return True
    return False


def detect_order_blocks(
    candles: list[Candle],
    atr: float,
    min_impulse_atr: float = 1.8,
    lookahead_bars: int = 4,
    require_fresh: bool = True,
    max_per_side: int = 2,
) -> list[OrderBlock]:
    """Identifica Order Blocks limpios (última vela contraria antes de desplazamiento + BOS)."""
    n = len(candles)
    if n < 20:
        return []

    bullish_obs: list[OrderBlock] = []
    bearish_obs: list[OrderBlock] = []
    bos_lookback = 10

    for i in range(bos_lookback, n - lookahead_bars - 1):
        c = candles[i]
        future = candles[i + 1 : min(n - 1, i + 1 + lookahead_bars)]
        if not future:
            continue

        prev_high = max(x.high for x in candles[i - bos_lookback : i])
        prev_low = min(x.low for x in candles[i - bos_lookback : i])

        # --- Order Block Alcista ---
        if c.is_bearish and candles[i + 1].is_bullish:
            max_future_high = max(x.high for x in future)
            impulse = (max_future_high - c.low) / max(atr, 1e-6)
            bos_idx = next(
                (i + 1 + offset for offset, x in enumerate(future) if x.close > prev_high),
                None,
            )
            if impulse >= min_impulse_atr and bos_idx is not None:
                ob_low = c.low
                ob_high = max(c.open, c.high)
                after = candles[bos_idx + 1 : max(bos_idx + 1, n - 2)]
                invalidated = any(x.close < ob_low - 0.15 * atr for x in after)
                if not invalidated:
                    # Contar toques previos (mitigaciones) antes de la reacción actual
                    touches = sum(1 for x in after if x.low <= ob_high and x.high >= ob_low)
                    if require_fresh and touches >= 2:
                        continue
                    ob = OrderBlock(
                        direction="BUY",
                        index=i,
                        epoch=c.epoch,
                        low=ob_low,
                        high=ob_high,
                        bos_index=bos_idx,
                        impulse_atr=round(impulse, 2),
                        has_fvg=_has_bullish_fvg(candles, i),
                        touch_count=touches,
                        mitigated=touches > 0,
                    )
                    # Deduplicar si pertenece al mismo impulso que el OB anterior
                    if bullish_obs and abs(ob.index - bullish_obs[-1].index) <= 4:
                        bullish_obs[-1] = ob
                    else:
                        bullish_obs.append(ob)

        # --- Order Block Bajista ---
        if c.is_bullish and candles[i + 1].is_bearish:
            min_future_low = min(x.low for x in future)
            impulse = (c.high - min_future_low) / max(atr, 1e-6)
            bos_idx = next(
                (i + 1 + offset for offset, x in enumerate(future) if x.close < prev_low),
                None,
            )
            if impulse >= min_impulse_atr and bos_idx is not None:
                ob_low = min(c.open, c.low)
                ob_high = c.high
                after = candles[bos_idx + 1 : max(bos_idx + 1, n - 2)]
                invalidated = any(x.close > ob_high + 0.15 * atr for x in after)
                if not invalidated:
                    touches = sum(1 for x in after if x.high >= ob_low and x.low <= ob_high)
                    if require_fresh and touches >= 2:
                        continue
                    ob = OrderBlock(
                        direction="SELL",
                        index=i,
                        epoch=c.epoch,
                        low=ob_low,
                        high=ob_high,
                        bos_index=bos_idx,
                        impulse_atr=round(impulse, 2),
                        has_fvg=_has_bearish_fvg(candles, i),
                        touch_count=touches,
                        mitigated=touches > 0,
                    )
                    if bearish_obs and abs(ob.index - bearish_obs[-1].index) <= 4:
                        bearish_obs[-1] = ob
                    else:
                        bearish_obs.append(ob)

    return bullish_obs[-max_per_side:] + bearish_obs[-max_per_side:]


def check_ob_confluence(
    candles: list[Candle],
    order_blocks: list[OrderBlock],
    atr: float,
    touch_atr: float = 0.28,
) -> tuple[ConfluenceHit | None, ConfluenceHit | None]:
    """Verifica mitigación de un Order Block activo en las últimas 2 velas."""
    if len(candles) < 2 or not order_blocks:
        return None, None

    last = candles[-1]
    recent = candles[-2:]
    tol = touch_atr * atr
    max_away = 1.25 * atr

    buy_hit: ConfluenceHit | None = None
    sell_hit: ConfluenceHit | None = None

    for ob in reversed(order_blocks):
        fvg_tag = " + FVG" if ob.has_fvg else ""
        fresh_tag = "fresco" if ob.touch_count == 0 else "1er retesteo"
        weight = 30 if (ob.has_fvg and ob.touch_count == 0) else (26 if ob.has_fvg else 22)

        if ob.direction == "BUY" and buy_hit is None:
            in_zone = any(c.low <= ob.high + tol and c.high >= ob.low - tol for c in recent)
            held = last.close >= ob.low - 0.25 * atr and (last.close - ob.high) <= max_away
            if in_zone and held:
                buy_hit = ConfluenceHit(
                    category="ORDER_BLOCK",
                    label=f"Order Block alcista{fvg_tag}",
                    detail=f"Zona {ob.low:.2f}–{ob.high:.2f} ({fresh_tag}, {ob.impulse_atr:.1f}x ATR)",
                    weight=weight,
                )
        elif ob.direction == "SELL" and sell_hit is None:
            in_zone = any(c.high >= ob.low - tol and c.low <= ob.high + tol for c in recent)
            held = last.close <= ob.high + 0.25 * atr and (ob.low - last.close) <= max_away
            if in_zone and held:
                sell_hit = ConfluenceHit(
                    category="ORDER_BLOCK",
                    label=f"Order Block bajista{fvg_tag}",
                    detail=f"Zona {ob.low:.2f}–{ob.high:.2f} ({fresh_tag}, {ob.impulse_atr:.1f}x ATR)",
                    weight=weight,
                )

    return buy_hit, sell_hit
