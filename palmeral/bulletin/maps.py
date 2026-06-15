"""
palmeral.bulletin.maps
======================
Static map generation for the monthly bulletin using geopandas + matplotlib.

No internet connection is required — no tile basemap (contextily is not a
declared dependency).  The huerto polygons themselves provide spatial context
at the scale of the Palmeral (roughly 5 × 3 km).

All public functions write a PNG to *output_path* and return the path, or
return None on failure so the caller can skip the figure without crashing.
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

_MONTHS_ES: dict[int, str] = {
    1: "enero", 2: "febrero", 3: "marzo", 4: "abril",
    5: "mayo", 6: "junio", 7: "julio", 8: "agosto",
    9: "septiembre", 10: "octubre", 11: "noviembre", 12: "diciembre",
}

_STATUS_COLORS: dict[str, str] = {
    "good":    "#16a34a",
    "watch":   "#ca8a04",
    "concern": "#ea580c",
    "critical":"#dc2626",
}

_ALERT_TYPE_LABELS_ES: dict[str, str] = {
    "VEGETATION_DECLINE": "Declive vegetativo",
    "MOISTURE_STRESS":    "Estrés hídrico",
    "THERMAL_STRESS":     "Estrés térmico",
    "COMPOSITE_CRITICAL": "Estado crítico",
}


def _value_to_status(val: float | None) -> str:
    if val is None:
        return "unknown"
    if val >= 0.70:
        return "good"
    if val >= 0.50:
        return "watch"
    if val >= 0.30:
        return "concern"
    return "critical"


def _period_display(period: str) -> str:
    try:
        month, year = int(period[5:7]), period[:4]
        return f"{_MONTHS_ES[month].capitalize()} {year}"
    except Exception:
        return period


def _setup_map_ax(ax: Any, gdf: Any, title: str) -> None:
    """Apply shared cartographic styling to a map axis."""
    import matplotlib.patches as mpatches  # noqa: F401

    ax.set_title(title, fontsize=11, fontweight="bold", color="#14532d", pad=10)
    ax.set_xlabel("Longitud (EPSG:4326)", fontsize=8, color="#6b7280")
    ax.set_ylabel("Latitud (EPSG:4326)", fontsize=8, color="#6b7280")
    ax.tick_params(labelsize=7, colors="#6b7280")
    ax.set_facecolor("#f0f9ff")   # light-blue ocean/background
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)

    # Tight extent with a small margin
    bounds = gdf.total_bounds  # [minx, miny, maxx, maxy]
    dx = (bounds[2] - bounds[0]) * 0.06
    dy = (bounds[3] - bounds[1]) * 0.06
    ax.set_xlim(bounds[0] - dx, bounds[2] + dx)
    ax.set_ylim(bounds[1] - dy, bounds[3] + dy)


def plot_status_map(
    gpkg_path: Path,
    period: str,
    output_path: Path,
) -> Path | None:
    """
    Choropleth of IEP status per huerto.

    Colours follow the four-category classification:
    good (green) / watch (amber) / concern (orange) / critical (red).

    Parameters
    ----------
    gpkg_path : Path
        Path to the IEP GeoPackage for the period (must contain a
        ``value_normalized`` or ``status`` column and polygon geometry).
    period : str
        YYYY-MM reference period (used in the title).
    output_path : Path
        Destination PNG file.
    """
    try:
        import geopandas as gpd
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        import matplotlib.patches as mpatches
    except ImportError:
        logger.warning("geopandas/matplotlib not available – skipping status map")
        return None

    if not gpkg_path.exists():
        logger.info("GeoPackage not found for status map: %s", gpkg_path)
        return None

    try:
        gdf = gpd.read_file(str(gpkg_path))
        if gdf.empty:
            logger.info("Empty GeoPackage for status map: %s", gpkg_path)
            return None
        if gdf.crs is None or gdf.crs.to_epsg() != 4326:
            gdf = gdf.to_crs(epsg=4326)
    except Exception:
        logger.exception("Failed to load GeoPackage %s for status map", gpkg_path)
        return None

    # Derive status column if missing
    if "status" not in gdf.columns:
        if "value_normalized" in gdf.columns:
            gdf = gdf.copy()
            gdf["status"] = gdf["value_normalized"].apply(_value_to_status)
        else:
            logger.warning("GeoPackage lacks 'status' and 'value_normalized' columns")
            gdf = gdf.copy()
            gdf["status"] = "unknown"

    # Assign fill colour
    gdf = gdf.copy()
    gdf["_fill"] = gdf["status"].map(_STATUS_COLORS).fillna("#9ca3af")

    fig, ax = plt.subplots(figsize=(9, 8))
    gdf.plot(ax=ax, color=gdf["_fill"], edgecolor="white", linewidth=0.4)

    _setup_map_ax(
        ax, gdf,
        f"Estado del Palmeral de Elche (IEP) — {_period_display(period)}",
    )

    # Legend
    legend_items = [
        mpatches.Patch(color=c, label=l)
        for l, c in [
            ("Buen estado  (IEP ≥ 0,70)", "#16a34a"),
            ("Vigilancia    (0,50–0,70)", "#ca8a04"),
            ("Preocupación  (0,30–0,50)", "#ea580c"),
            ("Crítico         (< 0,30)", "#dc2626"),
            ("Sin datos / baja fiabilidad", "#9ca3af"),
        ]
    ]
    ax.legend(
        handles=legend_items, loc="lower right", fontsize=8,
        framealpha=0.92, edgecolor="#d1d5db",
    )

    fig.text(
        0.5, 0.01,
        "IEP: Índice de Estado del Palmeral. "
        "Fuente: Sentinel-2/Landsat (EO). Solo huertos con datos fiables (incertidumbre < 0,40).",
        ha="center", fontsize=7, color="#6b7280",
    )

    fig.tight_layout()
    output_path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(output_path, dpi=150, bbox_inches="tight", facecolor="white")
    plt.close(fig)
    logger.info("Status map saved to %s", output_path)
    return output_path


def plot_alert_map(
    gpkg_path: Path,
    top_alerts: list[dict[str, Any]],
    period: str,
    output_path: Path,
) -> Path | None:
    """
    Map highlighting the top alert zones over the IEP status choropleth.

    Parameters
    ----------
    gpkg_path : Path
        Path to the IEP GeoPackage (same file as the status map).
    top_alerts : list[dict]
        Alert records; each must have ``unit_id``, ``alert_type``,
        ``priority_score``, and ``needs_verification`` keys.
    period : str
        YYYY-MM reference period.
    output_path : Path
        Destination PNG file.
    """
    try:
        import geopandas as gpd
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        import matplotlib.patches as mpatches
    except ImportError:
        logger.warning("geopandas/matplotlib not available – skipping alert map")
        return None

    if not gpkg_path.exists():
        logger.info("GeoPackage not found for alert map: %s", gpkg_path)
        return None

    try:
        gdf = gpd.read_file(str(gpkg_path))
        if gdf.empty:
            return None
        if gdf.crs is None or gdf.crs.to_epsg() != 4326:
            gdf = gdf.to_crs(epsg=4326)
    except Exception:
        logger.exception("Failed to load GeoPackage %s for alert map", gpkg_path)
        return None

    # Base choropleth (muted gray-green)
    if "status" not in gdf.columns and "value_normalized" in gdf.columns:
        gdf = gdf.copy()
        gdf["status"] = gdf["value_normalized"].apply(_value_to_status)

    gdf = gdf.copy()
    gdf["_fill"] = gdf.get("status", "unknown").map(
        {s: c for s, c in _STATUS_COLORS.items()}
    ).fillna("#9ca3af")

    # Mute the base layer
    alert_unit_ids = {str(a["unit_id"]) for a in top_alerts}
    gdf["_alpha"] = gdf.get("unit_id", gdf.index.astype(str)).apply(
        lambda uid: 1.0 if str(uid) in alert_unit_ids else 0.25
    )

    fig, ax = plt.subplots(figsize=(9, 8))

    # Non-alert polygons (muted)
    base = gdf[~gdf.get("unit_id", gdf.index.astype(str)).isin(alert_unit_ids)]
    if not base.empty:
        base.plot(ax=ax, color=base["_fill"], edgecolor="white",
                  linewidth=0.3, alpha=0.30)

    # Alert polygons
    if alert_unit_ids:
        alert_gdf = gdf[gdf.get("unit_id", gdf.index.astype(str)).isin(alert_unit_ids)]
        if not alert_gdf.empty:
            # Colour by primary alert type
            type_palette = {
                "VEGETATION_DECLINE": "#7c3aed",
                "MOISTURE_STRESS":    "#2563eb",
                "THERMAL_STRESS":     "#dc2626",
                "COMPOSITE_CRITICAL": "#374151",
            }
            unit_to_type = {str(a["unit_id"]): str(a.get("alert_type", "")) for a in top_alerts}
            unit_to_rank = {str(a["unit_id"]): i + 1 for i, a in enumerate(top_alerts)}

            alert_gdf = alert_gdf.copy()
            alert_gdf["_alert_color"] = alert_gdf.get(
                "unit_id", alert_gdf.index.astype(str)
            ).apply(lambda uid: type_palette.get(unit_to_type.get(str(uid), ""), "#f97316"))

            alert_gdf.plot(
                ax=ax, color=alert_gdf["_alert_color"],
                edgecolor="#1f2937", linewidth=1.2, alpha=0.92,
            )

            # Rank labels on alert centroids
            for uid, rank in unit_to_rank.items():
                sel = alert_gdf[alert_gdf.get("unit_id", alert_gdf.index.astype(str)).astype(str) == uid]
                if sel.empty:
                    continue
                centroid = sel.geometry.centroid.iloc[0]
                ax.text(
                    centroid.x, centroid.y, str(rank),
                    ha="center", va="center", fontsize=7, fontweight="bold",
                    color="white",
                    bbox=dict(boxstyle="circle,pad=0.15", fc="#374151", ec="none"),
                    zorder=5,
                )

    _setup_map_ax(
        ax, gdf,
        f"Zonas prioritarias de inspección — {_period_display(period)}",
    )

    # Legend: alert types
    type_patches = [
        mpatches.Patch(color=c, label=_ALERT_TYPE_LABELS_ES.get(k, k))
        for k, c in [
            ("VEGETATION_DECLINE", "#7c3aed"),
            ("MOISTURE_STRESS",    "#2563eb"),
            ("THERMAL_STRESS",     "#dc2626"),
            ("COMPOSITE_CRITICAL", "#374151"),
        ]
    ]
    type_patches.append(mpatches.Patch(color="#d1d5db", alpha=0.4, label="Resto del palmeral (atenuado)"))
    ax.legend(handles=type_patches, loc="lower right", fontsize=8,
              framealpha=0.92, edgecolor="#d1d5db")

    fig.text(
        0.5, 0.01,
        f"Número en el polígono = rango de prioridad (1 = mayor prioridad). "
        f"Total de zonas en alerta: {len(top_alerts)}. "
        "Inspección en campo requerida antes de tomar decisiones de gestión.",
        ha="center", fontsize=7, color="#6b7280",
    )

    fig.tight_layout()
    output_path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(output_path, dpi=150, bbox_inches="tight", facecolor="white")
    plt.close(fig)
    logger.info("Alert map saved to %s", output_path)
    return output_path
