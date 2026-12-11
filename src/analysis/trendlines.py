"""Detección de líneas de tendencia dinámicas proyectadas al precio actual."""

from __future__ import annotations

from src.models import Candle, ConfluenceHit, SwingPoint, Trendline


def _evaluate_trendlines_for_side(
    candles: list[Candle],
    points: list[SwingPoint],
    direction: str,
    atr: float,
    touch_atr: float,
    break_tol_atr: float,
    min_bars_apart: int,
) -> Trendline | None:
    n = len(candles)
    if len(points) < 2:
        return None

    recent = points[-8:]
    touch_tol = touch_atr * atr
    break_tol = break_tol_atr * atr
    current_idx = n - 1
    current_price = candles[-1].close

    best: Trendline | None = None
    best_rank = (-1, float("-inf"))

    for a in range(len(recent) - 1):
        p1 = recent[a]
        for b in range(a + 1, len(recent)):
            p2 = recent[b]
            dx = p2.index - p1.index
            if dx < min_bars_apart:
                continue

            slope = (p2.price - p1.price) / dx
            if direction == "BUY" and slope <= 0:
                continue
            if direction == "SELL" and slope >= 0:
                continue

            broken = False
            for j in range(p1.index + 1, current_idx):
                line_val = p1.price + slope * (j - p1.index)
                if direction == "BUY" and candles[j].close < line_val - break_tol:
                    broken = True
                    break
                if direction == "SELL" and candles[j].close > line_val + break_tol:
                    broken = True
                    break
            if broken:
                continue

            touches = 0
            for sp in recent:
                if sp.index < p1.index:
                    continue
                line_val = p1.price + slope * (sp.index - p1.index)
                if abs(sp.price - line_val) <= touch_tol:
                    touches += 1

            projected = p1.price + slope * (current_idx - p1.index)
            dist = abs(current_price - projected) / max(atr, 1e-6)
            if dist > 6.0:
                continue

            candidate = Trendline(
                direction="BUY" if direction == "BUY" else "SELL",
                start_index=p1.index,
                end_index=current_idx,
                start_price=p1.price,
                end_price=projected,
                slope=slope,
                projected_price=projected,
                touches=max(touches, 2),
            )
            rank = (candidate.touches, -dist)
            if best is None or rank > best_rank:
                best = candidate
                best_rank = rank

    return best


def detect_trendlines(
    candles: list[Candle],
    swings: list[SwingPoint],
    atr: float,
    touch_atr: float = 0.42,
    break_tol_atr: float = 0.30,
    min_bars_apart: int = 10,
) -> list[Trendline]:
    """Detecta la mejor línea de tendencia alcista y la mejor bajista vigentes."""
    lows = [s for s in swings if s.kind == "LOW"]
    highs = [s for s in swings if s.kind == "HIGH"]

    lines: list[Trendline] = []
    bull_tl = _evaluate_trendlines_for_side(
        candles, lows, "BUY", atr, touch_atr, break_tol_atr, min_bars_apart
    )
    if bull_tl is not None:
        lines.append(bull_tl)

    bear_tl = _evaluate_trendlines_for_side(
        candles, highs, "SELL", atr, touch_atr, break_tol_atr, min_bars_apart
    )
    if bear_tl is not None:
        lines.append(bear_tl)

    return lines


def check_trendline_confluence(
    candles: list[Candle],
    trendlines: list[Trendline],
    atr: float,
    touch_atr: float = 0.42,
    break_tol_atr: float = 0.30,
) -> tuple[ConfluenceHit | None, ConfluenceHit | None]:
    """Verifica si el precio probó y respetó una línea de tendencia en las últimas 2 velas."""
    if len(candles) < 2 or not trendlines:
        return None, None

    last = candles[-1]
    recent = candles[-2:]
    tol = touch_atr * atr
    break_tol = break_tol_atr * atr

    buy_hit: ConfluenceHit | None = None
    sell_hit: ConfluenceHit | None = None

    for tl in trendlines:
        proj = tl.projected_price
        weight = 24 if tl.touches >= 3 else 18
        if tl.direction == "BUY":
            touched = any(c.low <= proj + tol and c.high >= proj - tol for c in recent)
            held = last.close >= proj - break_tol and abs(last.close - proj) <= 1.25 * atr
            if touched and held:
                buy_hit = ConfluenceHit(
                    category="TRENDLINE",
                    label="Línea de tendencia alcista",
                    detail=f"Soporte dinámico en {proj:.2f} ({tl.touches} toques)",
                    weight=weight,
                )
        else:
            touched = any(c.high >= proj - tol and c.low <= proj + tol for c in recent)
            held = last.close <= proj + break_tol and abs(last.close - proj) <= 1.25 * atr
            if touched and held:
                sell_hit = ConfluenceHit(
                    category="TRENDLINE",
                    label="Línea de tendencia bajista",
                    detail=f"Resistencia dinámica en {proj:.2f} ({tl.touches} toques)",
                    weight=weight,
                )

    return buy_hit, sell_hit
