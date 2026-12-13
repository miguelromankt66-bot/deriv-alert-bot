"""Punto de entrada CLI para ejecutar el bot de alertas y auditoría histórica de Deriv."""

from __future__ import annotations

import argparse
import asyncio
import logging
import sys
from pathlib import Path

from src.analysis.backtest import audit_candles
from src.analysis.confluence import analyze_market
from src.chart_generator import render_signal_chart
from src.config import HTF_MAP, AnalysisConfig, BotConfig
from src.deriv_client import DerivClient
from src.models import Candle
from src.ntfy_notifier import NtfyNotifier
from src.scanner import MarketScanner
from src.telegram_notifier import TelegramNotifier, format_signal_caption


def _build_demo_candles() -> list[Candle]:
    """Construye una serie realista con setup Grado A+: Soporte Flip + Fibo OTE + OB+FVG + TL + Pin Bar."""
    base_epoch = 1732000000
    step = 3600  # H1

    waypoints = [
        (0, 102.0),
        (12, 95.0),   # Swing Low 1 (TL)
        (24, 110.2),  # Swing High 1 (nivel S/R ~110.2)
        (36, 101.0),  # Swing Low 2 (TL, pendiente +0.25/vela)
        (46, 110.4),  # Swing High 2 (confirma zona S/R ~110.3)
        (54, 105.5),  # Swing Low 3 sobre TL
        (60, 109.8),  # Base antes del impulso alcista
        (68, 128.0),  # Impulso alcista fuerte (BOS)
        (76, 111.5),  # Retroceso limpio a la zona Dorada (61.8%) + Soporte Flip + OB + TL
    ]

    closes: list[float] = []
    for k in range(len(waypoints) - 1):
        x0, y0 = waypoints[k]
        x1, y1 = waypoints[k + 1]
        span = x1 - x0
        for s in range(span):
            closes.append(y0 + (y1 - y0) * (s / span))
    closes.append(waypoints[-1][1])

    candles: list[Candle] = []
    for i, c_close in enumerate(closes):
        prev = closes[i - 1] if i > 0 else c_close - 0.3
        c_open = prev
        # Vela 60: Order Block alcista limpio seguido de FVG + BOS
        if i == 60:
            c_open = 111.4
            c_close = 109.8
        elif i == 61:
            c_open = 109.9
            c_close = 116.0
        elif i == 62:
            c_open = 116.0
            c_close = 121.5

        high = max(c_open, c_close) + 0.40
        low = min(c_open, c_close) - 0.40

        if i == 62:
            low = 115.2  # Deja Fair Value Gap real sobre high de vela 60 (111.8)

        # Última vela: Pin Bar alcista rechazando exactamente la zona de confluencia (~110.5–111.6)
        if i == len(closes) - 1:
            c_open = 112.2
            c_close = 113.0
            low = 110.2
            high = 113.3

        candles.append(
            Candle(
                epoch=base_epoch + i * step,
                open=round(c_open, 2),
                high=round(high, 2),
                low=round(low, 2),
                close=round(c_close, 2),
            )
        )
    return candles


async def _run_demo(config: BotConfig, send_telegram: bool) -> None:
    candles = _build_demo_candles()
    demo_cfg = AnalysisConfig(**{**config.analysis.__dict__, "use_closed_candle": False})
    snapshot, signal = analyze_market(
        symbol="R_75",
        symbol_name="Volatility 75 (DEMO)",
        timeframe="H1",
        candles=candles,
        config=demo_cfg,
        htf_timeframe="H4",
        htf_bias="BULLISH",
    )
    if signal is None:
        print("No se detectó señal en el modo demo.")
        print(f"Motivo: {snapshot.rejection_reason} | BUY: {snapshot.buy_hits} | SELL: {snapshot.sell_hits}")
        return

    out_path: Path = config.charts_output_dir / "demo_signal.png"
    chart_png = render_signal_chart(signal, save_path=out_path)
    print("\n=== VISTA PREVIA DE ALERTA MEJORADA (DEMO) ===\n")
    print(format_signal_caption(signal))
    print(f"\nGráfico guardado en: {out_path}")

    if send_telegram:
        notifier = TelegramNotifier(config.telegram_bot_token, config.telegram_chat_id)
        sent = await notifier.send_signal(signal, chart_png)
        print("Enviado a Telegram:", "SÍ" if sent else "NO (revisa .env)")


