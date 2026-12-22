"""Motor integrador v6: Precisión TP1 1:1.4 + EMA 200 + Volatilidad Viva + Impulso M15."""

from __future__ import annotations

from src.analysis.confirmation import detect_candle_confirmation
from src.analysis.fibonacci import detect_fibonacci
from src.analysis.fvg import check_fvg_confluence, detect_fvgs
from src.analysis.order_blocks import check_ob_confluence, detect_order_blocks
from src.analysis.support_resistance import check_sr_confluence, detect_sr_zones
from src.analysis.swings import (
    compute_atr,
    compute_atr_ratio,
    compute_ema,
    compute_rsi,
    detect_short_term_regime,
    determine_trend_bias,
    detect_swings,
)
from src.analysis.trendlines import check_trendline_confluence, detect_trendlines
from src.config import AnalysisConfig, get_symbol_profile
from src.models import (
    GRADE_RANK,
    AnalysisSnapshot,
    Candle,
    CandleConfirmation,
    ConfluenceHit,
    ConfluenceSignal,
    Direction,
    FairValueGap,
    FibSetup,
    Grade,
    OrderBlock,
    SRZone,
    SwingPoint,
    TradePlan,
    TrendBias,
)


def compute_htf_bias(
    htf_candles: list[Candle],
    cfg: AnalysisConfig | None = None,
) -> TrendBias:
    """Calcula el sesgo direccional de la temporalidad superior (HTF)."""
    c = cfg or AnalysisConfig()
    if len(htf_candles) < 30:
        return "NEUTRAL"
    eval_htf = htf_candles[:-1] if (c.use_closed_candle and len(htf_candles) > 35) else htf_candles
    swings = detect_swings(eval_htf, left=c.swing_left, right=c.swing_right)
    return determine_trend_bias(eval_htf, swings)


def _cap_grade(current_cap: Grade, max_allowed: Grade) -> Grade:
    return max_allowed if GRADE_RANK[max_allowed] < GRADE_RANK[current_cap] else current_cap


def _score_to_grade(score: int, cap: Grade) -> Grade:
    if score >= 82:
        raw: Grade = "A+"
    elif score >= 68:
        raw = "A"
    elif score >= 54:
        raw = "B"
    else:
        raw = "C"
    return _cap_grade(raw, cap)


