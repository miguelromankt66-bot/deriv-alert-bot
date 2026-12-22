"""Exportador de datos JSON y gráficos optimizados para la Web App Móvil (PWA en GitHub Pages)."""

from __future__ import annotations

import json
import logging
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from src.models import AnalysisSnapshot, ConfluenceSignal

logger = logging.getLogger(__name__)

MAX_STORED_ALERTS = 60


def make_alert_id(signal: ConfluenceSignal) -> str:
    return f"{signal.symbol}_{signal.timeframe}_{signal.direction}_{signal.candle_epoch}"


def _classify_tf_status(snapshot: AnalysisSnapshot, signal: ConfluenceSignal | None) -> str:
    """Clasifica el estado de una temporalidad para el Radar visual."""
    if signal is not None:
        return "SIGNAL" if signal.grade in ("A+", "A") else "WARMING"
    best_hits = max(len(snapshot.buy_hits), len(snapshot.sell_hits))
    reason = (snapshot.rejection_reason or "").lower()
    if best_hits >= 2 and ("rechazo" in reason or "confirmación" in reason):
        return "WARMING"
    if best_hits >= 2:
        return "FILTERED"
    if best_hits == 1:
        return "WATCH"
    return "NEUTRAL"


def serialize_signal(signal: ConfluenceSignal, chart_rel_path: str | None) -> dict[str, Any]:
    plan = signal.trade_plan
    risk = abs(plan.entry - plan.stop_loss)
    breakeven_1r = round(plan.entry + risk if signal.direction == "BUY" else plan.entry - risk, 4)
    return {
        "id": make_alert_id(signal),
        "symbol": signal.symbol,
        "symbol_name": signal.symbol_name,
        "profile": signal.profile,
        "timeframe": signal.timeframe,
        "direction": signal.direction,
        "grade": signal.grade,
        "quality_score": signal.quality_score,
        "price": round(signal.current_price, 4),
        "candle_epoch": signal.candle_epoch,
        "timestamp_utc": signal.timestamp.isoformat(),
        "detected_at_utc": datetime.now(tz=timezone.utc).isoformat(),
        "trend_bias": signal.trend_bias,
        "htf_timeframe": signal.htf_timeframe,
        "htf_bias": signal.htf_bias,
        "confluences": [
            {"category": h.category, "label": h.label, "detail": h.detail}
            for h in signal.hits
        ],
        "confirmation": signal.confirmation.pattern if signal.confirmation else None,
        "risk_notes": list(signal.risk_notes),
        "entry": plan.entry,
        "stop_loss": plan.stop_loss,
        "take_profit_1": plan.take_profit_1,
        "take_profit_2": plan.take_profit_2,
        "breakeven_1r": breakeven_1r,
        "risk_reward": plan.risk_reward,
        "chart_path": chart_rel_path,
    }


