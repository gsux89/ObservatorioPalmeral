#!/usr/bin/env python3
"""
scripts/export_static.py
========================
Export precomputed indicator outputs as static JSON / GeoJSON files so the
Observatorio del Palmeral frontend can be hosted on GitHub Pages or any
static file host — no backend required for read-only viewing.

Source directories (relative to --data-root, default = repo root):
    data/outputs/indicators/   *.parquet  → records + timeseries
                               *.gpkg     → indicator GeoJSON layers
    data/outputs/alerts/       priority_zones_*.csv  → alerts
    data/catalogue.yaml        → layers list

Output directory (--out-dir, default = frontend/public/data/):
    health.json
    layers.json
    indicators/{CODE}_{period}.json   (LayerDetailVector with embedded GeoJSON)
    records/{CODE}_{period}.json      (IndicatorListResponse)
    timeseries/{unit_id}_{CODE}.json  (TimeSeriesResponse)
    alerts/{period}.json              (AlertsApiResponse)
    alerts/latest.json                (copy of the most recent period)
    observations-layer.geojson        (empty FeatureCollection stub)

Usage:
    python scripts/export_static.py
    python scripts/export_static.py --data-root /path/to/project --dry-run
    python scripts/export_static.py --out-dir /tmp/data

Limitations of the static path (documented in docs/deployment.md):
  - Citizen-science write features (POST /api/observations) are unavailable.
  - Data freshness depends on the last export run; there is no live query.
  - Very large deployments (>50 MB of GeoJSON) should use the backend path.
"""
from __future__ import annotations

import argparse
import json
import logging
import math
import re
import sys
from pathlib import Path

logger = logging.getLogger(__name__)

# ── Regex patterns ─────────────────────────────────────────────────────────────

_IND_PARQUET_RE = re.compile(
    r"^(?P<code>IVP|IEH|IET|IEP)_(?P<period>\d{4}-\d{2})_huertos\.parquet$"
)
_IND_GPKG_RE = re.compile(
    r"^(?P<code>IVP|IEH|IET|IEP)_(?P<period>\d{4}-\d{2})_huertos\.gpkg$"
)
_ALERT_RE = re.compile(r"^priority_zones_(?P<period>\d{4}-\d{2})\.csv$")


# ── Serialisation helpers ──────────────────────────────────────────────────────


def _nan_to_none(val: object) -> object:
    if isinstance(val, float) and math.isnan(val):
        return None
    return val


def _row_to_dict(row: dict) -> dict:
    return {k: _nan_to_none(v) for k, v in row.items()}


def _safe_unit_id(uid: str) -> str:
    """Sanitise a unit_id to a safe filename component."""
    return re.sub(r"[^A-Za-z0-9._-]", "_", uid)


# ── File scanners ──────────────────────────────────────────────────────────────


def _scan_indicators(indicators_dir: Path) -> dict[str, dict[str, Path]]:
    """
    Return {code: {period: parquet_path}} for all parquet files found.
    """
    index: dict[str, dict[str, Path]] = {}
    if not indicators_dir.exists():
        return index
    for f in sorted(indicators_dir.iterdir()):
        m = _IND_PARQUET_RE.match(f.name)
        if m:
            code, period = m.group("code"), m.group("period")
            index.setdefault(code, {})[period] = f
    return index


def _scan_gpkgs(indicators_dir: Path) -> dict[tuple[str, str], Path]:
    """Return {(code, period): gpkg_path} for GeoPackage files found."""
    result: dict[tuple[str, str], Path] = {}
    if not indicators_dir.exists():
        return result
    for f in sorted(indicators_dir.iterdir()):
        m = _IND_GPKG_RE.match(f.name)
        if m:
            result[(m.group("code"), m.group("period"))] = f
    return result


def _scan_alerts(alerts_dir: Path) -> dict[str, Path]:
    """Return {period: csv_path} for priority_zones CSV files."""
    result: dict[str, Path] = {}
    if not alerts_dir.exists():
        return result
    for f in sorted(alerts_dir.iterdir()):
        m = _ALERT_RE.match(f.name)
        if m:
            result[m.group("period")] = f
    return result


# ── Export functions ───────────────────────────────────────────────────────────


