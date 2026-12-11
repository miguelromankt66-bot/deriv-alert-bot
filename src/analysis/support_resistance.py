"""Detección de zonas mayores de Soporte y Resistencia con detección de Role Reversal (Flip)."""

from __future__ import annotations

import numpy as np

from src.models import Candle, ConfluenceHit, SRZone, SwingPoint


def detect_sr_zones(
    candles: list[Candle],
    swings: list[SwingPoint],
    atr: float,
    cluster_atr: float = 0.60,
    min_touches: int = 2,
    max_zones: int = 5,
) -> list[SRZone]:
    """Agrupa swings mayores en zonas limpias sin solapamiento y detecta flips S↔R."""
    if not swings or not candles:
        return []

    max_dist = cluster_atr * atr
    sorted_swings = sorted(swings, key=lambda s: s.price)

    clusters: list[list[SwingPoint]] = []
    for sp in sorted_swings:
        placed = False
        for cluster in clusters:
            center = float(np.mean([p.price for p in cluster]))
            if abs(sp.price - center) <= max_dist:
                cluster.append(sp)
                placed = True
                break
        if not placed:
            clusters.append([sp])

    # Referencia de donde viene el precio antes de las 2 últimas velas
    ref_candles = candles[-7:-2] if len(candles) >= 7 else candles
    ref_price = float(np.mean([c.close for c in ref_candles]))
    current_price = candles[-1].close

    raw_zones: list[SRZone] = []
    for cluster in clusters:
        if len(cluster) < min_touches:
            continue
        prices = [p.price for p in cluster]
        low = min(prices)
        high = max(prices)
        mid = float(np.mean(prices))
        pad = 0.14 * atr
        if high - low < pad:
            low = mid - pad / 2
            high = mid + pad / 2

        role = "SUPPORT" if ref_price >= mid else "RESISTANCE"
        has_high = any(p.kind == "HIGH" for p in cluster)
        has_low = any(p.kind == "LOW" for p in cluster)
        is_flip = (role == "SUPPORT" and has_high) or (role == "RESISTANCE" and has_low)

        raw_zones.append(
            SRZone(
                low=low,
                high=high,
                mid=mid,
                touches=len(cluster),
                role=role,
                last_touch_index=max(p.index for p in cluster),
                is_role_reversal=is_flip,
            )
        )

    # Ordenar por combinación de proximidad, número de toques y relevancia reciente
    n = len(candles)
    raw_zones.sort(
        key=lambda z: (
            (abs(z.mid - current_price) / max(atr, 1e-6))
            - 0.55 * z.touches
            - (0.6 if z.is_role_reversal else 0.0)
            - 0.3 * (z.last_touch_index / max(n, 1))
        )
    )

    # Filtrar zonas que queden demasiado pegadas entre sí (< 1.1 ATR)
    clean_zones: list[SRZone] = []
    for z in raw_zones:
        if all(abs(z.mid - kept.mid) >= 1.1 * atr for kept in clean_zones):
            clean_zones.append(z)
        if len(clean_zones) >= max_zones:
            break

    return clean_zones


def check_sr_confluence(
    candles: list[Candle],
    zones: list[SRZone],
    atr: float,
    touch_atr: float = 0.40,
) -> tuple[ConfluenceHit | None, ConfluenceHit | None]:
    """Verifica reacción en Soporte (BUY) o Resistencia (SELL) en las últimas 2 velas."""
    if len(candles) < 2 or not zones:
        return None, None

    last = candles[-1]
    recent = candles[-2:]
    tol = touch_atr * atr
    max_away = 1.35 * atr

    buy_hit: ConfluenceHit | None = None
    sell_hit: ConfluenceHit | None = None

    for zone in zones:
        if zone.role == "SUPPORT" and buy_hit is None:
            touched = any(c.low <= zone.high + tol and c.high >= zone.low - tol for c in recent)
            held = last.close >= zone.low - 0.35 * atr and (last.close - zone.high) <= max_away
            if touched and held:
                label = "Soporte Flip (R→S)" if zone.is_role_reversal else "Soporte clave"
                weight = 26 if zone.is_role_reversal else 20
                buy_hit = ConfluenceHit(
                    category="SR_ZONE",
                    label=label,
                    detail=f"Zona {zone.low:.2f}–{zone.high:.2f} ({zone.touches} toques)",
                    weight=weight,
                )
        elif zone.role == "RESISTANCE" and sell_hit is None:
            touched = any(c.high >= zone.low - tol and c.low <= zone.high + tol for c in recent)
            held = last.close <= zone.high + 0.35 * atr and (zone.low - last.close) <= max_away
            if touched and held:
                label = "Resistencia Flip (S→R)" if zone.is_role_reversal else "Resistencia clave"
                weight = 26 if zone.is_role_reversal else 20
                sell_hit = ConfluenceHit(
                    category="SR_ZONE",
                    label=label,
                    detail=f"Zona {zone.low:.2f}–{zone.high:.2f} ({zone.touches} toques)",
                    weight=weight,
                )

    return buy_hit, sell_hit