def export_dashboard(
    docs_dir: Path,
    radar_entries: list[dict[str, Any]],
    new_signals: list[tuple[ConfluenceSignal, bytes]],
    scan_interval_minutes: int = 15,
) -> Path:
    """Actualiza docs/data/dashboard.json y guarda gráficos PNG en docs/charts/."""
    data_dir = docs_dir / "data"
    charts_dir = docs_dir / "charts"
    data_dir.mkdir(parents=True, exist_ok=True)
    charts_dir.mkdir(parents=True, exist_ok=True)

    json_path = data_dir / "dashboard.json"

    # Cargar historial previo de alertas para conservarlo entre corridas
    existing_alerts: list[dict[str, Any]] = []
    if json_path.exists():
        try:
            prev_payload = json.loads(json_path.read_text(encoding="utf-8"))
            existing_alerts = list(prev_payload.get("alerts", []))
        except Exception as exc:  # noqa: BLE001
            logger.warning("No se pudo leer dashboard.json previo: %s", exc)

    existing_by_id = {a["id"]: a for a in existing_alerts if "id" in a}

    # Guardar gráficos de alertas nuevas e insertarlas al inicio
    for signal, chart_png in new_signals:
        alert_id = make_alert_id(signal)
        chart_filename = f"{alert_id}.png"
        chart_file = charts_dir / chart_filename
        chart_file.write_bytes(chart_png)
        existing_by_id[alert_id] = serialize_signal(signal, f"charts/{chart_filename}")

    # Ordenar alertas por timestamp descendente y limitar historial
    merged_alerts = sorted(
        existing_by_id.values(),
        key=lambda a: (int(a.get("candle_epoch", 0)), a.get("detected_at_utc", "")),
        reverse=True,
    )[:MAX_STORED_ALERTS]

    # Limpiar imágenes huérfanas para mantener ligero el repositorio en GitHub
    kept_charts = {
        Path(a["chart_path"]).name
        for a in merged_alerts
        if a.get("chart_path")
    }
    for png_file in charts_dir.glob("*.png"):
        if png_file.name not in kept_charts:
            try:
                png_file.unlink()
            except OSError:
                pass

    warming_count = sum(
        1
        for item in radar_entries
        if any(tf["status"] == "WARMING" for tf in item.get("timeframes", []))
    )
    active_signals_count = sum(
        1
        for item in radar_entries
        if any(tf["status"] == "SIGNAL" for tf in item.get("timeframes", []))
    )

    grade_counts = {
        g: sum(1 for a in merged_alerts if a.get("grade") == g)
        for g in ("A+", "A", "B", "C")
    }

    payload = {
        "app_name": "Astrotrading",
        "model_version": "v6 (TP1 1:1.4 + Impulso M15)",
        "updated_at_utc": datetime.now(tz=timezone.utc).isoformat(),
        "scan_interval_minutes": scan_interval_minutes,
        "summary": {
            "total_symbols": len(radar_entries),
            "warming_symbols": warming_count,
            "active_signals": active_signals_count,
            "stored_alerts": len(merged_alerts),
            "grade_counts": grade_counts,
        },
        "radar": radar_entries,
        "alerts": merged_alerts,
    }

    json_path.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
    logger.info(
        "Dashboard PWA actualizado: %s (%d índices, %d calentando, %d alertas guardadas)",
        json_path,
        len(radar_entries),
        warming_count,
        len(merged_alerts),
    )
    return json_path


def build_tf_radar_item(
    snapshot: AnalysisSnapshot,
    signal: ConfluenceSignal | None,
) -> dict[str, Any]:
    """Construye el resumen compacto de una temporalidad para una tarjeta del Radar."""
    status = _classify_tf_status(snapshot, signal)
    buy_n = len(snapshot.buy_hits)
    sell_n = len(snapshot.sell_hits)

    if buy_n > sell_n:
        dominant_dir = "BUY"
        hits_list = [h.label for h in snapshot.buy_hits]
    elif sell_n > buy_n:
        dominant_dir = "SELL"
        hits_list = [h.label for h in snapshot.sell_hits]
    else:
        dominant_dir = "NEUTRAL"
        hits_list = [h.label for h in (snapshot.buy_hits or snapshot.sell_hits)]

    return {
        "timeframe": snapshot.timeframe,
        "status": status,
        "close": round(snapshot.candles[-1].close, 4),
        "candle_epoch": snapshot.candles[-1].epoch,
        "local_bias": snapshot.trend_bias,
        "htf_timeframe": snapshot.htf_timeframe,
        "htf_bias": snapshot.htf_bias,
        "buy_hits": buy_n,
        "sell_hits": sell_n,
        "dominant_dir": dominant_dir,
        "hits_labels": hits_list,
        "rejection_reason": snapshot.rejection_reason,
        "signal_id": make_alert_id(signal) if signal is not None else None,
        "grade": signal.grade if signal is not None else None,
        "quality_score": signal.quality_score if signal is not None else None,
    }
