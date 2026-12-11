"""Detección de Fair Value Gaps (FVG / Ineficiencias) activos sin rellenar."""

from __future__ import annotations

from src.models import Candle, ConfluenceHit, FairValueGap


def detect_fvgs(
    candles: list[Candle],
    atr: float,
    min_size_atr: float = 0.28,
    min_body_atr: float = 0.75,
    max_per_side: int = 2,
) -> list[FairValueGap]:
    """Encuentra Fair Value Gaps alcistas y bajistas vigentes (no invalidados por cierre)."""
    n = len(candles)
    if n < 12:
        return []

    bullish: list[FairValueGap] = []
    bearish: list[FairValueGap] = []
    min_gap = min_size_atr * atr
    min_body = min_body_atr * atr

    # Buscar en las últimas ~70 velas para mantener zonas relevantes y recientes
    start_i = max(1, n - 72)
    for i in range(start_i, n - 3):
        c0 = candles[i - 1]
        c1 = candles[i]
        c2 = candles[i + 1]

        # FVG Alcista: hueco entre el máximo de c0 y el mínimo de c2 tras desplazamiento alcista c1
        if c1.is_bullish and c1.body >= min_body and c2.low > c0.high:
            gap_low = c0.high
            gap_high = c2.low
            size = gap_high - gap_low
            if size >= min_gap:
                # Validar que el FVG no haya sido invalidado (cierre debajo del borde inferior)
                after = candles[i + 2 : max(i + 2, n - 2)]
                invalidated = any(x.close < gap_low - 0.12 * atr for x in after)
                if not invalidated:
                    bullish.append(
                        FairValueGap(
                            direction="BUY",
                            index=i,
                            epoch=c1.epoch,
                            low=gap_low,
                            high=gap_high,
                            size_atr=round(size / max(atr, 1e-6), 2),
                        )
                    )

        # FVG Bajista: hueco entre el mínimo de c0 y el máximo de c2 tras desplazamiento bajista c1
        if c1.is_bearish and c1.body >= min_body and c2.high < c0.low:
            gap_low = c2.high
            gap_high = c0.low
            size = gap_high - gap_low
            if size >= min_gap:
                after = candles[i + 2 : max(i + 2, n - 2)]
                invalidated = any(x.close > gap_high + 0.12 * atr for x in after)
                if not invalidated:
                    bearish.append(
                        FairValueGap(
                            direction="SELL",
                            index=i,
                            epoch=c1.epoch,
                            low=gap_low,
                            high=gap_high,
                            size_atr=round(size / max(atr, 1e-6), 2),
                        )
                    )

    return bullish[-max_per_side:] + bearish[-max_per_side:]


def check_fvg_confluence(
    candles: list[Candle],
    fvgs: list[FairValueGap],
    atr: float,
    touch_atr: float = 0.22,
) -> tuple[ConfluenceHit | None, ConfluenceHit | None]:
    """Verifica si el precio mitigó/reaccionó dentro de un FVG activo en las últimas 2 velas."""
    if len(candles) < 2 or not fvgs:
        return None, None

    last = candles[-1]
    recent = candles[-2:]
    tol = touch_atr * atr
    max_away = 1.25 * atr

    buy_hit: ConfluenceHit | None = None
    sell_hit: ConfluenceHit | None = None

    for fvg in reversed(fvgs):
        if fvg.direction == "BUY" and buy_hit is None:
            in_gap = any(c.low <= fvg.high + tol and c.high >= fvg.low - tol for c in recent)
            held = last.close >= fvg.low - 0.25 * atr and (last.close - fvg.high) <= max_away
            if in_gap and held:
                buy_hit = ConfluenceHit(
                    category="FVG",
                    label="Fair Value Gap alcista",
                    detail=f"Ineficiencia {fvg.low:.2f}–{fvg.high:.2f} ({fvg.size_atr:.1f}x ATR)",
                    weight=24,
                )
        elif fvg.direction == "SELL" and sell_hit is None:
            in_gap = any(c.high >= fvg.low - tol and c.low <= fvg.high + tol for c in recent)
            held = last.close <= fvg.high + 0.25 * atr and (fvg.low - last.close) <= max_away
            if in_gap and held:
                sell_hit = ConfluenceHit(
                    category="FVG",
                    label="Fair Value Gap bajista",
                    detail=f"Ineficiencia {fvg.low:.2f}–{fvg.high:.2f} ({fvg.size_atr:.1f}x ATR)",
                    weight=24,
                )

    return buy_hit, sell_hit
