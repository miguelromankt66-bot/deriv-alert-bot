"""Medición automática de retrocesos de Fibonacci en zona óptima (Descuento / Premium)."""

from __future__ import annotations

from src.models import Candle, ConfluenceHit, FibSetup, SwingPoint

GOLDEN_RATIOS = (0.618, 0.705)


def detect_fibonacci(
    candles: list[Candle],
    swings: list[SwingPoint],
    atr: float,
    min_leg_atr: float = 2.8,
    touch_atr: float = 0.38,
    key_levels: tuple[float, ...] = (0.5, 0.618, 0.705, 0.786),
) -> tuple[FibSetup | None, ConfluenceHit | None, ConfluenceHit | None]:
    """Traza Fibonacci sobre el impulso estructural reciente y valida reacción en Descuento/Premium."""
    if len(candles) < 12 or len(swings) < 2:
        return None, None, None

    last = candles[-1]
    recent = candles[-2:]
    tol = touch_atr * atr
    min_leg = min_leg_atr * atr
    max_away = 1.25 * atr

    recent_swings = swings[-10:]
    best_setup: FibSetup | None = None

    for end_pos in range(len(recent_swings) - 1, 0, -1):
        end_sp = recent_swings[end_pos]
        candidates = [
            sp
            for sp in recent_swings[max(0, end_pos - 5) : end_pos]
            if sp.kind != end_sp.kind and (end_sp.index - sp.index) >= 4
        ]
        if not candidates:
            continue

        if end_sp.kind == "HIGH":
            start_sp = min(candidates, key=lambda s: s.price)
            leg = end_sp.price - start_sp.price
            if leg < min_leg:
                continue
            # El retroceso debe seguir por encima del origen (sin invalidar el 100%)
            if last.close <= start_sp.price or last.close > end_sp.price:
                continue
            levels = {r: end_sp.price - r * leg for r in key_levels}
            direction = "BUY"
        else:
            start_sp = max(candidates, key=lambda s: s.price)
            leg = start_sp.price - end_sp.price
            if leg < min_leg:
                continue
            if last.close >= start_sp.price or last.close < end_sp.price:
                continue
            levels = {r: end_sp.price + r * leg for r in key_levels}
            direction = "SELL"

        matched_ratio: float | None = None
        matched_price: float | None = None
        best_dist = float("inf")

        for ratio, price in levels.items():
            touched = any((c.low - tol) <= price <= (c.high + tol) for c in recent)
            dist = abs(last.close - price)
            if touched and dist <= max_away and dist < best_dist:
                best_dist = dist
                matched_ratio = ratio
                matched_price = price

        setup = FibSetup(
            direction=direction,
            start_index=start_sp.index,
            end_index=end_sp.index,
            start_price=start_sp.price,
            end_price=end_sp.price,
            levels=levels,
            active_ratio=matched_ratio,
            active_price=matched_price,
        )

        if matched_ratio is not None:
            best_setup = setup
            break
        if best_setup is None:
            best_setup = setup

    if best_setup is None or best_setup.active_ratio is None or best_setup.active_price is None:
        return best_setup, None, None

    ratio = best_setup.active_ratio
    pct = f"{ratio * 100:.1f}%"
    is_golden = ratio in GOLDEN_RATIOS
    tag = "Zona Dorada (OTE)" if is_golden else "Zona Descuento/Premium"
    weight = 28 if is_golden else 22

    hit = ConfluenceHit(
        category="FIBONACCI",
        label=f"Fibonacci {pct}" + (" (OTE)" if is_golden else ""),
        detail=f"{tag} en {best_setup.active_price:.2f} (impulso {best_setup.start_price:.2f} → {best_setup.end_price:.2f})",
        weight=weight,
    )
    if best_setup.direction == "BUY":
        return best_setup, hit, None
    return best_setup, None, hit
