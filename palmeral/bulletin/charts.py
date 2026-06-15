"""
palmeral.bulletin.charts
========================
Matplotlib chart rendering for the monthly bulletin.

All public functions write a PNG to *output_path* and return the path (or None
on failure so the caller can skip the figure without crashing).
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

# ── Shared style constants ────────────────────────────────────────────────────

_CODE_COLORS: dict[str, str] = {
    "IVP": "#0d9488",   # teal
    "IEH": "#2563eb",   # blue
    "IET": "#dc2626",   # red
    "IEP": "#15803d",   # dark green
}
_CODE_LABELS: dict[str, str] = {
    "IVP": "IVP — Vitalidad",
    "IEH": "IEH — Estrés hídrico",
    "IET": "IET — Estrés térmico",
    "IEP": "IEP — Estado general",
}
_STATUS_COLORS: dict[str, str] = {
    "good":    "#16a34a",
    "watch":   "#ca8a04",
    "concern": "#ea580c",
    "critical":"#dc2626",
}
_STATUS_LABELS: dict[str, str] = {
    "good":    "Buen estado (≥ 0,70)",
    "watch":   "Vigilancia (0,50–0,70)",
    "concern": "Preocupación (0,30–0,50)",
    "critical":"Crítico (< 0,30)",
}


def _apply_style(ax: Any) -> None:
    """Apply a clean, muted grid style to a matplotlib Axes."""
    ax.set_facecolor("#fafafa")
    ax.grid(axis="y", color="#e5e7eb", linewidth=0.7, zorder=0)
    ax.grid(axis="x", color="#f3f4f6", linewidth=0.5, zorder=0)
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)
    ax.spines["left"].set_color("#d1d5db")
    ax.spines["bottom"].set_color("#d1d5db")
    ax.tick_params(colors="#4b5563", labelsize=8)


def plot_trend_chart(
    trend_data: dict[str, list[tuple[str, float]]],
    current_period: str,
    output_path: Path,
) -> Path | None:
    """
    2×2 subplot grid of mean indicator values over all available periods.

    Parameters
    ----------
    trend_data : dict
        ``{code: [(period, mean_value), ...]}`` – sorted by period ascending.
    current_period : str
        The period highlighted with a vertical reference line (YYYY-MM).
    output_path : Path
        Where to write the PNG.

    Returns the path on success, None on any error.
    """
    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        import matplotlib.dates as mdates
        from datetime import datetime
    except ImportError:
        logger.warning("matplotlib not available – skipping trend chart")
        return None

    codes = ["IEP", "IVP", "IEH", "IET"]
    fig, axes = plt.subplots(2, 2, figsize=(12, 7))
    axes_flat = axes.flatten()

    # Direction labels: IEH and IET are "higher = worse"
    _direction: dict[str, str] = {
        "IEP": "↑ mejor estado",
        "IVP": "↑ más vitalidad",
        "IEH": "↑ más estrés",
        "IET": "↑ más estrés",
    }

    for ax, code in zip(axes_flat, codes):
        points = trend_data.get(code, [])
        _apply_style(ax)

        if points:
            try:
                xs = [datetime.strptime(p, "%Y-%m") for p, _ in points]
                ys = [v for _, v in points]
                ax.plot(xs, ys, color=_CODE_COLORS[code], linewidth=2,
                        marker="o", markersize=3.5, zorder=3)

                # Shade status regions for IEP only
                if code == "IEP":
                    ax.axhspan(0.70, 1.00, alpha=0.06, color="#16a34a", zorder=1)
                    ax.axhspan(0.50, 0.70, alpha=0.06, color="#ca8a04", zorder=1)
                    ax.axhspan(0.30, 0.50, alpha=0.06, color="#ea580c", zorder=1)
                    ax.axhspan(0.00, 0.30, alpha=0.06, color="#dc2626", zorder=1)

                # Vertical line for current period
                try:
                    cur_dt = datetime.strptime(current_period, "%Y-%m")
                    ax.axvline(cur_dt, color="#374151", linewidth=1,
                               linestyle="--", alpha=0.6, zorder=2)
                except ValueError:
                    pass

                ax.set_ylim(0, 1)
                ax.xaxis.set_major_formatter(mdates.DateFormatter("%m/%y"))
                ax.xaxis.set_major_locator(mdates.MonthLocator(interval=3))
                plt.setp(ax.xaxis.get_majorticklabels(), rotation=45, ha="right")
            except Exception:
                logger.debug("Could not plot trend for %s", code, exc_info=True)
                ax.text(0.5, 0.5, "Sin datos", transform=ax.transAxes,
                        ha="center", va="center", color="#9ca3af", fontsize=10)
        else:
            ax.text(0.5, 0.5, "Sin datos", transform=ax.transAxes,
                    ha="center", va="center", color="#9ca3af", fontsize=10)

        ax.set_title(
            f"{_CODE_LABELS[code]}  ({_direction[code]})",
            fontsize=9, fontweight="bold", color="#1f2937", pad=6,
        )
        ax.set_ylabel("Valor normalizado [0–1]", fontsize=8, color="#6b7280")

    fig.suptitle(
        "Evolución histórica de los indicadores del Palmeral de Elche",
        fontsize=12, fontweight="bold", color="#14532d", y=1.01,
    )
    fig.text(
        0.5, -0.02,
        "Media mensual de los huertos con datos fiables (incertidumbre < 0,40). "
        "Línea discontinua = período de referencia del boletín.",
        ha="center", fontsize=7.5, color="#6b7280",
    )

    fig.tight_layout()
    output_path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(output_path, dpi=150, bbox_inches="tight", facecolor="white")
    plt.close(fig)
    logger.info("Trend chart saved to %s", output_path)
    return output_path


def plot_status_distribution(
    status_counts: dict[str, int],
    prev_status_counts: dict[str, int] | None,
    period_label: str,
    prev_period_label: str | None,
    output_path: Path,
) -> Path | None:
    """
    Grouped bar chart of the IEP status distribution (current vs previous period).

    Parameters
    ----------
    status_counts : dict
        ``{"good": int, "watch": int, "concern": int, "critical": int}``
    prev_status_counts : dict | None
        Same structure for the previous period; pass None to skip comparison.
    period_label : str
        Human-readable label for the current period (used in the legend).
    prev_period_label : str | None
        Same for the previous period.
    output_path : Path
        Where to write the PNG.
    """
    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        import numpy as np
    except ImportError:
        logger.warning("matplotlib not available – skipping status distribution chart")
        return None

    statuses = ["good", "watch", "concern", "critical"]
    labels = [_STATUS_LABELS[s] for s in statuses]
    current_vals = [status_counts.get(s, 0) for s in statuses]

    fig, ax = plt.subplots(figsize=(9, 5))
    _apply_style(ax)

    x = np.arange(len(statuses))
    width = 0.35

    bars_curr = ax.bar(
        x + (width / 2 if prev_status_counts else 0),
        current_vals,
        width=width if prev_status_counts else 0.55,
        color=[_STATUS_COLORS[s] for s in statuses],
        alpha=0.88,
        label=period_label,
        zorder=3,
    )

    if prev_status_counts:
        prev_vals = [prev_status_counts.get(s, 0) for s in statuses]
        ax.bar(
            x - width / 2,
            prev_vals,
            width=width,
            color=[_STATUS_COLORS[s] for s in statuses],
            alpha=0.35,
            label=prev_period_label or "Período anterior",
            zorder=3,
        )

    # Value labels on bars
    for bar, val in zip(bars_curr, current_vals):
        if val > 0:
            ax.text(
                bar.get_x() + bar.get_width() / 2, bar.get_height() + 0.3,
                str(val), ha="center", va="bottom", fontsize=9, fontweight="bold",
                color="#1f2937",
            )

    ax.set_xticks(x)
    ax.set_xticklabels(labels, fontsize=9)
    ax.set_ylabel("Número de huertos", fontsize=9, color="#4b5563")
    ax.set_title(
        f"Distribución del estado de los huertos (IEP) — {period_label}",
        fontsize=11, fontweight="bold", color="#14532d",
    )
    if prev_status_counts:
        ax.legend(fontsize=9, framealpha=0.85)

    total = sum(current_vals)
    ax.set_ylim(0, max(current_vals, default=1) * 1.25)
    fig.text(
        0.5, -0.03,
        f"Total de huertos con datos fiables en el período: {total}. "
        "IEP: Índice de Estado del Palmeral. Fuente: Sentinel-2/Landsat (EO).",
        ha="center", fontsize=7.5, color="#6b7280",
    )

    fig.tight_layout()
    output_path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(output_path, dpi=150, bbox_inches="tight", facecolor="white")
    plt.close(fig)
    logger.info("Status distribution chart saved to %s", output_path)
    return output_path
