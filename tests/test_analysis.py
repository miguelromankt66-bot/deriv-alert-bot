"""Pruebas unitarias para el motor de alta probabilidad, filtros de seguridad y gráficos."""

from __future__ import annotations

from src.analysis.backtest import audit_candles
from src.analysis.confirmation import detect_candle_confirmation
from src.analysis.confluence import analyze_market
from src.analysis.fibonacci import detect_fibonacci
from src.analysis.order_blocks import check_ob_confluence, detect_order_blocks
from src.analysis.support_resistance import check_sr_confluence, detect_sr_zones
from src.analysis.swings import compute_atr, determine_trend_bias, detect_swings
from src.analysis.trendlines import check_trendline_confluence, detect_trendlines
from src.chart_generator import render_signal_chart
from src.config import AnalysisConfig
from src.models import Candle
from src.telegram_notifier import format_signal_caption


def _candles_from_waypoints(waypoints: list[tuple[int, float]], wick: float = 0.45) -> list[Candle]:
    closes: list[float] = []
    for k in range(len(waypoints) - 1):
        x0, y0 = waypoints[k]
        x1, y1 = waypoints[k + 1]
        span = x1 - x0
        for s in range(span):
            closes.append(y0 + (y1 - y0) * (s / span))
    closes.append(waypoints[-1][1])

    result: list[Candle] = []
    for i, c_close in enumerate(closes):
        c_open = closes[i - 1] if i > 0 else c_close - 0.2
        result.append(
            Candle(
                epoch=1732000000 + i * 3600,
                open=round(c_open, 4),
                high=round(max(c_open, c_close) + wick, 4),
                low=round(min(c_open, c_close) - wick, 4),
                close=round(c_close, 4),
            )
        )
    return result


def _build_high_quality_bullish_setup() -> list[Candle]:
    candles = _candles_from_waypoints(
        [
            (0, 102.0),
            (12, 95.0),
            (24, 110.2),
            (36, 101.0),
            (46, 110.4),
            (54, 105.5),
            (60, 109.8),
            (68, 128.0),
            (76, 111.5),
        ],
        wick=0.40,
    )
    candles[60] = Candle(epoch=candles[60].epoch, open=111.4, high=111.8, low=109.4, close=109.8)
    candles[61] = Candle(epoch=candles[61].epoch, open=109.9, high=116.4, low=109.7, close=116.0)
    candles[62] = Candle(epoch=candles[62].epoch, open=116.0, high=122.0, low=115.2, close=121.5)
    # Última vela: Pin Bar alcista fuerte
    candles[-1] = Candle(epoch=candles[-1].epoch, open=112.2, high=113.3, low=110.2, close=113.0)
    return candles


def test_swings_and_bullish_bias() -> None:
    candles = _candles_from_waypoints(
        [(0, 100), (8, 95), (18, 105), (28, 98), (38, 110), (48, 103), (58, 116)]
    )
    swings = detect_swings(candles, left=4, right=4)
    assert any(s.kind == "HIGH" for s in swings)
    assert any(s.kind == "LOW" for s in swings)
    assert determine_trend_bias(candles, swings) == "BULLISH"
    assert compute_atr(candles) > 0


def test_support_role_reversal_detection() -> None:
    candles = _candles_from_waypoints(
        [(0, 102), (10, 110.0), (20, 102.0), (30, 110.2), (38, 105.0), (48, 120.0), (56, 110.6)]
    )
    atr = compute_atr(candles)
    swings = detect_swings(candles, left=4, right=4)
    zones = detect_sr_zones(candles, swings, atr, min_touches=2)
    assert any(z.role == "SUPPORT" and z.is_role_reversal for z in zones)
    buy_hit, _ = check_sr_confluence(candles, zones, atr, touch_atr=0.5)
    assert buy_hit is not None
    assert "Flip" in buy_hit.label


def test_fibonacci_ignores_shallow_382_and_hits_618() -> None:
    # Impulso 100 -> 120; retroceso exacto al 61.8% = 107.64
    candles = _candles_from_waypoints([(0, 105), (10, 100.0), (24, 120.0), (34, 107.64)])
    atr = compute_atr(candles)
    swings = detect_swings(candles, left=4, right=4)
    setup, buy_hit, sell_hit = detect_fibonacci(candles, swings, atr, min_leg_atr=2.0)
    assert setup is not None
    assert setup.direction == "BUY"
    assert buy_hit is not None
    assert sell_hit is None
    assert setup.active_ratio == 0.618


