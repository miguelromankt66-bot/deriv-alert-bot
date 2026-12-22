"""Generador de gráficos oscuros con confluencias y caja visual SL/TP estilo TradingView."""

from __future__ import annotations

import io
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import Rectangle

from src.analysis.swings import compute_ema
from src.models import ConfluenceSignal


def render_signal_chart(
    signal: ConfluenceSignal,
    visible_bars: int = 85,
    save_path: Path | None = None,
) -> bytes:
    """Renderiza gráfico PNG con velas, S/R, Fibonacci, OB, tendencia y caja SL/TP."""
    snap = signal.snapshot
    candles = snap.candles
    total = len(candles)
    offset = max(0, total - visible_bars)
    view = candles[offset:]
    n = len(view)
    plan = signal.trade_plan

    fig, ax = plt.subplots(figsize=(11.5, 6.6), dpi=140)
    bg_color = "#0d1117"
    panel_color = "#131922"
    grid_color = "#232c3b"
    text_color = "#e6edf3"

    fig.patch.set_facecolor(bg_color)
    ax.set_facecolor(panel_color)

    # Precalcular límites verticales para recortar etiquetas fuera de pantalla
    lows = [c.low for c in view] + [plan.stop_loss, plan.take_profit_1]
    highs = [c.high for c in view] + [plan.stop_loss, plan.take_profit_1]
    price_span = max(highs) - min(lows)
    margin = price_span * 0.10 if price_span > 0 else 1.0
    y_min = min(lows) - margin
    y_max = max(highs) + margin

    # 1. Soportes y Resistencias (solo etiquetas dentro del rango visible)
    for zone in snap.sr_zones:
        if zone.high < y_min or zone.low > y_max:
            continue
        color = "#26a69a" if zone.role == "SUPPORT" else "#ef5350"
        ax.axhspan(zone.low, zone.high, color=color, alpha=0.11, zorder=1)
        prefix = "S" if zone.role == "SUPPORT" else "R"
        flip = " Flip" if zone.is_role_reversal else ""
        if y_min <= zone.mid <= y_max:
            ax.text(
                n + 5.6,
                zone.mid,
                f" {prefix}{flip} ({zone.touches})",
                color=color,
                fontsize=7.5,
                va="center",
                ha="left",
                alpha=0.88,
                clip_on=True,
            )

    # 2. Order Blocks activos
    for ob in snap.order_blocks:
        start_x = max(0, ob.index - offset)
        if start_x >= n:
            continue
        color = "#38bdf8" if ob.direction == "BUY" else "#fb923c"
        rect = Rectangle(
            (start_x, ob.low),
            n - start_x,
            max(ob.high - ob.low, 1e-6),
            facecolor=color,
            edgecolor=color,
            alpha=0.18,
            linewidth=1.0,
            zorder=2,
        )
        ax.add_patch(rect)
        fvg_lbl = " (FVG)" if ob.has_fvg else ""
        label = f"{'OB+' if ob.direction == 'BUY' else 'OB-'}{fvg_lbl}"
        ax.text(
            start_x + 0.4,
            ob.high,
            label,
            color=color,
            fontsize=7.8,
            fontweight="bold",
            va="bottom",
            ha="left",
        )

    # 2b. Fair Value Gaps activos (Ineficiencias)
    for fvg in snap.fvgs:
        start_x = max(0, fvg.index - offset)
        if start_x >= n:
            continue
        color = "#34d399" if fvg.direction == "BUY" else "#f87171"
        rect = Rectangle(
            (start_x, fvg.low),
            n - start_x,
            max(fvg.high - fvg.low, 1e-6),
            facecolor=color,
            edgecolor=color,
            linestyle=":",
            alpha=0.14,
            linewidth=1.0,
            zorder=2,
        )
        ax.add_patch(rect)
        ax.text(
            start_x + 0.4,
            fvg.low,
            "FVG+" if fvg.direction == "BUY" else "FVG-",
            color=color,
            fontsize=7.2,
            va="top",
            ha="left",
            alpha=0.9,
        )

    # 3. Retrocesos de Fibonacci
    if snap.fib_setup is not None:
        fib = snap.fib_setup
        fib_start = max(0, fib.start_index - offset)
        for ratio, price in fib.levels.items():
            is_active = fib.active_ratio == ratio
            lw = 1.6 if is_active else 0.85
            alpha = 0.95 if is_active else 0.42
            color = "#fbbf24" if is_active else "#d97706"
            ax.plot(
                [fib_start, n - 1],
                [price, price],
                linestyle="--",
                color=color,
                linewidth=lw,
                alpha=alpha,
                zorder=3,
            )
            ax.text(
                fib_start + 0.3,
                price,
                f"Fib {ratio * 100:.1f}%",
                color=color,
                fontsize=7.4,
                fontweight="bold" if is_active else "normal",
                va="bottom",
                ha="left",
                alpha=alpha,
            )

    # 4. Líneas de tendencia
    for tl in snap.trendlines:
        x1 = tl.start_index - offset
        y1 = tl.start_price
        if x1 < 0:
            y1 = tl.start_price + tl.slope * (offset - tl.start_index)
            x1 = 0
        color = "#a78bfa" if tl.direction == "BUY" else "#f472b6"
        ax.plot([x1, n - 1], [y1, tl.projected_price], color=color, linewidth=1.8, alpha=0.9, zorder=4)

    # 5. Caja visual de Riesgo / Beneficio (SL y TP1 orientativos)
    box_x = n - 0.5
    box_w = 5.2
    sl_bottom = min(plan.entry, plan.stop_loss)
    sl_height = abs(plan.entry - plan.stop_loss)
    tp_bottom = min(plan.entry, plan.take_profit_1)
    tp_height = abs(plan.take_profit_1 - plan.entry)

    ax.add_patch(
        Rectangle(
            (box_x, sl_bottom),
            box_w,
            sl_height,
            facecolor="#ef5350",
            edgecolor="#ef5350",
            alpha=0.22,
            linewidth=1.0,
            zorder=4,
        )
    )
    ax.add_patch(
        Rectangle(
            (box_x, tp_bottom),
            box_w,
            tp_height,
            facecolor="#26a69a",
            edgecolor="#26a69a",
            alpha=0.22,
            linewidth=1.0,
            zorder=4,
        )
    )
    ax.text(
        box_x + box_w / 2,
        plan.stop_loss,
        f"SL {plan.stop_loss:.2f}",
        color="#fca5a5",
        fontsize=7.3,
        fontweight="bold",
        ha="center",
        va="top" if signal.direction == "BUY" else "bottom",
        zorder=8,
    )
    ax.text(
        box_x + box_w / 2,
        plan.take_profit_1,
        f"TP1 {plan.take_profit_1:.2f} (1:{plan.risk_reward:.1f})",
        color="#86efac",
        fontsize=7.3,
        fontweight="bold",
        ha="center",
        va="bottom" if signal.direction == "BUY" else "top",
        zorder=8,
    )

    # 5b. EMA 21 (cian), EMA 55 (gris suave) y EMA 200 (dorada macro) para ver la tendencia real al instante
    all_closes = [c.close for c in candles]
    if len(all_closes) >= 25:
        ema21_view = compute_ema(all_closes, 21)[offset:]
        ax.plot(range(n), ema21_view, color="#38bdf8", linewidth=1.25, alpha=0.85, zorder=5, label="EMA 21")
    if len(all_closes) >= 55:
        ema55_view = compute_ema(all_closes, 55)[offset:]
        ax.plot(range(n), ema55_view, color="#cbd5e1", linewidth=1.1, linestyle="-", alpha=0.55, zorder=4, label="EMA 55")
    if len(snap.ema200_values) == total:
        ema200_view = snap.ema200_values[offset:]
        if any(y_min <= v <= y_max for v in ema200_view):
            ax.plot(range(n), ema200_view, color="#f59e0b", linewidth=1.2, linestyle="--", alpha=0.65, zorder=3, label="EMA 200")

    # 6. Velas OHLC
    candle_width = 0.62
    for idx, c in enumerate(view):
        color = "#26a69a" if c.is_bullish else "#ef5350"
        ax.plot([idx, idx], [c.low, c.high], color=color, linewidth=1.0, zorder=5)
        body_bottom = min(c.open, c.close)
        body_height = max(abs(c.close - c.open), (c.high - c.low) * 0.05, 1e-6)
        ax.add_patch(
            Rectangle(
                (idx - candle_width / 2, body_bottom),
                candle_width,
                body_height,
                facecolor=color,
                edgecolor=color,
                linewidth=0.8,
                zorder=6,
            )
        )

    # Línea de entrada / cierre
    ax.axhline(plan.entry, color="#f8fafc", linestyle=":", linewidth=1.0, alpha=0.75, zorder=7)

    # Límites verticales incluyendo velas + SL + TP1
    ax.set_ylim(y_min, y_max)
    ax.set_xlim(-1, n + 10.5)

    step = max(1, n // 7)
    tick_indices = list(range(0, n, step))
    tick_labels = [view[i].timestamp.strftime("%d/%m %H:%M") for i in tick_indices]
    ax.set_xticks(tick_indices)
    ax.set_xticklabels(tick_labels, color=text_color, fontsize=8)
    ax.tick_params(axis="y", colors=text_color, labelsize=8.5)
    ax.yaxis.tick_right()
    ax.grid(True, color=grid_color, linestyle="-", linewidth=0.5, alpha=0.6)

    for spine in ax.spines.values():
        spine.set_color(grid_color)

    dir_es = "POSIBLE COMPRA" if signal.direction == "BUY" else "POSIBLE VENTA"
    dir_color = "#26a69a" if signal.direction == "BUY" else "#ef5350"
    confluences_text = "  •  ".join(h.label for h in signal.hits)
    conf_text = f"  |  Vela: {signal.confirmation.pattern}" if signal.confirmation else ""
    htf_text = f"HTF ({signal.htf_timeframe}): {signal.htf_bias}" if signal.htf_timeframe else f"Sesgo: {signal.trend_bias}"
    ts_str = signal.timestamp.strftime("%Y-%m-%d %H:%M UTC")

    fig.suptitle(
        f"{signal.symbol_name} ({signal.timeframe})  |  {dir_es}  |  Grado {signal.grade} ({signal.quality_score}/100)",
        color=dir_color,
        fontsize=12.8,
        fontweight="bold",
        y=0.96,
    )
    ax.set_title(
        f"Entrada: {plan.entry:.2f}  |  R:R 1:{plan.risk_reward:.1f}  |  {htf_text}{conf_text}  |  {ts_str}\n{confluences_text}",
        color=text_color,
        fontsize=8.6,
        pad=10,
    )

    plt.tight_layout(rect=(0.0, 0.0, 1.0, 0.92))

    buf = io.BytesIO()
    fig.savefig(buf, format="png", facecolor=bg_color)
    plt.close(fig)
    png_bytes = buf.getvalue()

    if save_path is not None:
        save_path.parent.mkdir(parents=True, exist_ok=True)
        save_path.write_bytes(png_bytes)

    return png_bytes
