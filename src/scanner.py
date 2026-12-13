"""Orquestador de escaneo multi-índice y multi-temporalidad (MTF) con estado y exportador PWA."""

from __future__ import annotations

import asyncio
import json
import logging
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from src.analysis.confluence import analyze_market, compute_htf_bias
from src.chart_generator import render_signal_chart
from src.config import BASE_DIR, HTF_MAP, BotConfig, get_symbol_profile
from src.dashboard_exporter import build_tf_radar_item, export_dashboard
from src.deriv_client import DerivClient
from src.models import GRADE_RANK, Candle, ConfluenceSignal, Grade, TrendBias
from src.ntfy_notifier import NtfyNotifier
from src.telegram_notifier import TelegramNotifier

logger = logging.getLogger(__name__)


class MarketScanner:
    """Escanea índices × temporalidades aplicando MTF, anti-duplicados y exportando datos PWA."""

    def __init__(self, config: BotConfig, state_file: Path | None = None) -> None:
        self.config = config
        self.state_file = state_file or (BASE_DIR / "alert_state.json")
        self.notifier = TelegramNotifier(
            bot_token=config.telegram_bot_token,
            chat_id=config.telegram_chat_id,
        )
        self.ntfy = NtfyNotifier(
            topic=config.ntfy_topic,
            server_url=config.ntfy_server_url,
            pwa_url=config.pwa_url,
        )
        self._last_alert_state: dict[str, tuple[datetime, int]] = {}
        self._load_state()

    def _state_key(self, signal: ConfluenceSignal) -> str:
        return f"{signal.symbol}|{signal.timeframe}|{signal.direction}"

    def _load_state(self) -> None:
        if not self.state_file.exists():
            return
        try:
            raw = json.loads(self.state_file.read_text(encoding="utf-8"))
            for key, item in raw.items():
                sent_at = datetime.fromisoformat(item["sent_at"])
                epoch = int(item["candle_epoch"])
                self._last_alert_state[key] = (sent_at, epoch)
            logger.info("Estado previo cargado (%d registros) desde %s", len(self._last_alert_state), self.state_file.name)
        except Exception as exc:  # noqa: BLE001
            logger.warning("No se pudo leer %s, iniciando estado limpio: %s", self.state_file, exc)

    def _save_state(self) -> None:
        try:
            cutoff = datetime.now(tz=timezone.utc) - timedelta(hours=48)
            payload = {
                key: {
                    "sent_at": sent_at.isoformat(),
                    "candle_epoch": epoch,
                }
                for key, (sent_at, epoch) in self._last_alert_state.items()
                if sent_at >= cutoff
            }
            self.state_file.parent.mkdir(parents=True, exist_ok=True)
            self.state_file.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        except Exception as exc:  # noqa: BLE001
            logger.warning("No se pudo guardar estado en %s: %s", self.state_file, exc)

    def _is_duplicate_or_cooldown(self, signal: ConfluenceSignal) -> bool:
        key = self._state_key(signal)
        prev = self._last_alert_state.get(key)
        if prev is None:
            return False
        last_sent, last_epoch = prev
        if signal.candle_epoch == last_epoch:
            return True
        elapsed = datetime.now(tz=timezone.utc) - last_sent
        return elapsed < timedelta(minutes=self.config.cooldown_minutes)

    def _mark_alert_sent(self, signal: ConfluenceSignal) -> None:
        key = self._state_key(signal)
        self._last_alert_state[key] = (datetime.now(tz=timezone.utc), signal.candle_epoch)
        self._save_state()

    async def _handle_signal(
        self,
        signal: ConfluenceSignal,
        send_telegram: bool = True,
        send_ntfy: bool = True,
    ) -> tuple[Path | None, bytes]:
        save_path: Path | None = None
        if self.config.save_charts_locally:
            stamp = datetime.now(tz=timezone.utc).strftime("%Y%m%d_%H%M%S")
            filename = f"{signal.symbol}_{signal.timeframe}_{signal.direction}_{signal.grade}_{stamp}.png"
            save_path = self.config.charts_output_dir / filename

        chart_png = render_signal_chart(signal, save_path=save_path)

        if self._is_duplicate_or_cooldown(signal):
            logger.info(
                "Cooldown/vela ya alertada para %s %s (%s), omitiendo reenvío push.",
                signal.symbol,
                signal.timeframe,
                signal.direction,
            )
            return save_path, chart_png

        if send_telegram:
            await self.notifier.send_signal(signal, chart_png)
        if send_ntfy and self.ntfy.is_configured:
            await self.ntfy.send_signal(signal)
        self._mark_alert_sent(signal)
        return save_path, chart_png

    async def scan_once(self, client: DerivClient) -> list[ConfluenceSignal]:
        """Ejecuta una pasada completa, despacha alertas y actualiza el JSON de la PWA."""
        signals: list[ConfluenceSignal] = []
        exported_signals: list[tuple[ConfluenceSignal, bytes]] = []
        radar_entries: list[dict[str, Any]] = []

        for symbol in self.config.symbols:
            symbol_name = self.config.display_name(symbol)
            profile = get_symbol_profile(symbol)
            needed_tfs: list[str] = list(dict.fromkeys(
                [HTF_MAP.get(tf, "H4") for tf in self.config.timeframes] + self.config.timeframes
            ))
            candles_by_tf: dict[str, list[Candle]] = {}

            for tf in needed_tfs:
                try:
                    candles_by_tf[tf] = await client.get_candles(
                        symbol=symbol,
                        timeframe=tf,
                        count=self.config.analysis.candles_count,
                    )
                    await asyncio.sleep(0.18)
                except Exception as exc:  # noqa: BLE001
                    logger.error("Error obteniendo velas %s %s: %s", symbol, tf, exc)

            htf_biases: dict[str, TrendBias] = {}
            for tf, c_list in candles_by_tf.items():
                if len(c_list) >= 35:
                    htf_biases[tf] = compute_htf_bias(c_list, self.config.analysis)

            tf_items: list[dict[str, Any]] = []
            latest_price: float | None = None

            for tf in self.config.timeframes:
                candles = candles_by_tf.get(tf)
                if not candles or len(candles) < 35:
                    continue

                latest_price = candles[-1].close
                htf_tf = HTF_MAP.get(tf, "H4")
                htf_bias = htf_biases.get(htf_tf, "NEUTRAL")

                try:
                    # Evaluar hasta dashboard_min_grade (ej. C) para que la PWA permita elegir A+/A/B/C;
                    # Telegram solo envía las señales >= telegram_min_grade (por defecto A+)
                    scan_grade: Grade = (
                        self.config.dashboard_min_grade
                        if self.config.export_dashboard
                        else self.config.telegram_min_grade
                    )  # type: ignore[assignment]

                    snapshot, signal = analyze_market(
                        symbol=symbol,
                        symbol_name=symbol_name,
                        timeframe=tf,
                        candles=candles,
                        config=self.config.analysis,
                        htf_timeframe=htf_tf if htf_tf != tf else None,
                        htf_bias=htf_bias,
                        min_grade=scan_grade,
                    )
                    tf_items.append(build_tf_radar_item(snapshot, signal))

                    base_info = (
                        f"{symbol_name:<16} {tf:<3} | Cierre: {snapshot.candles[-1].close:>9.2f} | "
                        f"Local:{snapshot.trend_bias:<7} HTF({htf_tf}):{htf_bias:<7} | "
                        f"BUY:{len(snapshot.buy_hits)} SELL:{len(snapshot.sell_hits)}"
                    )
                    if signal is not None:
                        passes_telegram = (
                            GRADE_RANK[signal.grade] >= GRADE_RANK[self.config.telegram_min_grade]
                        )
                        passes_ntfy = (
                            self.ntfy.is_configured
                            and GRADE_RANK[signal.grade] >= GRADE_RANK[self.config.ntfy_min_grade]
                        )
                        if passes_telegram or passes_ntfy:
                            logger.info(
                                "🔔 ALERTA | %s -> %s Grado %s (%d/100, R:R 1:%.1f)",
                                base_info,
                                signal.direction,
                                signal.grade,
                                signal.quality_score,
                                signal.trade_plan.risk_reward,
                            )
                            saved, chart_png = await self._handle_signal(
                                signal,
                                send_telegram=passes_telegram,
                                send_ntfy=passes_ntfy,
                            )
                            if saved:
                                logger.info("   Gráfico guardado en: %s", saved)
                            signals.append(signal)
                        else:
                            logger.info(
                                "   PWA    | %s -> %s Grado %s (%d/100, R:R 1:%.1f) [solo app web]",
                                base_info,
                                signal.direction,
                                signal.grade,
                                signal.quality_score,
                                signal.trade_plan.risk_reward,
                            )
                            chart_png = render_signal_chart(signal)
                        exported_signals.append((signal, chart_png))
                    elif snapshot.rejection_reason:
                        logger.info("   FILTRO | %s | Descartado: %s", base_info, snapshot.rejection_reason)
                    else:
                        logger.info("   OK     | %s", base_info)

                except Exception as exc:  # noqa: BLE001
                    logger.error("Error analizando %s %s: %s", symbol, tf, exc)

            if tf_items:
                radar_entries.append(
                    {
                        "symbol": symbol,
                        "name": symbol_name,
                        "profile": profile,
                        "price": round(latest_price, 4) if latest_price is not None else None,
                        "h4_bias": htf_biases.get("H4", "NEUTRAL"),
                        "h1_bias": htf_biases.get("H1", "NEUTRAL"),
                        "timeframes": tf_items,
                    }
                )

        if self.config.export_dashboard and radar_entries:
            export_dashboard(
                docs_dir=self.config.docs_dir,
                radar_entries=radar_entries,
                new_signals=exported_signals,
            )

        return signals

    async def run_forever(self) -> None:
        """Bucle principal 24/7."""
        logger.info(
            "Iniciando escáner MTF | Índices: %s | TFs: %s | Mín. confluencias: %d | R:R mín: 1:%.1f | Telegram: %s",
            ", ".join(self.config.symbols),
            ", ".join(self.config.timeframes),
            self.config.analysis.min_confluences,
            self.config.analysis.min_rr_ratio,
            "ACTIVO" if self.config.telegram_enabled else "SOLO LOCAL",
        )

        async with DerivClient(self.config.deriv_ws_url) as client:
            while True:
                started = datetime.now(tz=timezone.utc)
                logger.info("--- Nueva ronda de escaneo (%s) ---", started.strftime("%H:%M:%S UTC"))
                found = await self.scan_once(client)
                logger.info(
                    "Ronda finalizada (%d alertas). Próximo escaneo en %ds...",
                    len(found),
                    self.config.scan_interval_seconds,
                )
                await asyncio.sleep(self.config.scan_interval_seconds)