def test_order_block_with_fvg_and_freshness() -> None:
    candles = _candles_from_waypoints(
        [(0, 104), (12, 102), (20, 105), (28, 103), (32, 103.5), (42, 122), (52, 104.2)]
    )
    candles[32] = Candle(epoch=candles[32].epoch, open=105.0, high=105.2, low=102.8, close=103.0)
    candles[33] = Candle(epoch=candles[33].epoch, open=103.0, high=110.0, low=102.9, close=109.5)
    candles[34] = Candle(epoch=candles[34].epoch, open=109.5, high=116.5, low=108.0, close=116.0)
    candles[35] = Candle(epoch=candles[35].epoch, open=116.0, high=121.0, low=115.5, close=120.5)

    atr = compute_atr(candles)
    obs = detect_order_blocks(candles, atr, min_impulse_atr=1.5)
    bull_obs = [ob for ob in obs if ob.direction == "BUY"]
    assert len(bull_obs) >= 1
    assert bull_obs[-1].has_fvg is True
    buy_hit, _ = check_ob_confluence(candles, obs, atr, touch_atr=0.5)
    assert buy_hit is not None
    assert "FVG" in buy_hit.label


def test_candle_confirmation_pinbar_sweep_and_no_falling_knife() -> None:
    candles = _candles_from_waypoints([(0, 110), (15, 100)])
    atr = compute_atr(candles)

    # Vela roja cayendo fuerte: NO debe confirmar BUY
    falling = candles[:-1] + [Candle(epoch=candles[-1].epoch, open=101.5, high=101.6, low=98.0, close=98.1)]
    buy_conf, _ = detect_candle_confirmation(falling, atr)
    assert buy_conf is None

    # Pin Bar / Sweep alcista claro: SÍ debe confirmar BUY
    pinbar = candles[:-1] + [Candle(epoch=candles[-1].epoch, open=100.5, high=101.2, low=97.8, close=101.0)]
    buy_conf2, _ = detect_candle_confirmation(pinbar, atr)
    assert buy_conf2 is not None
    assert "Sweep" in buy_conf2.pattern or "Pin Bar" in buy_conf2.pattern


def test_trendline_detection_and_touch() -> None:
    candles = _candles_from_waypoints(
        [(0, 106), (10, 100.0), (20, 112.0), (30, 110.0), (40, 124.0), (50, 120.1)]
    )
    atr = compute_atr(candles)
    swings = detect_swings(candles, left=4, right=4)
    lines = detect_trendlines(candles, swings, atr, min_bars_apart=10)
    assert any(tl.direction == "BUY" for tl in lines)
    buy_hit, _ = check_trendline_confluence(candles, lines, atr, touch_atr=0.6)
    assert buy_hit is not None


def test_htf_filter_blocks_counter_trend_and_approves_aligned(tmp_path) -> None:
    candles = _build_high_quality_bullish_setup()
    cfg = AnalysisConfig(use_closed_candle=False, min_confluences=2)

    # 1. Contra tendencia HTF bajista -> debe BLOQUEAR
    snap_blocked, sig_blocked = analyze_market(
        symbol="R_75",
        symbol_name="Volatility 75",
        timeframe="H1",
        candles=candles,
        config=cfg,
        htf_timeframe="H4",
        htf_bias="BEARISH",
    )
    assert sig_blocked is None
    assert snap_blocked.rejection_reason is not None
    assert "HTF" in snap_blocked.rejection_reason

    # 2. Alineado con HTF alcista -> debe APROBAR con Grado A/A+ y buen R:R
    _, signal = analyze_market(
        symbol="R_75",
        symbol_name="Volatility 75",
        timeframe="H1",
        candles=candles,
        config=cfg,
        htf_timeframe="H4",
        htf_bias="BULLISH",
    )
    assert signal is not None
    assert signal.direction == "BUY"
    assert signal.grade in ("A+", "A")
    assert signal.trade_plan.risk_reward >= min(cfg.min_rr_ratio, cfg.tp1_max_rr) - 0.05
    assert signal.confirmation is not None

    caption = format_signal_caption(signal)
    assert "Grado" in caption
    assert "Invalidación (SL)" in caption

    out_png = tmp_path / "upgraded_chart.png"
    png_bytes = render_signal_chart(signal, save_path=out_png)
    assert len(png_bytes) > 8000
    assert out_png.exists()