def export_health(
    index: dict[str, dict[str, Path]],
    alert_periods: list[str],
    data_root: Path,
    out_dir: Path,
    *,
    dry_run: bool,
) -> None:
    """Write health.json."""
    indicators_index: dict[str, list[str]] = {
        code: sorted(periods.keys()) for code, periods in index.items()
    }

    all_periods = sorted({p for ps in indicators_index.values() for p in ps})
    latest = all_periods[-1] if all_periods else None

    total_units: int | None = None
    if latest and "IEP" in index and latest in index["IEP"]:
        try:
            import pandas as pd

            df = pd.read_parquet(index["IEP"][latest], columns=["unit_id"])
            total_units = int(df["unit_id"].nunique())
        except Exception:
            pass

    payload = {
        "status": "ok",
        "api_version": "0.1.0",
        "data_root": str(data_root),
        "indicators_index": indicators_index,
        "latest_period": latest,
        "total_units_latest": total_units,
        "alerts_latest_period": alert_periods[-1] if alert_periods else None,
    }
    _write(out_dir / "health.json", payload, dry_run)


def export_layers(
    index: dict[str, dict[str, Path]],
    catalogue_path: Path,
    out_dir: Path,
    *,
    dry_run: bool,
) -> None:
    """Write layers.json (LayerSummary[])."""
    layers: list[dict] = []

    # Synthetic indicator layers from discovered parquets
    for code, periods in sorted(index.items()):
        sorted_periods = sorted(periods)
        layers.append(
            {
                "id": f"indicators/{code}",
                "title": f"{code} — indicator (monthly)",
                "description": "",
                "type": "geojson",
                "indicator_codes": [code],
                "period": None,
                "period_range": (
                    {"first": sorted_periods[0], "last": sorted_periods[-1]}
                    if sorted_periods
                    else None
                ),
                "available": True,
                "path_hint": None,
                "source": "derived",
                "cadence": "monthly",
                "license": "CC-BY 4.0",
            }
        )

    # Catalogue layers from YAML (available=false if files not on disk)
    if catalogue_path.exists():
        try:
            import yaml  # type: ignore[import-untyped]

            with catalogue_path.open() as fh:
                cat = yaml.safe_load(fh) or {}
            for entry in cat.get("datasets", []):
                layers.append(
                    {
                        "id": entry.get("id", ""),
                        "title": entry.get("title", ""),
                        "description": (entry.get("description") or "").strip(),
                        "type": "geojson",
                        "indicator_codes": entry.get("indicator_codes") or [],
                        "period": None,
                        "period_range": None,
                        "available": False,
                        "path_hint": entry.get("path_pattern"),
                        "source": entry.get("source"),
                        "cadence": entry.get("cadence"),
                        "license": entry.get("license"),
                    }
                )
        except Exception as exc:
            logger.warning("Could not read catalogue.yaml: %s", exc)

    _write(out_dir / "layers.json", layers, dry_run)


def export_indicator_geojson(
    index: dict[str, dict[str, Path]],
    gpkgs: dict[tuple[str, str], Path],
    out_dir: Path,
    *,
    dry_run: bool,
) -> None:
    """
    Write indicators/{CODE}_{period}.json (LayerDetailVector shape).

    Attempts to read geometry from a GeoPackage (.gpkg). If no GeoPackage is
    available, writes an attribute-only FeatureCollection (no geometries) so
    the static site still loads, but the map will be blank for that period.
    """
    ind_dir = out_dir / "indicators"
    if not dry_run:
        ind_dir.mkdir(parents=True, exist_ok=True)

    for code, periods in index.items():
        for period, parquet_path in sorted(periods.items()):
            gpkg_path = gpkgs.get((code, period))
            geojson = _build_geojson(code, period, parquet_path, gpkg_path)

            payload = {
                "id": f"indicators/{code}/{period}",
                "title": f"{code} — {period}",
                "type": "geojson",
                "period": period,
                "feature_count": len(geojson.get("features", [])),
                "crs": "EPSG:4326",
                "geojson": geojson,
            }
            _write(ind_dir / f"{code}_{period}.json", payload, dry_run)