def _build_trade_plan(
    direction: Direction,
    candles: list[Candle],
    atr: float,
    sr_zones: list[SRZone],
    order_blocks: list[OrderBlock],
    fvgs: list[FairValueGap],
    fib_setup: FibSetup | None,
    swings: list[SwingPoint],
    cfg: AnalysisConfig,
    min_rr_override: float | None = None,
) -> tuple[TradePlan | None, float, str | None]:
    """Calcula SL estructural, verifica espacio libre (min_rr) y calibra TP1 óptimo (v6: 1:1.4)."""
    _ = (fvgs, fib_setup, swings)
    min_room_rr = min_rr_override if min_rr_override is not None else cfg.min_rr_ratio
    tp1_target_rr = min(min_room_rr, cfg.tp1_max_rr)
    entry = candles[-1].close
    recent_bars = candles[-3:]

    if direction == "BUY":
        anchor_low = min(c.low for c in recent_bars)
        for ob in order_blocks:
            if ob.direction == "BUY" and ob.low <= entry <= ob.high + 1.5 * atr:
                anchor_low = min(anchor_low, ob.low)

        raw_sl = anchor_low - cfg.sl_buffer_atr * atr
        risk = entry - raw_sl

        if risk < cfg.min_sl_atr * atr:
            raw_sl = entry - cfg.min_sl_atr * atr
            risk = entry - raw_sl
        if risk > cfg.max_sl_atr * atr:
            return None, 0.0, f"Entrada extendida (SL a {risk / atr:.1f}x ATR > {cfg.max_sl_atr:.1f}x)"

        # Obstáculos por encima: resistencias mayores Y Order Blocks bajistas frescos (oferta institucional)
        sr_walls = [
            z.low for z in sr_zones if z.role == "RESISTANCE" and z.low > entry + 0.35 * atr
        ]
        ob_walls = [
            ob.low for ob in order_blocks if ob.direction == "SELL" and ob.low > entry + 0.30 * atr
        ]
        obstacles = sorted(sr_walls + ob_walls)
        nearest_wall = obstacles[0] if obstacles else None
        available_room_rr = 3.0
        if nearest_wall is not None:
            available_room_rr = (nearest_wall - entry) / risk
            if available_room_rr < min_room_rr:
                wall_kind = "Order Block bajista" if nearest_wall in ob_walls else "Resistencia"
                return None, available_room_rr, f"{wall_kind} muy cerca en {nearest_wall:.2f} (R:R {available_room_rr:.2f} < {min_room_rr:.1f})"

        tp1 = entry + tp1_target_rr * risk
        if nearest_wall is not None:
            tp1 = min(tp1, nearest_wall - 0.15 * atr)

        rr = round((tp1 - entry) / risk, 2)
        if rr < min(min_room_rr, cfg.tp1_max_rr) - 0.05:
            return None, available_room_rr, f"R:R insuficiente ({rr:.2f} < {tp1_target_rr:.1f})"

        tp2_rr = max(cfg.tp2_target_rr, rr + 0.8)
        tp2 = entry + tp2_rr * risk
        return (
            TradePlan(
                entry=round(entry, 4),
                stop_loss=round(raw_sl, 4),
                take_profit_1=round(tp1, 4),
                take_profit_2=round(tp2, 4),
                risk_reward=rr,
            ),
            available_room_rr,
            None,
        )

    # --- SELL ---
    anchor_high = max(c.high for c in recent_bars)
    for ob in order_blocks:
        if ob.direction == "SELL" and ob.low - 1.5 * atr <= entry <= ob.high:
            anchor_high = max(anchor_high, ob.high)

    raw_sl = anchor_high + cfg.sl_buffer_atr * atr
    risk = raw_sl - entry

    if risk < cfg.min_sl_atr * atr:
        raw_sl = entry + cfg.min_sl_atr * atr
        risk = raw_sl - entry
    if risk > cfg.max_sl_atr * atr:
        return None, 0.0, f"Entrada extendida (SL a {risk / atr:.1f}x ATR > {cfg.max_sl_atr:.1f}x)"

    sr_walls = [
        z.high for z in sr_zones if z.role == "SUPPORT" and z.high < entry - 0.35 * atr
    ]
    ob_walls = [
        ob.high for ob in order_blocks if ob.direction == "BUY" and ob.high < entry - 0.30 * atr
    ]
    obstacles = sorted(sr_walls + ob_walls, reverse=True)
    nearest_wall = obstacles[0] if obstacles else None
    available_room_rr = 3.0
    if nearest_wall is not None:
        available_room_rr = (entry - nearest_wall) / risk
        if available_room_rr < min_room_rr:
            wall_kind = "Order Block alcista" if nearest_wall in ob_walls else "Soporte"
            return None, available_room_rr, f"{wall_kind} muy cerca en {nearest_wall:.2f} (R:R {available_room_rr:.2f} < {min_room_rr:.1f})"

    tp1 = entry - tp1_target_rr * risk
    if nearest_wall is not None:
        tp1 = max(tp1, nearest_wall + 0.15 * atr)

    rr = round((entry - tp1) / risk, 2)
    if rr < min(min_room_rr, cfg.tp1_max_rr) - 0.05:
        return None, available_room_rr, f"R:R insuficiente ({rr:.2f} < {tp1_target_rr:.1f})"

    tp2_rr = max(cfg.tp2_target_rr, rr + 0.8)
    tp2 = entry - tp2_rr * risk
    return (
        TradePlan(
            entry=round(entry, 4),
            stop_loss=round(raw_sl, 4),
            take_profit_1=round(tp1, 4),
            take_profit_2=round(tp2, 4),
            risk_reward=rr,
        ),
        available_room_rr,
        None,
    )