def test_no_confirmation_candle_blocks_entry() -> None:
    candles = _build_high_quality_bullish_setup()
    # Reemplazar el Pin Bar por una vela bajista cayendo sin rechazo
    candles[-1] = Candle(epoch=candles[-1].epoch, open=113.5, high=113.7, low=110.4, close=110.5)
    cfg = AnalysisConfig(use_closed_candle=False, require_confirmation_candle=True)

    snap, sig = analyze_market(
        symbol="R_75",
        symbol_name="Volatility 75",
        timeframe="H1",
        candles=candles,
        config=cfg,
        htf_timeframe="H4",
        htf_bias="BULLISH",
    )
    assert sig is None
    assert snap.rejection_reason is not None
    assert "rechazo" in snap.rejection_reason.lower()


def test_audit_backtest_runs_without_lookahead() -> None:
    candles = _candles_from_waypoints(
        [
            (0, 100), (20, 112), (40, 104), (60, 118), (80, 109),
            (100, 126), (120, 116), (140, 134), (160, 122), (180, 140),
        ]
    )
    summary = audit_candles("R_75", "Volatility 75", "H1", candles, window_size=80)
    assert summary.total_signals >= 0
    assert summary.wins + summary.losses + summary.open_trades == summary.total_signals


def test_scanner_persists_alert_state_across_restarts(tmp_path) -> None:
    from src.config import BotConfig
    from src.scanner import MarketScanner

    candles = _build_high_quality_bullish_setup()
    cfg = AnalysisConfig(use_closed_candle=False, min_confluences=2)
    _, signal = analyze_market(
        symbol="R_75",
        symbol_name="Volatility 75",
        timeframe="H1",
        candles=candles,
        config=cfg,
        htf_timeframe="H4",
        htf_bias="BULLISH",
    )
    assert signal is not None

    state_file = tmp_path / "alert_state.json"
    bot_cfg = BotConfig(cooldown_minutes=60)

    scanner1 = MarketScanner(bot_cfg, state_file=state_file)
    assert scanner1._is_duplicate_or_cooldown(signal) is False
    scanner1._mark_alert_sent(signal)
    assert state_file.exists()

    # Simular un reinicio (como una nueva ejecución en GitHub Actions)
    scanner2 = MarketScanner(bot_cfg, state_file=state_file)
    assert scanner2._is_duplicate_or_cooldown(signal) is True


def test_fvg_detection_and_boom_crash_spike_safety() -> None:
    from src.analysis.fvg import check_fvg_confluence, detect_fvgs

    candles = _build_high_quality_bullish_setup()
    atr = compute_atr(candles)
    fvgs = detect_fvgs(candles, atr, min_size_atr=0.2, min_body_atr=0.5)
    assert any(g.direction == "BUY" for g in fvgs)
    fvg_buy, _ = check_fvg_confluence(candles, fvgs, atr, touch_atr=0.4)
    assert fvg_buy is not None

    # En BOOM solo debe permitir BUY; en CRASH el mismo setup alcista debe ser bloqueado (solo SELL)
    cfg = AnalysisConfig(use_closed_candle=False, boom_crash_with_spike_only=True)
    _, boom_sig = analyze_market(
        symbol="BOOM1000",
        symbol_name="Boom 1000",
        timeframe="H1",
        candles=candles,
        config=cfg,
        htf_timeframe="H4",
        htf_bias="BULLISH",
    )
    assert boom_sig is not None
    assert boom_sig.direction == "BUY"
    assert boom_sig.profile == "BOOM"

    _, crash_sig = analyze_market(
        symbol="CRASH1000",
        symbol_name="Crash 1000",
        timeframe="H1",
        candles=candles,
        config=cfg,
        htf_timeframe="H4",
        htf_bias="BULLISH",
    )
    assert crash_sig is None


