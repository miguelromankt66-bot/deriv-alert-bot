"""Cálculo de ATR, EMAs, RSI, detección de swings, CHoCH y sesgo estructural en tiempo real."""

from __future__ import annotations

import numpy as np

from src.models import Candle, SwingPoint, TrendBias


def compute_atr(candles: list[Candle], period: int = 14) -> float:
    """Calcula el Average True Range (ATR) con recorte suave contra spikes aislados."""
    if len(candles) < 2:
        return candles[0].range if candles else 1.0

    trs: list[float] = []
    for i in range(1, len(candles)):
        prev_close = candles[i - 1].close
        c = candles[i]
        tr = max(
            c.high - c.low,
            abs(c.high - prev_close),
            abs(c.low - prev_close),
        )
        trs.append(tr)

    window = trs[-period:] if len(trs) >= period else trs
    if not window:
        return 1.0

    arr = np.array(window, dtype=float)
    if len(arr) >= 8:
        p90 = float(np.percentile(arr, 90))
        arr = np.minimum(arr, p90 * 1.5)
    atr = float(np.mean(arr))
    return atr if atr > 0 else 1e-6


def compute_atr_ratio(
    candles: list[Candle],
    period: int = 14,
    avg_window: int = 20,
) -> float:
    """Compara el ATR actual con su media reciente para detectar mercados dormidos (<0.85)."""
    if len(candles) < period + avg_window + 2:
        return 1.0

    trs: list[float] = []
    for i in range(1, len(candles)):
        pc = candles[i - 1].close
        c = candles[i]
        trs.append(max(c.high - c.low, abs(c.high - pc), abs(c.low - pc)))

    # Media móvil simple de True Range en las últimas `avg_window` barras
    end_idx = len(trs)
    cur_atr = sum(trs[end_idx - period : end_idx]) / period
    hist_sum = 0.0
    for k in range(avg_window):
        e = end_idx - k
        hist_sum += sum(trs[e - period : e]) / period
    mean_atr = hist_sum / avg_window
    return (cur_atr / mean_atr) if mean_atr > 1e-12 else 1.0


def compute_ema(values: list[float], period: int) -> list[float]:
    """Calcula una Media Móvil Exponencial (EMA)."""
    if not values:
        return []
    k = 2.0 / (period + 1)
    ema = [values[0]]
    for v in values[1:]:
        ema.append(v * k + ema[-1] * (1.0 - k))
    return ema


def compute_rsi(candles: list[Candle], period: int = 14) -> float:
    """Calcula el RSI(14) de Wilder para evitar entradas en zonas de agotamiento."""
    if len(candles) < period + 2:
        return 50.0

    closes = [c.close for c in candles]
    deltas = [closes[i] - closes[i - 1] for i in range(1, len(closes))]
    gains = [max(d, 0.0) for d in deltas]
    losses = [max(-d, 0.0) for d in deltas]

    avg_gain = sum(gains[:period]) / period
    avg_loss = sum(losses[:period]) / period

    for i in range(period, len(deltas)):
        avg_gain = (avg_gain * (period - 1) + gains[i]) / period
        avg_loss = (avg_loss * (period - 1) + losses[i]) / period

    if avg_loss == 0:
        return 100.0 if avg_gain > 0 else 50.0
    rs = avg_gain / avg_loss
    return round(100.0 - (100.0 / (1.0 + rs)), 2)


def detect_swings(
    candles: list[Candle],
    left: int = 4,
    right: int = 4,
) -> list[SwingPoint]:
    """Detecta Swing Highs y Swing Lows confirmados con ventana izquierda/derecha."""
    n = len(candles)
    if n < left + right + 1:
        return []

    swings: list[SwingPoint] = []
    highs = [c.high for c in candles]
    lows = [c.low for c in candles]

    for i in range(left, n - right):
        left_highs = highs[i - left : i]
        right_highs = highs[i + 1 : i + right + 1]
        if highs[i] > max(left_highs) and highs[i] >= max(right_highs):
            swings.append(
                SwingPoint(index=i, epoch=candles[i].epoch, price=highs[i], kind="HIGH")
            )

        left_lows = lows[i - left : i]
        right_lows = lows[i + 1 : i + right + 1]
        if lows[i] < min(left_lows) and lows[i] <= min(right_lows):
            swings.append(
                SwingPoint(index=i, epoch=candles[i].epoch, price=lows[i], kind="LOW")
            )

    swings.sort(key=lambda s: s.index)
    return swings