def _compute_quality_grade(
    direction: Direction,
    hits: list[ConfluenceHit],
    trend_bias: TrendBias,
    htf_bias: TrendBias,
    confirmation: CandleConfirmation | None,
    plan: TradePlan,
    grade_cap: Grade,
    penalty: int = 0,
    available_room_rr: float = 2.2,
    m15_impulse_boost: bool = False,
) -> tuple[int, Grade]:
    score = sum(h.weight for h in hits)
    if (direction == "BUY" and htf_bias == "BULLISH") or (direction == "SELL" and htf_bias == "BEARISH"):
        score += 14
    elif m15_impulse_boost:
        # En M15 con H1 lateral pero tendencia local + EMA 200 alineadas
        score += 10
    if (direction == "BUY" and trend_bias == "BULLISH") or (direction == "SELL" and trend_bias == "BEARISH"):
        score += 8
    if confirmation is not None:
        score += int(round(confirmation.strength * 14))
    if max(plan.risk_reward, available_room_rr) >= 2.2:
        score += 6
    score -= penalty

    score = max(0, min(100, score))
    grade = _score_to_grade(score, grade_cap)
    # Ajustar score visual si fue limitado por un filtro estricto (para coherencia Grado <-> Score)
    cap_ceil = {"A+": 100, "A": 81, "B": 67, "C": 53}[grade]
    score = min(score, cap_ceil)
    return score, grade