def test_dashboard_exporter_generates_json_and_chart(tmp_path) -> None:
    import json
    from src.dashboard_exporter import build_tf_radar_item, export_dashboard

    candles = _build_high_quality_bullish_setup()
    cfg = AnalysisConfig(use_closed_candle=False, min_confluences=2)
    snapshot, signal = analyze_market(
        symbol="BOOM500",
        symbol_name="Boom 500",
        timeframe="H1",
        candles=candles,
        config=cfg,
        htf_timeframe="H4",
        htf_bias="BULLISH",
    )
    assert signal is not None

    chart_png = render_signal_chart(signal)
    tf_item = build_tf_radar_item(snapshot, signal)
    assert tf_item["status"] == "SIGNAL"

    radar = [
        {
            "symbol": "BOOM500",
            "name": "Boom 500",
            "profile": "BOOM",
            "price": signal.current_price,
            "h4_bias": "BULLISH",
            "h1_bias": "BULLISH",
            "timeframes": [tf_item],
        }
    ]
    json_path = export_dashboard(tmp_path, radar, [(signal, chart_png)])
    assert json_path.exists()
    data = json.loads(json_path.read_text(encoding="utf-8"))
    assert data["summary"]["total_symbols"] == 1
    assert len(data["alerts"]) == 1
    assert (tmp_path / data["alerts"][0]["chart_path"]).exists()


def test_multigrade_tiers_allow_c_while_blocking_aplus() -> None:
    candles = _build_high_quality_bullish_setup()
    cfg = AnalysisConfig(use_closed_candle=False, min_confluences=2)

    # Contra HTF bajista: estrictamente bloqueado en A+, pero visible como Grado C agresivo en la PWA
    _, sig_strict = analyze_market(
        symbol="R_75",
        symbol_name="Volatility 75",
        timeframe="M15",
        candles=candles,
        config=cfg,
        htf_timeframe="H1",
        htf_bias="BEARISH",
        min_grade="A+",
    )
    assert sig_strict is None

    _, sig_aggressive = analyze_market(
        symbol="R_75",
        symbol_name="Volatility 75",
        timeframe="M15",
        candles=candles,
        config=cfg,
        htf_timeframe="H1",
        htf_bias="BEARISH",
        min_grade="C",
    )
    assert sig_aggressive is not None
    assert sig_aggressive.grade == "C"
    assert sig_aggressive.quality_score <= 53
    assert len(sig_aggressive.risk_notes) >= 1


def test_ntfy_payload_headers_are_ascii_and_include_click_url() -> None:
    from src.ntfy_notifier import format_ntfy_payload

    candles = _build_high_quality_bullish_setup()
    cfg = AnalysisConfig(use_closed_candle=False, min_confluences=2)
    _, signal = analyze_market(
        symbol="BOOM500",
        symbol_name="Boom 500",
        timeframe="H1",
        candles=candles,
        config=cfg,
        htf_timeframe="H4",
        htf_bias="BULLISH",
    )
    assert signal is not None
    headers, body = format_ntfy_payload(signal, pwa_url="https://example.com/app/")
    assert headers["Priority"] == "high"
    assert headers["Click"] == "https://example.com/app/"
    assert headers["Title"].isascii()
    assert "Boom 500" in headers["Title"]
    assert "Entrada:" in body


def test_short_term_bearish_regime_blocks_countertrend_buy() -> None:
    # Simula un rally grande seguido de 14 velas cayendo (como el caso Boom 500 M30)
    candles = _candles_from_waypoints(
        [(0, 100), (15, 118), (25, 112), (40, 132), (48, 127), (54, 129), (66, 119.5)],
        wick=0.35,
    )
    # Pin bar alcista aislado en plena caída debajo de EMA 21 cayendo
    candles[-1] = Candle(epoch=candles[-1].epoch, open=120.0, high=120.6, low=117.6, close=120.4)
    from src.analysis.swings import detect_short_term_regime

    swings = detect_swings(candles, left=4, right=4)
    regime, reason = detect_short_term_regime(candles, swings)
    assert regime == "BEARISH"
    assert reason is not None

    cfg = AnalysisConfig(use_closed_candle=False, min_confluences=2)
    snap, sig = analyze_market(
        symbol="BOOM500",
        symbol_name="Boom 500",
        timeframe="M30",
        candles=candles,
        config=cfg,
        htf_timeframe="H4",
        htf_bias="BULLISH",
        min_grade="A+",
    )
    assert sig is None