async def _run_audit(config: BotConfig, bars: int) -> None:
    """Evalúa el desempeño histórico del algoritmo sobre velas reales de Deriv."""
    print(f"\n=== AUDITORÍA HISTÓRICA EN DERIV ({bars} velas por temporalidad) ===\n")

    # 1. Descargar todas las velas primero y cerrar el WebSocket antes del cálculo intensivo
    needed_tfs = list(dict.fromkeys([HTF_MAP.get(tf, "H4") for tf in config.timeframes] + config.timeframes))
    all_data: dict[str, dict[str, list[Candle]]] = {}
    async with DerivClient(config.deriv_ws_url) as client:
        for symbol in config.symbols:
            all_data[symbol] = {}
            for tf in needed_tfs:
                try:
                    all_data[symbol][tf] = await client.get_candles(symbol=symbol, timeframe=tf, count=bars)
                    await asyncio.sleep(0.18)
                except Exception as exc:  # noqa: BLE001
                    logging.warning("No se pudo cargar %s %s para auditoría: %s", symbol, tf, exc)

    # 2. Ejecutar la auditoría en CPU ya sin depender del WebSocket
    print(
        f"{'Índice':<16} {'TF':<4} | {'Señales':>7} | {'Win':>4} {'Loss':>4} {'Abier':>5} | "
        f"{'Acierto':>7} | {'Esperanza':>9}"
    )
    print("-" * 78)

    all_trades = []
    for symbol in config.symbols:
        symbol_name = config.display_name(symbol)
        data_map = all_data.get(symbol, {})
        for tf in config.timeframes:
            candles = data_map.get(tf)
            if not candles or len(candles) < 150:
                continue
            htf_tf = HTF_MAP.get(tf, "H4")
            htf_candles = data_map.get(htf_tf) if htf_tf != tf else None

            summary = audit_candles(
                symbol=symbol,
                symbol_name=symbol_name,
                timeframe=tf,
                candles=candles,
                htf_timeframe=htf_tf if htf_tf != tf else None,
                htf_candles=htf_candles,
                cfg=config.analysis,
            )
            all_trades.extend(summary.trades)
            print(
                f"{symbol_name:<16} {tf:<4} | {summary.total_signals:>7} | "
                f"{summary.wins:>4} {summary.losses:>4} {summary.open_trades:>5} | "
                f"{summary.win_rate:>6.1f}% | {summary.expectancy_r:>+8.2f}R"
            )

    print("-" * 78)
    total_w = sum(1 for t in all_trades if t.outcome == "WIN")
    total_l = sum(1 for t in all_trades if t.outcome == "LOSS")
    total_o = sum(1 for t in all_trades if t.outcome == "OPEN")
    closed = total_w + total_l
    wr = (total_w / closed * 100.0) if closed else 0.0
    net_r = sum(t.rr for t in all_trades if t.outcome == "WIN") - total_l
    exp_r = (net_r / closed) if closed else 0.0

    print(
        f"{'TOTAL GLOBAL':<21} | {len(all_trades):>7} | {total_w:>4} {total_l:>4} {total_o:>5} | "
        f"{wr:>6.1f}% | {exp_r:>+8.2f}R  (Neto: {net_r:+.2f}R)"
    )

    for grade in ("A+", "A", "B"):
        gt = [t for t in all_trades if t.grade == grade]
        gw = sum(1 for t in gt if t.outcome == "WIN")
        gl = sum(1 for t in gt if t.outcome == "LOSS")
        gc = gw + gl
        if gt:
            gwr = (gw / gc * 100.0) if gc else 0.0
            gnet = sum(t.rr for t in gt if t.outcome == "WIN") - gl
            print(f"   Grado {grade:<2}: {len(gt):>3} señales | {gw}W / {gl}L ({gwr:.1f}% acierto) | Neto: {gnet:+.2f}R")


async def _main() -> int:
    parser = argparse.ArgumentParser(description="Bot de alertas de confluencias para Deriv (MT5 Sintéticos)")
    parser.add_argument("--once", action="store_true", help="Ejecuta un único escaneo en vivo y termina")
    parser.add_argument("--demo", action="store_true", help="Genera una alerta de ejemplo sin conexión y guarda el gráfico")
    parser.add_argument("--send-demo", action="store_true", help="Con --demo, además envía el ejemplo a tu Telegram")
    parser.add_argument("--test-telegram", action="store_true", help="Envía un mensaje de prueba a tu Telegram")
    parser.add_argument("--test-ntfy", action="store_true", help="Envía una notificación push de prueba a ntfy en tu Android")
    parser.add_argument("--audit", action="store_true", help="Audita la precisión del algoritmo sobre historial real de Deriv")
    parser.add_argument("--audit-bars", type=int, default=450, help="Cantidad de velas por temporalidad para --audit (default: 450)")
    parser.add_argument("--min-confluences", type=int, default=None, help="Sobrescribe el mínimo de confluencias (ej. 2 o 3)")
    args = parser.parse_args()

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s | %(levelname)-7s | %(message)s",
        datefmt="%H:%M:%S",
    )

    config = BotConfig.from_env()
    if args.min_confluences is not None:
        config.analysis.min_confluences = args.min_confluences

    if args.test_telegram:
        notifier = TelegramNotifier(config.telegram_bot_token, config.telegram_chat_id)
        await notifier.send_test_message()
        print("✅ Mensaje de prueba enviado correctamente a Telegram.")
        return 0

    if args.test_ntfy:
        ntfy = NtfyNotifier(config.ntfy_topic, config.ntfy_server_url, config.pwa_url)
        await ntfy.send_test_message()
        print("✅ Notificación push enviada correctamente a ntfy.")
        return 0

    if args.demo:
        await _run_demo(config, send_telegram=args.send_demo)
        return 0

    if args.audit:
        await _run_audit(config, bars=args.audit_bars)
        return 0

    scanner = MarketScanner(config)
    if args.once:
        async with DerivClient(config.deriv_ws_url) as client:
            signals = await scanner.scan_once(client)
        print(f"\nEscaneo finalizado. Alertas aprobadas: {len(signals)}")
        return 0

    await scanner.run_forever()
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(asyncio.run(_main()))
    except KeyboardInterrupt:
        print("\nEscáner detenido por el usuario.")
        sys.exit(0)