def detect_short_term_regime(
    candles: list[Candle],
    swings: list[SwingPoint],
) -> tuple[TrendBias, str | None]:
    """Detecta un giro real de tendencia local sin bloquear retrocesos sanos de 4–6 velas a Fibo/OB."""
    if len(candles) < 55:
        return "NEUTRAL", None

    closes = [c.close for c in candles]
    ema21 = compute_ema(closes, 21)
    ema55 = compute_ema(closes, 55)

    slope21 = ema21[-1] - ema21[-6]
    slope55 = ema55[-1] - ema55[-6]
    below_ema21_10 = sum(1 for k in range(-10, 0) if closes[k] < ema21[k])
    above_ema21_10 = sum(1 for k in range(-10, 0) if closes[k] > ema21[k])

    lows = [s for s in swings if s.kind == "LOW"]
    highs = [s for s in swings if s.kind == "HIGH"]

    # Quiebre bajista confirmado (CHoCH): rompió por cierre el último Swing Low Y ya marcó un Lower High
    bearish_choch = False
    bullish_choch = False
    if lows and len(highs) >= 2:
        last_low = lows[-1]
        broke_low = any(c.close < last_low.price for c in candles[last_low.index + 1 :])
        lower_high = highs[-1].price < highs[-2].price
        if broke_low and lower_high and closes[-1] < ema21[-1] and slope21 < 0:
            bearish_choch = True
    if highs and len(lows) >= 2:
        last_high = highs[-1]
        broke_high = any(c.close > last_high.price for c in candles[last_high.index + 1 :])
        higher_low = lows[-1].price > lows[-2].price
        if broke_high and higher_low and closes[-1] > ema21[-1] and slope21 > 0:
            bullish_choch = True

    # Caída real sostenida: EMA21 < EMA55 cayendo con cierre bajo EMA55, o 8+ de 10 velas bajo EMA21 cayendo, o CHoCH+LH
    if ema21[-1] < ema55[-1] and slope21 < 0 and slope55 < 0 and closes[-1] < ema55[-1]:
        return "BEARISH", "Tendencia local bajista confirmada (EMA 21 < EMA 55 cayendo)"
    if below_ema21_10 >= 8 and slope21 < 0 and closes[-1] < ema21[-1]:
        return "BEARISH", "Caída sostenida bajo EMA 21 (8+ de últimas 10 velas)"
    if bearish_choch:
        return "BEARISH", "Quiebre bajista confirmado (CHoCH + Lower High)"

    # Subida real sostenida: simétrico
    if ema21[-1] > ema55[-1] and slope21 > 0 and slope55 > 0 and closes[-1] > ema55[-1]:
        return "BULLISH", "Tendencia local alcista confirmada (EMA 21 > EMA 55 subiendo)"
    if above_ema21_10 >= 8 and slope21 > 0 and closes[-1] > ema21[-1]:
        return "BULLISH", "Subida sostenida sobre EMA 21 (8+ de últimas 10 velas)"
    if bullish_choch:
        return "BULLISH", "Quiebre alcista confirmado (CHoCH + Higher Low)"

    return "NEUTRAL", None


def determine_trend_bias(
    candles: list[Candle],
    swings: list[SwingPoint],
) -> TrendBias:
    """Combina estructura de mercado (HH/HL vs LH/LL) con EMA 21/55 para un sesgo HTF/local estable."""
    highs = [s for s in swings if s.kind == "HIGH"]
    lows = [s for s in swings if s.kind == "LOW"]

    struct_score = 0
    if len(highs) >= 2 and len(lows) >= 2:
        hh = highs[-1].price > highs[-2].price
        hl = lows[-1].price > lows[-2].price
        lh = highs[-1].price < highs[-2].price
        ll = lows[-1].price < lows[-2].price
        if hh and hl:
            struct_score = 2
        elif lh and ll:
            struct_score = -2
        elif hh or hl:
            struct_score = 1
        elif lh or ll:
            struct_score = -1

    closes = [c.close for c in candles]
    ema_score = 0
    if len(closes) >= 55:
        ema21 = compute_ema(closes, 21)
        ema55 = compute_ema(closes, 55)
        slope55 = ema55[-1] - ema55[-6]
        if ema21[-1] > ema55[-1] and slope55 > 0:
            ema_score = 1
        elif ema21[-1] < ema55[-1] and slope55 < 0:
            ema_score = -1

    total = struct_score + ema_score
    if total >= 2:
        return "BULLISH"
    if total <= -2:
        return "BEARISH"
    return "NEUTRAL"