def test_step_index_symbol_parsing_preserves_deriv_case_and_profile() -> None:
    from src.config import DEFAULT_SYMBOLS, _parse_symbols_csv, get_symbol_profile

    assert len(DEFAULT_SYMBOLS) == 23
    for expected in ("stpRNG2", "stpRNG5", "BOOM900", "CRASH600", "CRASH900"):
        assert expected in DEFAULT_SYMBOLS

    parsed = _parse_symbols_csv("STPRNG2, stpRNG5, crash600, BOOM900", [])
    assert parsed == ["stpRNG2", "stpRNG5", "CRASH600", "BOOM900"]
    assert get_symbol_profile("stpRNG2") == "STEP"
    assert get_symbol_profile("stpRNG5") == "STEP"
    assert get_symbol_profile("CRASH600") == "CRASH"
    assert get_symbol_profile("BOOM900") == "BOOM"


def test_v6_tp1_calibrated_and_atr_ratio_detects_sleeping_market() -> None:
    from src.analysis.swings import compute_atr_ratio

    # 1) TP1 calibrado v6 = 1:1.4 en setup alcista limpio
    candles = _build_high_quality_bullish_setup()
    cfg = AnalysisConfig(use_closed_candle=False, min_confluences=2)
    _, sig = analyze_market(
        symbol="R_75",
        symbol_name="Volatility 75",
        timeframe="H1",
        candles=candles,
        config=cfg,
        htf_timeframe="H4",
        htf_bias="BULLISH",
    )
    assert sig is not None
    assert sig.grade == "A+"
    assert abs(sig.trade_plan.risk_reward - 1.4) <= 0.05

    # 2) compute_atr_ratio detecta compresión de volatilidad (< 0.85)
    base_epoch = 1700000000
    bars: list[Candle] = []
    for i in range(45):
        span = 4.0 if i < 30 else 0.6  # últimos 15 bares dormidos
        bars.append(Candle(epoch=base_epoch + i * 900, open=100.0, high=100.0 + span, low=100.0 - span, close=100.0))
    ratio = compute_atr_ratio(bars, period=14, avg_window=20)
    assert ratio < 0.85


def test_v6_m15_impulse_allows_neutral_htf_when_local_and_ema200_align() -> None:
    # Construye 140 velas alcistas suaves terminando en el mismo setup de alta calidad
    prefix = _candles_from_waypoints([(0, 80), (40, 92), (70, 99)], wick=0.4)
    setup = _build_high_quality_bullish_setup()
    # Ajustar epochs continuos
    last_ep = prefix[-1].epoch
    shifted = [
        Candle(epoch=last_ep + (i + 1) * 900, open=c.open, high=c.high, low=c.low, close=c.close)
        for i, c in enumerate(setup)
    ]
    full = prefix + shifted

    cfg = AnalysisConfig(use_closed_candle=False, min_confluences=2)
    _, sig = analyze_market(
        symbol="R_75",
        symbol_name="Volatility 75",
        timeframe="M15",
        candles=full,
        config=cfg,
        htf_timeframe="H1",
        htf_bias="NEUTRAL",
        min_grade="A+",
    )
    assert sig is not None
    assert sig.grade == "A+"
    assert abs(sig.trade_plan.risk_reward - 1.4) <= 0.05


def test_scanner_min_grade_c_preserves_aplus_grade_and_tp1_14() -> None:
    """Regresión crítica: scanner.py llama analyze_market(..., min_grade='C') y NO debe degradar setups A+."""
    candles = _build_high_quality_bullish_setup()
    cfg = AnalysisConfig(use_closed_candle=False, min_confluences=2)

    _, sig_strict = analyze_market(
        symbol="R_75",
        symbol_name="Volatility 75",
        timeframe="H1",
        candles=candles,
        config=cfg,
        htf_timeframe="H4",
        htf_bias="BULLISH",
        min_grade="A+",
    )
    _, sig_dashboard = analyze_market(
        symbol="R_75",
        symbol_name="Volatility 75",
        timeframe="H1",
        candles=candles,
        config=cfg,
        htf_timeframe="H4",
        htf_bias="BULLISH",
        min_grade="C",
    )
    assert sig_strict is not None and sig_dashboard is not None
    assert sig_dashboard.grade == "A+"
    assert sig_dashboard.quality_score == sig_strict.quality_score
    assert abs(sig_dashboard.trade_plan.risk_reward - 1.4) <= 0.05
    assert sig_dashboard.risk_notes == []