def _build_geojson(
    code: str,
    period: str,
    parquet_path: Path,
    gpkg_path: Path | None,
) -> dict:
    """Return a GeoJSON FeatureCollection for one indicator × period."""
    # ── Try GeoPackage first (includes geometry) ──────────────────────────────
    if gpkg_path and gpkg_path.exists():
        try:
            import geopandas as gpd  # type: ignore[import-untyped]

            gdf = gpd.read_file(gpkg_path)
            if gdf.crs is None or gdf.crs.to_epsg() != 4326:
                gdf = gdf.to_crs("EPSG:4326")
            gdf = gdf.where(gdf.notna(), other=None)
            import json as _json

            return _json.loads(gdf.to_json())
        except Exception as exc:
            logger.warning("Could not read GeoPackage %s: %s", gpkg_path, exc)

    # ── Fall back to parquet (attributes only, no geometry) ───────────────────
    try:
        import pandas as pd

        df = pd.read_parquet(parquet_path)
        features = []
        for _, row in df.iterrows():
            props = _row_to_dict(row.to_dict())
            if "indicator_code" not in props:
                props["indicator_code"] = code
            if "period" not in props:
                props["period"] = period
            features.append(
                {"type": "Feature", "geometry": None, "properties": props}
            )
        logger.info(
            "%s_%s: no GeoPackage found — exported %d attribute-only features",
            code,
            period,
            len(features),
        )
        return {"type": "FeatureCollection", "features": features}
    except Exception as exc:
        logger.error("Failed to build GeoJSON for %s_%s: %s", code, period, exc)
        return {"type": "FeatureCollection", "features": []}


def export_records(
    index: dict[str, dict[str, Path]],
    out_dir: Path,
    *,
    dry_run: bool,
) -> None:
    """Write records/{CODE}_{period}.json (IndicatorListResponse shape)."""
    rec_dir = out_dir / "records"
    if not dry_run:
        rec_dir.mkdir(parents=True, exist_ok=True)

    _TOP = {
        "unit_id", "unit_type", "indicator_code", "period",
        "value", "value_normalized", "uncertainty", "is_reliable",
    }

    for code, periods in index.items():
        for period, parquet_path in sorted(periods.items()):
            try:
                import pandas as pd

                df = pd.read_parquet(parquet_path)
                items = []
                for _, row in df.iterrows():
                    raw = _row_to_dict(row.to_dict())
                    item: dict = {col: raw.get(col) for col in _TOP}
                    if not item.get("indicator_code"):
                        item["indicator_code"] = code
                    if not item.get("period"):
                        item["period"] = period
                    if not item.get("unit_type"):
                        item["unit_type"] = "huerto"
                    items.append(item)

                payload = {
                    "total": len(items),
                    "limit": len(items),
                    "offset": 0,
                    "items": items,
                    "filters_applied": {"indicator_code": code, "period": period},
                }
                _write(rec_dir / f"{code}_{period}.json", payload, dry_run)
            except Exception as exc:
                logger.error("records %s_%s: %s", code, period, exc)


def export_timeseries(
    index: dict[str, dict[str, Path]],
    out_dir: Path,
    *,
    dry_run: bool,
) -> None:
    """
    Write timeseries/{unit_id}_{CODE}.json (TimeSeriesResponse shape).

    Collects all periods for a (unit_id, code) pair across all parquet files
    and writes one JSON per combination.
    """
    ts_dir = out_dir / "timeseries"
    if not dry_run:
        ts_dir.mkdir(parents=True, exist_ok=True)

    _TS_COLS = ["period", "value", "value_normalized", "uncertainty", "is_reliable"]

    for code, periods in index.items():
        # Accumulate {unit_id: [point_dict, ...]} across periods
        unit_points: dict[str, list[dict]] = {}
        for period, parquet_path in sorted(periods.items()):
            try:
                import pandas as pd

                cols = [c for c in _TS_COLS if c != "period"] + ["unit_id"]
                df = pd.read_parquet(parquet_path)
                for _, row in df.iterrows():
                    uid = str(row.get("unit_id", ""))
                    if not uid:
                        continue
                    pt: dict = {"period": period}
                    for col in _TS_COLS:
                        if col == "period":
                            continue
                        pt[col] = _nan_to_none(row.get(col))
                    unit_points.setdefault(uid, []).append(pt)
            except Exception as exc:
                logger.error("timeseries %s_%s: %s", code, period, exc)

        for uid, points in unit_points.items():
            points_sorted = sorted(points, key=lambda p: p["period"])
            payload = {
                "unit_id": uid,
                "indicator_code": code,
                "points": points_sorted,
                "periods_count": len(points_sorted),
                "start": points_sorted[0]["period"] if points_sorted else None,
                "end": points_sorted[-1]["period"] if points_sorted else None,
            }
            filename = f"{_safe_unit_id(uid)}_{code}.json"
            _write(ts_dir / filename, payload, dry_run)


