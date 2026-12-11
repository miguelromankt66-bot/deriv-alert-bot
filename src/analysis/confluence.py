"""Motor integrador v4: Perfiles Volatility/Boom/Crash + 5 pilares + MTF + RSI + Confirmación + R:R."""

from __future__ import annotations

from src.analysis.confirmation import detect_candle_confirmation
from src.analysis.fibonacci import detect_fibonacci
from src.analysis.fvg import check_fvg_confluence, detect_fvgs
from src.analysis.order_blocks import check_ob_confluence, detect_order_blocks
from src.analysis.support_resistance import check_sr_confluence, detect_sr_zones
from src.analysis.swings import compute_atr, compute_rsi, determine_trend_bias, detect_swings
from src.analysis.trendlines import check_trendline_confluence, detect_trendlines
from src.config import AnalysisConfig, get_symbol_profile
from src.models import (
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
) -> tuple[TradePlan | None, str | None]:
    """Calcula SL/TP orientativos y verifica que haya espacio libre para R:R mínimo."""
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
            return None, f"Entrada extendida (SL a {risk / atr:.1f}x ATR > {cfg.max_sl_atr:.1f}x)"

        obstacles = sorted(
            z.low for z in sr_zones if z.role == "RESISTANCE" and z.low > entry + 0.35 * atr
        )
        nearest_wall = obstacles[0] if obstacles else None
        if nearest_wall is not None:
            room_rr = (nearest_wall - entry) / risk
            if room_rr < cfg.min_rr_ratio:
                return None, f"Resistencia muy cerca en {nearest_wall:.2f} (R:R {room_rr:.2f} < {cfg.min_rr_ratio:.1f})"

        target_candidates: list[float] = []
        if nearest_wall is not None:
            target_candidates.append(nearest_wall - 0.15 * atr)
        if fib_setup is not None and fib_setup.direction == "BUY" and fib_setup.end_price > entry + cfg.min_rr_ratio * risk:
            target_candidates.append(fib_setup.end_price)
        for sp in reversed(swings):
            if sp.kind == "HIGH" and sp.price > entry + cfg.min_rr_ratio * risk:
                target_candidates.append(sp.price)
                break

        default_tp1 = entry + max(1.8, cfg.min_rr_ratio) * risk
        if target_candidates:
            valid = [t for t in target_candidates if (t - entry) / risk >= cfg.min_rr_ratio]
            tp1 = min(valid) if valid else default_tp1
            tp1 = min(tp1, entry + cfg.tp1_max_rr * risk)
        else:
            tp1 = min(default_tp1, entry + cfg.tp1_max_rr * risk)

        rr = round((tp1 - entry) / risk, 2)
        if rr < cfg.min_rr_ratio:
            return None, f"R:R insuficiente ({rr:.2f} < {cfg.min_rr_ratio:.1f})"

        tp2 = max(tp1 + 1.0 * risk, entry + 3.2 * risk)
        return (
            TradePlan(
                entry=round(entry, 4),
                stop_loss=round(raw_sl, 4),
                take_profit_1=round(tp1, 4),
                take_profit_2=round(tp2, 4),
                risk_reward=rr,
            ),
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
        return None, f"Entrada extendida (SL a {risk / atr:.1f}x ATR > {cfg.max_sl_atr:.1f}x)"

    obstacles = sorted(
        (z.high for z in sr_zones if z.role == "SUPPORT" and z.high < entry - 0.35 * atr),
        reverse=True,
    )
    nearest_wall = obstacles[0] if obstacles else None
    if nearest_wall is not None:
        room_rr = (entry - nearest_wall) / risk
        if room_rr < cfg.min_rr_ratio:
            return None, f"Soporte muy cerca en {nearest_wall:.2f} (R:R {room_rr:.2f} < {cfg.min_rr_ratio:.1f})"

    target_candidates = []
    if nearest_wall is not None:
        target_candidates.append(nearest_wall + 0.15 * atr)
    if fib_setup is not None and fib_setup.direction == "SELL" and fib_setup.end_price < entry - cfg.min_rr_ratio * risk:
        target_candidates.append(fib_setup.end_price)
    for sp in reversed(swings):
        if sp.kind == "LOW" and sp.price < entry - cfg.min_rr_ratio * risk:
            target_candidates.append(sp.price)
            break

    default_tp1 = entry - max(1.8, cfg.min_rr_ratio) * risk
    if target_candidates:
        valid = [t for t in target_candidates if (entry - t) / risk >= cfg.min_rr_ratio]
        tp1 = max(valid) if valid else default_tp1
        tp1 = max(tp1, entry - cfg.tp1_max_rr * risk)
    else:
        tp1 = max(default_tp1, entry - cfg.tp1_max_rr * risk)

    rr = round((entry - tp1) / risk, 2)
    if rr < cfg.min_rr_ratio:
        return None, f"R:R insuficiente ({rr:.2f} < {cfg.min_rr_ratio:.1f})"

    tp2 = min(tp1 - 1.0 * risk, entry - 3.2 * risk)
    return (
        TradePlan(
            entry=round(entry, 4),
            stop_loss=round(raw_sl, 4),
            take_profit_1=round(tp1, 4),
            take_profit_2=round(tp2, 4),
            risk_reward=rr,
        ),
        None,
    )


def _compute_quality_grade(
    direction: Direction,
    hits: list[ConfluenceHit],
    trend_bias: TrendBias,
    htf_bias: TrendBias,
    confirmation: CandleConfirmation | None,
    plan: TradePlan,
) -> tuple[int, Grade]:
    score = sum(h.weight for h in hits)
    if (direction == "BUY" and htf_bias == "BULLISH") or (direction == "SELL" and htf_bias == "BEARISH"):
        score += 14
    if (direction == "BUY" and trend_bias == "BULLISH") or (direction == "SELL" and trend_bias == "BEARISH"):
        score += 8
    if confirmation is not None:
        score += int(round(confirmation.strength * 14))
    if plan.risk_reward >= 2.2:
        score += 6

    score = max(0, min(100, score))
    if score >= 82:
        return score, "A+"
    if score >= 66:
        return score, "A"
    return score, "B"


def analyze_market(
    symbol: str,
    symbol_name: str,
    timeframe: str,
    candles: list[Candle],
    config: AnalysisConfig | None = None,
    htf_timeframe: str | None = None,
    htf_bias: TrendBias = "NEUTRAL",
) -> tuple[AnalysisSnapshot, ConfluenceSignal | None]:
    """Ejecuta todos los detectores y filtros de seguridad según el perfil del índice."""
    cfg = config or AnalysisConfig()
    if len(candles) < 30:
        raise ValueError(f"Se requieren al menos 30 velas para analizar {symbol} {timeframe}")

    profile = get_symbol_profile(symbol)
    eval_candles = candles[:-1] if (cfg.use_closed_candle and len(candles) >= 35) else candles

    atr = compute_atr(eval_candles, period=cfg.atr_period)
    swings = detect_swings(eval_candles, left=cfg.swing_left, right=cfg.swing_right)
    trend_bias = determine_trend_bias(eval_candles, swings)
    effective_htf_bias = htf_bias if htf_timeframe else trend_bias

    # 1. Soportes y Resistencias (con Flip S↔R)
    sr_zones = detect_sr_zones(
        eval_candles,
        swings,
        atr,
        cluster_atr=cfg.sr_cluster_atr,
        min_touches=cfg.sr_min_touches,
        max_zones=cfg.sr_max_zones,
    )
    sr_buy, sr_sell = check_sr_confluence(eval_candles, sr_zones, atr, touch_atr=cfg.sr_touch_atr)

    # 2. Fibonacci (Descuento/Premium)
    fib_setup, fib_buy, fib_sell = detect_fibonacci(
        eval_candles,
        swings,
        atr,
        min_leg_atr=cfg.fib_min_leg_atr,
        touch_atr=cfg.fib_touch_atr,
        key_levels=cfg.fib_key_levels,
    )

    # 3. Order Blocks institucionales (frescos + FVG)
    order_blocks = detect_order_blocks(
        eval_candles,
        atr,
        min_impulse_atr=cfg.ob_min_impulse_atr,
        lookahead_bars=cfg.ob_lookahead_bars,
        require_fresh=cfg.ob_require_fresh,
    )
    ob_buy, ob_sell = check_ob_confluence(eval_candles, order_blocks, atr, touch_atr=cfg.ob_touch_atr)

    # 4. Fair Value Gaps (5.º pilar institucional)
    fvgs = detect_fvgs(
        eval_candles,
        atr,
        min_size_atr=cfg.fvg_min_size_atr,
        min_body_atr=cfg.fvg_min_body_atr,
        max_per_side=cfg.fvg_max_per_side,
    )
    fvg_buy, fvg_sell = check_fvg_confluence(eval_candles, fvgs, atr, touch_atr=cfg.fvg_touch_atr)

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

    # 6. Confirmación de vela (adaptada a Volatility / Boom / Crash)
    buy_conf, sell_conf = detect_candle_confirmation(eval_candles, atr, profile=profile)

    # Los FVGs se mantienen visibles en el gráfico como referencia visual,
    # pero las confluencias exigen los 4 pilares estructurales sólidos (S/R, Fibo, OB real, Tendencia)
    _ = (fvg_buy, fvg_sell)
    buy_hits: list[ConfluenceHit] = [h for h in (sr_buy, fib_buy, ob_buy, tl_buy) if h is not None]
    sell_hits: list[ConfluenceHit] = [h for h in (sr_sell, fib_sell, ob_sell, tl_sell) if h is not None]
    # Restricción de seguridad Boom & Crash: solo a favor del spike (evita slippage en SL)
    if cfg.boom_crash_with_spike_only:
        if profile == "BOOM":
            sell_hits = []
        elif profile == "CRASH":
            buy_hits = []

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
    )

    # --- Filtro A: Mínimo de confluencias y bloqueo de empates ambiguos ---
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

    # --- Filtro B: Alineación estricta con temporalidad mayor (MTF) ---
    if cfg.require_htf_alignment:
        if chosen_dir == "BUY" and effective_htf_bias == "BEARISH":
            snapshot.rejection_reason = f"Contra tendencia HTF ({htf_timeframe or timeframe} bajista)"
            return snapshot, None
        if chosen_dir == "SELL" and effective_htf_bias == "BULLISH":
            snapshot.rejection_reason = f"Contra tendencia HTF ({htf_timeframe or timeframe} alcista)"
            return snapshot, None

        local_aligned = (chosen_dir == "BUY" and trend_bias == "BULLISH") or (
            chosen_dir == "SELL" and trend_bias == "BEARISH"
        )
        local_opposed = (chosen_dir == "BUY" and trend_bias == "BEARISH") or (
            chosen_dir == "SELL" and trend_bias == "BULLISH"
        )
        if local_opposed and len(chosen_hits) < 3:
            snapshot.rejection_reason = "Contra tendencia local con menos de 3 confluencias"
            return snapshot, None

        if cfg.require_directional_htf_intraday and timeframe in ("M15", "M30"):
            if effective_htf_bias == "NEUTRAL":
                snapshot.rejection_reason = f"En {timeframe} se requiere tendencia HTF clara (actual: lateral)"
                return snapshot, None
        elif effective_htf_bias == "NEUTRAL":
            if len(chosen_hits) < 3 and not local_aligned:
                snapshot.rejection_reason = "HTF lateral sin tendencia local clara (requiere 3+ confluencias)"
                return snapshot, None

    # --- Filtro C: Momentum RSI (evitar agotamiento) ---
    rsi_val = compute_rsi(eval_candles, period=cfg.rsi_period)
    if chosen_dir == "BUY" and rsi_val > cfg.rsi_buy_max:
        snapshot.rejection_reason = f"Compra agotada (RSI {rsi_val:.1f} > {cfg.rsi_buy_max:.0f})"
        return snapshot, None
    if chosen_dir == "SELL" and rsi_val < cfg.rsi_sell_min:
        snapshot.rejection_reason = f"Venta sobrevendida (RSI {rsi_val:.1f} < {cfg.rsi_sell_min:.0f})"
        return snapshot, None

    # --- Filtro D: Vela de confirmación institucional y anti-persecución ---
    if cfg.require_confirmation_candle and chosen_conf is None:
        snapshot.rejection_reason = f"Sin vela institucional de rechazo (Sweep/PinBar/Envolvente) para {chosen_dir}"
        return snapshot, None

    last_bar = eval_candles[-1]
    if last_bar.range > cfg.max_entry_candle_atr * atr:
        snapshot.rejection_reason = f"Vela de entrada sobreextendida ({last_bar.range / atr:.1f}x ATR)"
        return snapshot, None

    # --- Filtro E: Plan de riesgo (SL estructural + espacio libre + R:R mínimo) ---
    trade_plan, plan_err = _build_trade_plan(
        direction=chosen_dir,
        candles=eval_candles,
        atr=atr,
        sr_zones=sr_zones,
        order_blocks=order_blocks,
        fvgs=fvgs,
        fib_setup=fib_setup,
        swings=swings,
        cfg=cfg,
    )
    if trade_plan is None:
        snapshot.rejection_reason = plan_err
        return snapshot, None

    quality_score, grade = _compute_quality_grade(
        direction=chosen_dir,
        hits=chosen_hits,
        trend_bias=trend_bias,
        htf_bias=effective_htf_bias,
        confirmation=chosen_conf,
        plan=trade_plan,
    )
    if quality_score < cfg.min_quality_score:
        snapshot.rejection_reason = f"Calidad insuficiente (Grado {grade}, {quality_score}/{cfg.min_quality_score})"
        return snapshot, None

    last = eval_candles[-1]
    signal = ConfluenceSignal(
        symbol=symbol,
        symbol_name=symbol_name,
        timeframe=timeframe,
        direction=chosen_dir,
        current_price=last.close,
        candle_epoch=last.epoch,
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
    )
    return snapshot, signal