def analyze_market(
    symbol: str,
    symbol_name: str,
    timeframe: str,
    candles: list[Candle],
    config: AnalysisConfig | None = None,
    htf_timeframe: str | None = None,
    htf_bias: TrendBias = "NEUTRAL",
    min_grade: Grade | None = None,
) -> tuple[AnalysisSnapshot, ConfluenceSignal | None]:
    """Ejecuta todos los detectores y clasifica el setup en Grado A+, A, B o C."""
    cfg = config or AnalysisConfig()
    effective_min_grade: Grade = min_grade or (cfg.min_grade if cfg.min_grade in GRADE_RANK else "A+")  # type: ignore[assignment]
    strict_a_plus = effective_min_grade == "A+"

    if len(candles) < 30:
        raise ValueError(f"Se requieren al menos 30 velas para analizar {symbol} {timeframe}")

    profile = get_symbol_profile(symbol)
    full_eval_candles = candles[:-1] if (cfg.use_closed_candle and len(candles) >= 35) else candles
    # Usar las últimas 120 velas para estructura fresca (S/R, OB, Fibo, TL) y todo el historial (260) para EMA 200
    eval_candles = full_eval_candles[-120:] if len(full_eval_candles) > 120 else full_eval_candles

    atr = compute_atr(eval_candles, period=cfg.atr_period)
    swings = detect_swings(eval_candles, left=cfg.swing_left, right=cfg.swing_right)
    trend_bias = determine_trend_bias(eval_candles, swings)
    effective_htf_bias = htf_bias if htf_timeframe else trend_bias

    # 1. Soportes y Resistencias
    sr_zones = detect_sr_zones(
        eval_candles,
        swings,
        atr,
        cluster_atr=cfg.sr_cluster_atr,
        min_touches=cfg.sr_min_touches,
        max_zones=cfg.sr_max_zones,
    )
    sr_buy, sr_sell = check_sr_confluence(eval_candles, sr_zones, atr, touch_atr=cfg.sr_touch_atr)

    # 2. Fibonacci
    fib_setup, fib_buy, fib_sell = detect_fibonacci(
        eval_candles,
        swings,
        atr,
        min_leg_atr=cfg.fib_min_leg_atr,
        touch_atr=cfg.fib_touch_atr,
        key_levels=cfg.fib_key_levels,
    )

    # 3. Order Blocks
    order_blocks = detect_order_blocks(
        eval_candles,
        atr,
        min_impulse_atr=cfg.ob_min_impulse_atr,
        lookahead_bars=cfg.ob_lookahead_bars,
        require_fresh=cfg.ob_require_fresh,
    )
    ob_buy, ob_sell = check_ob_confluence(eval_candles, order_blocks, atr, touch_atr=cfg.ob_touch_atr)

    # 4. Fair Value Gaps (referencia visual en el gráfico)
    fvgs = detect_fvgs(
        eval_candles,
        atr,
        min_size_atr=cfg.fvg_min_size_atr,
        min_body_atr=cfg.fvg_min_body_atr,
        max_per_side=cfg.fvg_max_per_side,
    )
    check_fvg_confluence(eval_candles, fvgs, atr, touch_atr=cfg.fvg_touch_atr)

    # 5. Líneas de tendencia
    trendlines = detect_trendlines(
        eval_candles,
        swings,
        atr,
        touch_atr=cfg.tl_touch_atr,
        break_tol_atr=cfg.tl_break_tolerance_atr,
        min_bars_apart=cfg.tl_min_bars_apart,
    )
    tl_buy, tl_sell = check_trendline_confluence(
        eval_candles,
        trendlines,
        atr,
        touch_atr=cfg.tl_touch_atr,
        break_tol_atr=cfg.tl_break_tolerance_atr,
    )

    # 6. Confirmación de vela
    buy_conf, sell_conf = detect_candle_confirmation(eval_candles, atr, profile=profile)

    buy_hits: list[ConfluenceHit] = [h for h in (sr_buy, fib_buy, ob_buy, tl_buy) if h is not None]
    sell_hits: list[ConfluenceHit] = [h for h in (sr_sell, fib_sell, ob_sell, tl_sell) if h is not None]

    if cfg.boom_crash_with_spike_only:
        if profile == "BOOM":
            sell_hits = []
        elif profile == "CRASH":
            buy_hits = []

    closes_macro = [c.close for c in full_eval_candles]
    ema200_checked = len(full_eval_candles) >= 120
    ema200_full = compute_ema(closes_macro, 200) if ema200_checked else []
    ema200_aligned_view = ema200_full[-len(eval_candles) :] if ema200_full else []

    snapshot = AnalysisSnapshot(
        symbol=symbol,
        symbol_name=symbol_name,
        timeframe=timeframe,
        candles=eval_candles,
        atr=atr,
        trend_bias=trend_bias,
        profile=profile,
        htf_timeframe=htf_timeframe,
        htf_bias=effective_htf_bias,
        swings=swings,
        sr_zones=sr_zones,
        fib_setup=fib_setup,
        order_blocks=order_blocks,
        fvgs=fvgs,
        trendlines=trendlines,
        buy_hits=buy_hits,
        sell_hits=sell_hits,
        buy_confirmation=buy_conf,
        sell_confirmation=sell_conf,
        ema200_values=ema200_aligned_view,
    )

    # --- Filtro A: Mínimo de confluencias y empates ---
    buy_n, sell_n = len(buy_hits), len(sell_hits)
    if buy_n < cfg.min_confluences and sell_n < cfg.min_confluences:
        return snapshot, None

    if buy_n == sell_n:
        if cfg.block_ambiguous_ties:
            snapshot.rejection_reason = f"Empate ambiguo (BUY:{buy_n} vs SELL:{sell_n})"
            return snapshot, None
        if effective_htf_bias == "BULLISH":
            chosen_dir, chosen_hits, chosen_conf = "BUY", buy_hits, buy_conf
        elif effective_htf_bias == "BEARISH":
            chosen_dir, chosen_hits, chosen_conf = "SELL", sell_hits, sell_conf
        else:
            snapshot.rejection_reason = "Empate sin sesgo HTF claro"
            return snapshot, None
    elif buy_n > sell_n:
        chosen_dir, chosen_hits, chosen_conf = "BUY", buy_hits, buy_conf
    else:
        chosen_dir, chosen_hits, chosen_conf = "SELL", sell_hits, sell_conf

    grade_cap: Grade = "A+"
    penalty = 0
    risk_notes: list[str] = []

    # --- Filtro B: Alineación Multi-Temporalidad (MTF) ---
    htf_opposed = (chosen_dir == "BUY" and effective_htf_bias == "BEARISH") or (
        chosen_dir == "SELL" and effective_htf_bias == "BULLISH"
    )
    local_aligned = (chosen_dir == "BUY" and trend_bias == "BULLISH") or (
        chosen_dir == "SELL" and trend_bias == "BEARISH"
    )
    local_opposed = (chosen_dir == "BUY" and trend_bias == "BEARISH") or (
        chosen_dir == "SELL" and trend_bias == "BULLISH"
    )

    ema200_now = ema200_full[-1] if ema200_checked else eval_candles[-1].close
    ema200_aligned = (
        (eval_candles[-1].close > ema200_now)
        if chosen_dir == "BUY"
        else (eval_candles[-1].close < ema200_now)
    ) if ema200_checked else True
    m15_impulse_boost = False

    if cfg.require_htf_alignment:
        if htf_opposed:
            reason = f"Contra tendencia HTF ({htf_timeframe or timeframe} {'bajista' if effective_htf_bias == 'BEARISH' else 'alcista'})"
            if strict_a_plus or effective_min_grade in ("A", "B"):
                snapshot.rejection_reason = reason
                return snapshot, None
            # En Grado C se permite como señal agresiva con advertencia clara
            grade_cap = _cap_grade(grade_cap, "C")
            penalty += 22
            risk_notes.append(reason)

        if local_opposed and len(chosen_hits) < 3:
            reason = "Contra tendencia local con menos de 3 confluencias"
            if strict_a_plus:
                snapshot.rejection_reason = reason
                return snapshot, None
            grade_cap = _cap_grade(grade_cap, "B")
            penalty += 12
            risk_notes.append(reason)

        if cfg.require_directional_htf_intraday and timeframe in ("M15", "M30") and effective_htf_bias == "NEUTRAL":
            # Impulso M15 v6: permitir M15 A+ si la tendencia local + EMA 200 están alineadas
            if (
                timeframe == "M15"
                and cfg.allow_m15_local_ema200_impulse
                and local_aligned
                and ema200_aligned
            ):
                m15_impulse_boost = True
            else:
                reason = f"En {timeframe} la tendencia mayor está lateral"
                if strict_a_plus:
                    snapshot.rejection_reason = f"En {timeframe} se requiere tendencia HTF clara (actual: lateral)"
                    return snapshot, None
                grade_cap = _cap_grade(grade_cap, "A")
                penalty += 8
                risk_notes.append(reason)
        elif effective_htf_bias == "NEUTRAL" and len(chosen_hits) < 3 and not local_aligned:
            reason = "HTF lateral sin tendencia local clara"
            if strict_a_plus:
                snapshot.rejection_reason = "HTF lateral sin tendencia local clara (requiere 3+ confluencias)"
                return snapshot, None
            grade_cap = _cap_grade(grade_cap, "B")
            penalty += 10
            risk_notes.append(reason)

    # --- Filtro B4 (v6): Macro Tendencia EMA 200 ---
    if cfg.require_ema200_alignment and ema200_checked and not ema200_aligned:
        reason = "Contra tendencia macro EMA 200"
        if strict_a_plus:
            snapshot.rejection_reason = reason
            return snapshot, None
        grade_cap = _cap_grade(grade_cap, "B")
        penalty += 12
        risk_notes.append(reason)

    # --- Filtro B5 (v6): Volatilidad Viva (evitar mercado dormido/comprimido) ---
    if len(eval_candles) >= cfg.atr_period + 22:
        atr_ratio = compute_atr_ratio(eval_candles, period=cfg.atr_period, avg_window=20)
        if atr_ratio < cfg.min_atr_ratio:
            reason = f"Volatilidad dormida (ATR relativo {atr_ratio:.2f} < {cfg.min_atr_ratio:.2f})"
            if strict_a_plus:
                snapshot.rejection_reason = reason
                return snapshot, None
            grade_cap = _cap_grade(grade_cap, "B")
            penalty += 12
            risk_notes.append(reason)

    # --- Filtro B6 (v6): Bloquear pareja débil Order Block + Trendline sola ---
    hit_cats = {h.category for h in chosen_hits}
    if cfg.block_ob_trendline_only and hit_cats == {"ORDER_BLOCK", "TRENDLINE"}:
        reason = "Confluencia OB + Trendline sola sin S/R ni Fibonacci"
        if strict_a_plus:
            snapshot.rejection_reason = reason
            return snapshot, None
        grade_cap = _cap_grade(grade_cap, "B")
        penalty += 14
        risk_notes.append(reason)

    # --- Filtro B1b: Boom/Crash en M15 tiene demasiado ruido de spikes (preferir M30/H1) ---
    if profile in ("BOOM", "CRASH") and timeframe == "M15":
        reason = "Boom/Crash en M15 tiene alto ruido (preferir M30 o H1)"
        if strict_a_plus or effective_min_grade in ("A", "B"):
            snapshot.rejection_reason = reason
            return snapshot, None
        grade_cap = _cap_grade(grade_cap, "C")
        penalty += 18
        risk_notes.append(reason)

    # --- Filtro B2: Tendencia activa inmediata (CHoCH / EMA 9-21) ---
    # Bloquea comprar cuando el gráfico visible viene cayendo con EMA9 < EMA21 y EMA21 cayendo (o viceversa)
    short_regime, short_reason = detect_short_term_regime(eval_candles, swings)
    short_opposed = (chosen_dir == "BUY" and short_regime == "BEARISH") or (
        chosen_dir == "SELL" and short_regime == "BULLISH"
    )
    if short_opposed:
        reason = short_reason or f"Contra tendencia activa ({short_regime})"
        if strict_a_plus or effective_min_grade in ("A", "B"):
            snapshot.rejection_reason = reason
            return snapshot, None
        grade_cap = _cap_grade(grade_cap, "C")
        penalty += 24
        risk_notes.append(reason)

    # --- Filtro B3: Anti-techo / Anti-piso (no comprar en el tope agotado de un rally ni vender en el fondo) ---
    recent_50 = eval_candles[-50:] if len(eval_candles) >= 50 else eval_candles
    r_high = max(c.high for c in recent_50)
    r_low = min(c.low for c in recent_50)
    r_span = r_high - r_low
    if r_span > 2.5 * atr:
        pos_in_range = (eval_candles[-1].close - r_low) / r_span
        closes_all = [c.close for c in eval_candles]
        ema21_now = compute_ema(closes_all, 21)[-1]
        if chosen_dir == "BUY" and pos_in_range > 0.85 and (eval_candles[-1].close - ema21_now) > 1.2 * atr:
            reason = f"Comprando demasiado arriba en el rango ({pos_in_range * 100:.0f}%, zona Premium)"
            if strict_a_plus or effective_min_grade == "A":
                snapshot.rejection_reason = reason
                return snapshot, None
            grade_cap = _cap_grade(grade_cap, "B")
            penalty += 14
            risk_notes.append(reason)
        if chosen_dir == "SELL" and pos_in_range < 0.15 and (ema21_now - eval_candles[-1].close) > 1.2 * atr:
            reason = f"Vendiendo demasiado abajo en el rango ({pos_in_range * 100:.0f}%, zona Discount)"
            if strict_a_plus or effective_min_grade == "A":
                snapshot.rejection_reason = reason
                return snapshot, None
            grade_cap = _cap_grade(grade_cap, "B")
            penalty += 14
            risk_notes.append(reason)

    # --- Filtro C: Momentum RSI ---
    rsi_val = compute_rsi(eval_candles, period=cfg.rsi_period)
    if chosen_dir == "BUY" and rsi_val > cfg.rsi_buy_max:
        reason = f"Compra agotada (RSI {rsi_val:.1f} > {cfg.rsi_buy_max:.0f})"
        if strict_a_plus or effective_min_grade == "A":
            snapshot.rejection_reason = reason
            return snapshot, None
        grade_cap = _cap_grade(grade_cap, "C")
        penalty += 14
        risk_notes.append(reason)
    if chosen_dir == "SELL" and rsi_val < cfg.rsi_sell_min:
        reason = f"Venta sobrevendida (RSI {rsi_val:.1f} < {cfg.rsi_sell_min:.0f})"
        if strict_a_plus or effective_min_grade == "A":
            snapshot.rejection_reason = reason
            return snapshot, None
        grade_cap = _cap_grade(grade_cap, "C")
        penalty += 14
        risk_notes.append(reason)

    # --- Filtro D: Vela de confirmación y anti-persecución ---
    last_bar = eval_candles[-1]
    candle_in_dir = (chosen_dir == "BUY" and last_bar.is_bullish) or (chosen_dir == "SELL" and last_bar.is_bearish)

    if cfg.require_confirmation_candle and chosen_conf is None:
        reason = f"Sin vela institucional de rechazo (Sweep/PinBar/Envolvente) para {chosen_dir}"
        if strict_a_plus or effective_min_grade == "A":
            snapshot.rejection_reason = reason
            return snapshot, None
        if candle_in_dir:
            grade_cap = _cap_grade(grade_cap, "B")
            penalty += 10
            risk_notes.append("Vela a favor sin patrón institucional fuerte")
        else:
            grade_cap = _cap_grade(grade_cap, "C")
            penalty += 18
            risk_notes.append("En zona sin vela de confirmación aún")

    if last_bar.range > cfg.max_entry_candle_atr * atr:
        reason = f"Vela de entrada sobreextendida ({last_bar.range / atr:.1f}x ATR)"
        if strict_a_plus or effective_min_grade == "A":
            snapshot.rejection_reason = reason
            return snapshot, None
        grade_cap = _cap_grade(grade_cap, "C")
        penalty += 15
        risk_notes.append(reason)

    # --- Filtro E: Plan de riesgo (SL estructural + espacio libre + TP1 calibrado v6) ---
    rr_floor = cfg.min_rr_ratio if strict_a_plus else (1.5 if effective_min_grade == "A" else (1.35 if effective_min_grade == "B" else 1.2))
    trade_plan, available_room_rr, plan_err = _build_trade_plan(
        direction=chosen_dir,
        candles=eval_candles,
        atr=atr,
        sr_zones=sr_zones,
        order_blocks=order_blocks,
        fvgs=fvgs,
        fib_setup=fib_setup,
        swings=swings,
        cfg=cfg,
        min_rr_override=rr_floor,
    )
    if trade_plan is None:
        snapshot.rejection_reason = plan_err
        return snapshot, None

    target_rr_floor = min(cfg.min_rr_ratio, cfg.tp1_max_rr)
    if trade_plan.risk_reward < target_rr_floor - 0.05:
        grade_cap = _cap_grade(grade_cap, "B" if trade_plan.risk_reward >= 1.25 else "C")
        risk_notes.append(f"R:R moderado (1:{trade_plan.risk_reward:.1f})")

    quality_score, grade = _compute_quality_grade(
        direction=chosen_dir,
        hits=chosen_hits,
        trend_bias=trend_bias,
        htf_bias=effective_htf_bias,
        confirmation=chosen_conf,
        plan=trade_plan,
        grade_cap=grade_cap,
        penalty=penalty,
        available_room_rr=available_room_rr,
        m15_impulse_boost=m15_impulse_boost,
    )

    if quality_score < 40:
        snapshot.rejection_reason = f"Puntaje demasiado bajo ({quality_score}/100 < 40)"
        return snapshot, None
    if GRADE_RANK[grade] < GRADE_RANK[effective_min_grade]:
        snapshot.rejection_reason = f"Calidad insuficiente (Grado {grade}, {quality_score}/100 < {effective_min_grade})"
        return snapshot, None
    if strict_a_plus and quality_score < cfg.min_quality_score:
        snapshot.rejection_reason = f"Calidad insuficiente (Grado {grade}, {quality_score}/{cfg.min_quality_score})"
        return snapshot, None

    signal = ConfluenceSignal(
        symbol=symbol,
        symbol_name=symbol_name,
        timeframe=timeframe,
        direction=chosen_dir,
        current_price=last_bar.close,
        candle_epoch=last_bar.epoch,
        trend_bias=trend_bias,
        htf_timeframe=htf_timeframe,
        htf_bias=effective_htf_bias,
        hits=chosen_hits,
        confirmation=chosen_conf,
        trade_plan=trade_plan,
        quality_score=quality_score,
        grade=grade,
        atr=atr,
        snapshot=snapshot,
        profile=profile,
        risk_notes=risk_notes,
    )
    return snapshot, signal