def export_alerts(
    alert_paths: dict[str, Path],
    out_dir: Path,
    *,
    dry_run: bool,
) -> None:
    """
    Write alerts/{period}.json and alerts/latest.json (AlertsApiResponse shape).
    """
    alert_dir = out_dir / "alerts"
    if not dry_run:
        alert_dir.mkdir(parents=True, exist_ok=True)

    available_periods = sorted(alert_paths.keys())
    latest_data: dict | None = None

    for period, csv_path in sorted(alert_paths.items()):
        try:
            import pandas as pd

            df = pd.read_csv(csv_path)
            items = [_row_to_dict(row.to_dict()) for _, row in df.iterrows()]
            payload: dict = {
                "period": period,
                "total": len(items),
                "available_periods": available_periods,
                "items": items,
            }
            _write(alert_dir / f"{period}.json", payload, dry_run)
            latest_data = payload
        except Exception as exc:
            logger.error("alerts %s: %s", period, exc)

    if latest_data is None:
        # No alert data at all — write an empty stub
        latest_data = {
            "period": None,
            "total": 0,
            "available_periods": [],
            "items": [],
        }
    _write(alert_dir / "latest.json", latest_data, dry_run)


def export_observation_stub(out_dir: Path, *, dry_run: bool) -> None:
    """Write an empty observations-layer.geojson."""
    payload = {"type": "FeatureCollection", "features": []}
    _write(out_dir / "observations-layer.geojson", payload, dry_run)


# ── I/O helper ────────────────────────────────────────────────────────────────


def _write(path: Path, data: object, dry_run: bool) -> None:
    text = json.dumps(data, ensure_ascii=False, default=str)
    size = len(text.encode())
    if dry_run:
        logger.info("[DRY-RUN] would write %s (%.1f kB)", path, size / 1024)
    else:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        logger.info("wrote %s (%.1f kB)", path, size / 1024)


# ── CLI ────────────────────────────────────────────────────────────────────────


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Export static JSON/GeoJSON files for the no-backend deployment.",
    )
    parser.add_argument(
        "--data-root",
        type=Path,
        default=Path(__file__).resolve().parents[1],
        help="Project root directory (default: repo root).",
    )
    parser.add_argument(
        "--out-dir",
        type=Path,
        default=None,
        help="Output directory (default: <data-root>/frontend/public/data).",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Log what would be written without creating any files.",
    )
    parser.add_argument(
        "--log-level",
        default="INFO",
        choices=["DEBUG", "INFO", "WARNING", "ERROR"],
    )
    args = parser.parse_args(argv)

    logging.basicConfig(
        level=getattr(logging, args.log_level),
        format="%(levelname)-7s %(message)s",
    )

    data_root: Path = args.data_root.resolve()
    out_dir: Path = (
        args.out_dir.resolve()
        if args.out_dir
        else data_root / "frontend" / "public" / "data"
    )

    indicators_dir = data_root / "data" / "outputs" / "indicators"
    alerts_dir = data_root / "data" / "outputs" / "alerts"
    catalogue_path = data_root / "data" / "catalogue.yaml"

    logger.info("data-root : %s", data_root)
    logger.info("out-dir   : %s", out_dir)

    # ── Discover available data ────────────────────────────────────────────────
    index = _scan_indicators(indicators_dir)
    gpkgs = _scan_gpkgs(indicators_dir)
    alert_paths = _scan_alerts(alerts_dir)

    total_parquets = sum(len(v) for v in index.values())
    logger.info(
        "found %d indicator parquets (%d codes), %d GeoPackages, %d alert CSVs",
        total_parquets,
        len(index),
        len(gpkgs),
        len(alert_paths),
    )

    if total_parquets == 0:
        logger.warning(
            "No indicator parquets found in %s. "
            "Run the pipeline first, or commit data/outputs/indicators/ files. "
            "Exporting empty stubs so the static site still deploys.",
            indicators_dir,
        )

    # ── Generate files ────────────────────────────────────────────────────────
    alert_periods = sorted(alert_paths.keys())

    export_health(index, alert_periods, data_root, out_dir, dry_run=args.dry_run)
    export_layers(index, catalogue_path, out_dir, dry_run=args.dry_run)
    export_indicator_geojson(index, gpkgs, out_dir, dry_run=args.dry_run)
    export_records(index, out_dir, dry_run=args.dry_run)
    export_timeseries(index, out_dir, dry_run=args.dry_run)
    export_alerts(alert_paths, out_dir, dry_run=args.dry_run)
    export_observation_stub(out_dir, dry_run=args.dry_run)

    logger.info("export complete")
    return 0


if __name__ == "__main__":
    sys.exit(main())
