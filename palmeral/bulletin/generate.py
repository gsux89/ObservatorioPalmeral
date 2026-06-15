"""
palmeral.bulletin.generate
==========================
Generate a monthly bulletin from precomputed indicator outputs.

Usage::

    python -m palmeral.bulletin.generate --period 2024-06
    python -m palmeral.bulletin.generate --period 2024-06 --data-root /srv/palmeral
    python -m palmeral.bulletin.generate --period 2024-06 --placeholder

Outputs
-------
reports/<period>/
    bulletin_<period>.md       — Markdown bulletin (always)
    bulletin_<period>.pdf      — PDF (if weasyprint or pandoc is available)
    figures/                   — Chart and map PNGs (self-contained report)

data/outputs/bulletins/<period>/figures/
    — Archival copies of all figures.

If no indicator data exists for the requested period, a clearly labelled
placeholder bulletin is generated using synthetic values so the template
can be reviewed without running the full pipeline.
"""

from __future__ import annotations

import argparse
import logging
import re
import shutil
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

# ── Constants mirrored from indicators.yaml ───────────────────────────────────

_STATUS_THRESHOLDS = {"good": 0.70, "watch": 0.50, "concern": 0.30}

_MONTHS_ES: dict[int, str] = {
    1: "enero", 2: "febrero", 3: "marzo", 4: "abril",
    5: "mayo", 6: "junio", 7: "julio", 8: "agosto",
    9: "septiembre", 10: "octubre", 11: "noviembre", 12: "diciembre",
}
_MONTHS_ES_CAP = {k: v.capitalize() for k, v in _MONTHS_ES.items()}

_CODE_LABELS_ES: dict[str, str] = {
    "IVP": "Índice de Vitalidad del Palmeral",
    "IEH": "Índice de Estrés Hídrico",
    "IET": "Índice de Estrés Térmico",
    "IEP": "Índice de Estado del Palmeral",
}
_ALERT_TYPE_LABELS_ES: dict[str, str] = {
    "VEGETATION_DECLINE": "Declive vegetativo",
    "MOISTURE_STRESS":    "Estrés hídrico",
    "THERMAL_STRESS":     "Estrés térmico",
    "COMPOSITE_CRITICAL": "Estado crítico",
}

# ── Path helpers ──────────────────────────────────────────────────────────────


def _detect_data_root() -> Path:
    """Walk up from this file to find the project root (contains data/ and palmeral/)."""
    here = Path(__file__).resolve()
    for candidate in [here.parent.parent.parent, here.parent.parent.parent.parent]:
        if (candidate / "data").is_dir() and (candidate / "palmeral").is_dir():
            return candidate
    return Path.cwd()


def _prev_period(period: str) -> str:
    """Return the month before *period* (YYYY-MM → YYYY-MM)."""
    year, month = int(period[:4]), int(period[5:7])
    if month == 1:
        return f"{year - 1}-12"
    return f"{year}-{month - 1:02d}"


def _period_label(period: str) -> str:
    """Return Spanish long label: '2024-06' → 'Junio 2024'."""
    try:
        month = int(period[5:7])
        return f"{_MONTHS_ES_CAP[month]} {period[:4]}"
    except Exception:
        return period


def _fmt(val: float | None, decimals: int = 3, fallback: str = "N/D") -> str:
    if val is None:
        return fallback
    return f"{val:.{decimals}f}".replace(".", ",")


def _fmt_change(val: float | None) -> str:
    if val is None:
        return "N/D"
    sign = "+" if val >= 0 else ""
    return f"{sign}{val:.3f}".replace(".", ",")


def _status_from_value(v: float | None) -> str:
    if v is None:
        return "unknown"
    if v >= _STATUS_THRESHOLDS["good"]:
        return "good"
    if v >= _STATUS_THRESHOLDS["watch"]:
        return "watch"
    if v >= _STATUS_THRESHOLDS["concern"]:
        return "concern"
    return "critical"


_STATUS_LABELS_ES = {
    "good":    "buen estado",
    "watch":   "vigilancia",
    "concern": "preocupación",
    "critical": "crítico",
    "unknown":  "desconocido",
}

# ── Data loading ──────────────────────────────────────────────────────────────


def _read_parquet_safe(path: Path, columns: list[str] | None = None) -> "pd.DataFrame":
    """Read a parquet file; return empty DataFrame on any error."""
    import pandas as pd
    try:
        if columns:
            available = pd.read_parquet(path, columns=["__dummy__"]).columns.tolist()
            cols = [c for c in columns if c in pd.read_parquet(path).columns]
            return pd.read_parquet(path, columns=cols or None)
        return pd.read_parquet(path)
    except TypeError:
        # columns arg might not support arbitrary filtering on older pyarrow
        try:
            return pd.read_parquet(path)
        except Exception:
            return pd.DataFrame()
    except Exception:
        logger.debug("Could not read parquet %s", path, exc_info=True)
        return pd.DataFrame()


def _load_indicator(indicators_dir: Path, code: str, period: str) -> "pd.DataFrame":
    """Load one period's indicator parquet; returns empty DataFrame if missing."""
    import pandas as pd
    path = indicators_dir / f"{code}_{period}_huertos.parquet"
    if not path.exists():
        return pd.DataFrame()
    df = _read_parquet_safe(path)
    # Normalise is_reliable to bool (some older writes store 0/1)
    if "is_reliable" in df.columns:
        df["is_reliable"] = df["is_reliable"].astype(bool)
    return df


def _load_trend_data(
    indicators_dir: Path,
) -> dict[str, list[tuple[str, float]]]:
    """
    Return ``{code: [(period, mean_value_normalized), ...]}`` for all available
    periods, using only reliable records.  Periods sorted ascending.
    """
    import pandas as pd
    pat = re.compile(r"^(IVP|IEH|IET|IEP)_(\d{4}-\d{2})_huertos\.parquet$")
    by_code: dict[str, dict[str, float]] = {c: {} for c in ("IVP", "IEH", "IET", "IEP")}

    for p in sorted(indicators_dir.glob("*.parquet")):
        m = pat.match(p.name)
        if not m:
            continue
        code, period = m.group(1), m.group(2)
        try:
            df = pd.read_parquet(p, columns=["value_normalized", "is_reliable"])
            if "is_reliable" in df.columns:
                df = df[df["is_reliable"].astype(bool)]
            vals = df["value_normalized"].dropna() if "value_normalized" in df.columns else pd.Series(dtype=float)
            if not vals.empty:
                by_code[code][period] = float(vals.mean())
        except Exception:
            logger.debug("Trend read failed: %s", p.name, exc_info=True)

    return {code: sorted(periods.items()) for code, periods in by_code.items()}


def _load_alerts(alerts_dir: Path, period: str) -> list[dict[str, Any]]:
    """Load priority_zones CSV for *period*; return list of alert dicts."""
    import pandas as pd
    path = alerts_dir / f"priority_zones_{period}.csv"
    if not path.exists():
        return []
    try:
        df = pd.read_csv(path).sort_values("priority_score", ascending=False)
        items = []
        for i, (_, row) in enumerate(df.iterrows()):
            alert_types_str = str(row.get("alert_types", ""))
            primary = alert_types_str.split("|")[0] if alert_types_str else ""
            items.append({
                "rank": i + 1,
                "unit_id": str(row.get("unit_id", "")),
                "alert_type": primary,
                "alert_type_es": _ALERT_TYPE_LABELS_ES.get(primary, primary),
                "all_types_es": " · ".join(
                    _ALERT_TYPE_LABELS_ES.get(t, t)
                    for t in alert_types_str.split("|") if t
                ),
                "priority_score": float(row.get("priority_score", 0.0)),
                "severity": float(row.get("max_severity", 0.0)),
                "uncertainty": float(row.get("max_uncertainty", 0.0)),
                "needs_verification": bool(row.get("any_needs_verification", False)),
                "n_alerts": int(row.get("n_alerts", 1)),
                "why": str(row.get("why", "")),
            })
        return items
    except Exception:
        logger.warning("Could not load alerts for %s", period, exc_info=True)
        return []


# ── Summary statistics ────────────────────────────────────────────────────────


def _indicator_summary(
    df: "pd.DataFrame",
    prev_df: "pd.DataFrame",
    code: str,
) -> dict[str, Any]:
    """Compute summary statistics for one indicator."""
    import pandas as pd
    import numpy as np

    reliable = df[df["is_reliable"].astype(bool)] if "is_reliable" in df.columns else df
    prev_reliable = prev_df[prev_df["is_reliable"].astype(bool)] if "is_reliable" in prev_df.columns else prev_df

    vals = reliable["value_normalized"].dropna() if "value_normalized" in reliable.columns else pd.Series(dtype=float)
    prev_vals = prev_reliable["value_normalized"].dropna() if "value_normalized" in prev_reliable.columns else pd.Series(dtype=float)
    unc = reliable["uncertainty"].dropna() if "uncertainty" in reliable.columns else pd.Series(dtype=float)

    mean = float(vals.mean()) if not vals.empty else None
    std = float(vals.std()) if len(vals) > 1 else None
    q10 = float(np.percentile(vals, 10)) if not vals.empty else None
    q90 = float(np.percentile(vals, 90)) if not vals.empty else None
    prev_mean = float(prev_vals.mean()) if not prev_vals.empty else None
    change = (mean - prev_mean) if (mean is not None and prev_mean is not None) else None
    mean_unc = float(unc.mean()) if not unc.empty else None

    n_total = len(df)
    n_reliable = int((df["is_reliable"].astype(bool)).sum()) if "is_reliable" in df.columns else n_total
    pct = round(100 * n_reliable / n_total, 1) if n_total > 0 else 0.0

    # IEP status breakdown
    status_counts: dict[str, int] = {"good": 0, "watch": 0, "concern": 0, "critical": 0}
    prev_status_counts: dict[str, int] = {"good": 0, "watch": 0, "concern": 0, "critical": 0}
    if code == "IEP":
        if "status" in reliable.columns and reliable["status"].notna().any():
            for s in ("good", "watch", "concern", "critical"):
                status_counts[s] = int((reliable["status"] == s).sum())
        else:
            for _, v in vals.items():
                status_counts[_status_from_value(float(v))] += 1

        if not prev_reliable.empty:
            if "status" in prev_reliable.columns and prev_reliable["status"].notna().any():
                for s in ("good", "watch", "concern", "critical"):
                    prev_status_counts[s] = int((prev_reliable["status"] == s).sum())
            else:
                prev_v = prev_reliable["value_normalized"].dropna() if "value_normalized" in prev_reliable.columns else pd.Series(dtype=float)
                for _, v in prev_v.items():
                    prev_status_counts[_status_from_value(float(v))] += 1

    total_status = sum(status_counts.values())
    status_pct = {
        s: round(100 * c / total_status, 1) if total_status > 0 else 0.0
        for s, c in status_counts.items()
    }

    return {
        "code": code,
        "mean": mean,
        "std": std,
        "q10": q10,
        "q90": q90,
        "mean_uncertainty": mean_unc,
        "n_total": n_total,
        "n_reliable": n_reliable,
        "pct_reliable": pct,
        "change": change,
        "prev_mean": prev_mean,
        "status_counts": status_counts,
        "prev_status_counts": prev_status_counts,
        "status_pct": status_pct,
        # Pre-formatted strings for the template
        "mean_str": _fmt(mean) if mean is not None else "N/D",
        "std_str": _fmt(std) if std is not None else "—",
        "range_str": (
            f"{_fmt(q10)}–{_fmt(q90)}" if q10 is not None and q90 is not None else "N/D"
        ),
        "change_str": _fmt_change(change),
        "mean_uncertainty_str": _fmt(mean_unc) if mean_unc is not None else "N/D",
        "reliability_str": f"{n_reliable}/{n_total} ({pct}%)",
    }


def _notable_changes(
    curr_df: "pd.DataFrame",
    prev_df: "pd.DataFrame",
    top_n: int = 5,
) -> dict[str, Any]:
    """Compute huerto-level IEP changes between current and previous period."""
    import pandas as pd

    if curr_df.empty or prev_df.empty:
        return {
            "n_improved": 0, "n_declined": 0, "n_unchanged": 0,
            "top_improvers": [], "top_decliners": [],
        }

    try:
        curr = curr_df[["unit_id", "value_normalized"]].dropna().set_index("unit_id")
        prev = prev_df[["unit_id", "value_normalized"]].dropna().set_index("unit_id")
        merged = curr.join(prev, rsuffix="_prev").dropna()

        curr_status_col = curr_df[["unit_id", "status"]].set_index("unit_id") if "status" in curr_df.columns else pd.DataFrame()
        merged["status_curr"] = merged.index.map(
            lambda uid: curr_status_col.loc[uid, "status"]
            if uid in curr_status_col.index else _status_from_value(merged.loc[uid, "value_normalized"])
        ) if not curr_status_col.empty else merged["value_normalized"].apply(_status_from_value)

        merged["status_prev"] = merged["value_normalized_prev"].apply(_status_from_value)
        merged["change"] = merged["value_normalized"] - merged["value_normalized_prev"]

        _rank = {"good": 3, "watch": 2, "concern": 1, "critical": 0, "unknown": -1}
        merged["rank_curr"] = merged["status_curr"].map(_rank).fillna(-1)
        merged["rank_prev"] = merged["status_prev"].map(_rank).fillna(-1)

        improved = (merged["rank_curr"] > merged["rank_prev"]).sum()
        declined = (merged["rank_curr"] < merged["rank_prev"]).sum()
        unchanged = len(merged) - improved - declined

        def _row_dict(uid: str, row: "pd.Series") -> dict:
            return {
                "unit_id": uid,
                "change": float(row["change"]),
                "change_str": _fmt_change(float(row["change"])),
                "curr_status": _STATUS_LABELS_ES.get(str(row.get("status_curr", "unknown")), "?"),
                "prev_status": _STATUS_LABELS_ES.get(str(row.get("status_prev", "unknown")), "?"),
            }

        improvers = [
            _row_dict(uid, row)
            for uid, row in merged.nlargest(top_n, "change").iterrows()
            if row["change"] > 0.01
        ]
        decliners = [
            _row_dict(uid, row)
            for uid, row in merged.nsmallest(top_n, "change").iterrows()
            if row["change"] < -0.01
        ]

        return {
            "n_improved": int(improved),
            "n_declined": int(declined),
            "n_unchanged": int(unchanged),
            "top_improvers": improvers[:top_n],
            "top_decliners": decliners[:top_n],
        }
    except Exception:
        logger.debug("Notable changes computation failed", exc_info=True)
        return {
            "n_improved": 0, "n_declined": 0, "n_unchanged": 0,
            "top_improvers": [], "top_decliners": [],
        }


# ── Interpretation text ───────────────────────────────────────────────────────


def _interp_indicator(
    code: str,
    mean: float | None,
    change: float | None,
    pct_reliable: float,
    higher_is_better: bool,
) -> str:
    """Generate a cautious, conditional interpretation sentence in Spanish."""
    name = _CODE_LABELS_ES.get(code, code)
    direction_note = "mayor = mejor" if higher_is_better else "mayor = peor"

    if mean is None:
        return (
            f"No se dispone de datos suficientes de {name} ({code}) para este período. "
            "Verifique que el pipeline de indicadores se ha ejecutado correctamente."
        )

    # Level interpretation
    if higher_is_better:
        if mean >= 0.70:
            level = "valores favorables"
        elif mean >= 0.50:
            level = "valores en rango de vigilancia"
        elif mean >= 0.30:
            level = "valores de preocupación"
        else:
            level = "valores críticos"
    else:
        if mean <= 0.30:
            level = "niveles bajos (favorable)"
        elif mean <= 0.50:
            level = "niveles moderados"
        elif mean <= 0.70:
            level = "niveles elevados"
        else:
            level = "niveles muy elevados (desfavorable)"

    trend = ""
    if change is not None:
        if higher_is_better:
            if change > 0.02:
                trend = f" La tendencia mensual es positiva (Δ = {_fmt_change(change)})."
            elif change < -0.02:
                trend = f" La tendencia mensual es negativa (Δ = {_fmt_change(change)}), lo que merece seguimiento."
            else:
                trend = f" El indicador se mantiene estable respecto al mes anterior (Δ = {_fmt_change(change)})."
        else:
            if change > 0.02:
                trend = f" El estrés aumentó respecto al período anterior (Δ = {_fmt_change(change)}); se recomienda seguimiento."
            elif change < -0.02:
                trend = f" El estrés se redujo respecto al período anterior (Δ = {_fmt_change(change)}), tendencia favorable."
            else:
                trend = f" El indicador se mantiene estable respecto al mes anterior (Δ = {_fmt_change(change)})."

    reliability = ""
    if pct_reliable < 50:
        reliability = (
            f" ⚠️ La cobertura de datos fiables es baja ({pct_reliable:.0f}% de los huertos); "
            "los valores son orientativos y pueden estar sesgados por cobertura nubosa."
        )
    elif pct_reliable < 80:
        reliability = f" Cobertura de datos fiables: {pct_reliable:.0f}% (moderada)."

    caveat = (
        f" *{name} ({code}, {direction_note}): valor medio = {_fmt(mean)}; "
        "índice relativo, adimensional.*"
    )

    return (
        f"El {name} ({code}) registró {level} con un valor medio de **{_fmt(mean)}** "
        f"en este período.{trend}{reliability}{caveat}"
    )


def _interp_iep_full(summary: dict[str, Any]) -> str:
    """Full executive-summary paragraph for IEP."""
    mean = summary["mean"]
    change = summary["change"]
    pct_rel = summary["pct_reliable"]
    sc = summary["status_counts"]
    n_total = sc["good"] + sc["watch"] + sc["concern"] + sc["critical"]

    if mean is None:
        return (
            "No se encontraron datos de IEP (Índice de Estado del Palmeral) para este período. "
            "Es posible que el pipeline de cómputo de indicadores no haya completado su ejecución."
        )

    dominant = _status_from_value(mean)
    dominant_es = _STATUS_LABELS_ES.get(dominant, dominant)

    if mean >= 0.70:
        estado = "**buen estado general**"
        recomendacion = "Se recomienda mantener el seguimiento periódico sin necesidad de intervención inmediata."
    elif mean >= 0.50:
        estado = "un **estado de vigilancia**"
        recomendacion = (
            "El palmeral se mantiene dentro de la variabilidad normal, aunque la tendencia "
            "debe monitorizarse mes a mes. Se sugiere revisión presencial de los huertos en alerta."
        )
    elif mean >= 0.30:
        estado = "un **estado de preocupación**"
        recomendacion = (
            "Se detecta un deterioro en uno o más indicadores de base. "
            "Se recomienda inspección de campo prioritaria en los huertos clasificados "
            "como «preocupación» o «crítico»."
        )
    else:
        estado = "un **estado crítico**"
        recomendacion = (
            "⚠️ El conjunto del palmeral muestra señales severas de estrés. "
            "Se recomienda inspección de campo urgente y notificación al servicio "
            "de parques del Ajuntament d'Elx."
        )

    trend = ""
    if change is not None:
        if change > 0.02:
            trend = f" El IEP mejoró **{_fmt_change(change)}** puntos respecto al período anterior."
        elif change < -0.02:
            trend = f" El IEP descendió **{_fmt_change(change)}** puntos respecto al período anterior."
        else:
            trend = " El IEP se mantuvo estable respecto al período anterior."

    reliability_note = ""
    if pct_rel < 60:
        reliability_note = (
            f"\n\n> ⚠️ Solo el {pct_rel:.0f}% de los huertos dispone de datos fiables en este período "
            "(incertidumbre < 0,40). Los resultados tienen mayor incertidumbre de lo habitual; "
            "interprete con cautela."
        )

    return (
        f"El palmeral de Elche presentó {estado} en {_period_label(summary.get('period', ''))}, "
        f"con un IEP medio de **{_fmt(mean)}**{trend} "
        f"De los {n_total} huertos con datos fiables: "
        f"{sc['good']} en buen estado, {sc['watch']} en vigilancia, "
        f"{sc['concern']} en preocupación y {sc['critical']} en estado crítico. "
        f"{recomendacion}"
        f"{reliability_note}"
        "\n\n*Nota: los índices son relativos a las condiciones históricas del palmeral "
        "y están sujetos a incertidumbre derivada de la resolución satelital y la "
        "corrección atmosférica. No sustituyen la inspección directa.*"
    )


def _interp_distribution(sc: dict[str, int], prev_sc: dict[str, int] | None) -> str:
    total = sum(sc.values())
    if total == 0:
        return "No hay datos de distribución de estado para este período."

    worst_pct = round(100 * (sc["concern"] + sc["critical"]) / total, 1)
    text = f"De los {total} huertos analizados, el {100 - worst_pct:.0f}% presenta condiciones "
    text += "favorables o de vigilancia."

    if worst_pct > 30:
        text += (
            f" Un {worst_pct:.0f}% se encuentra en estado de preocupación o crítico, "
            "lo que requiere atención prioritaria."
        )

    if prev_sc:
        prev_total = sum(prev_sc.values())
        if prev_total > 0:
            prev_worst = round(100 * (prev_sc["concern"] + prev_sc["critical"]) / prev_total, 1)
            if worst_pct > prev_worst + 2:
                text += f" La proporción de huertos deteriorados aumentó {worst_pct - prev_worst:.0f} puntos porcentuales respecto al mes anterior."
            elif worst_pct < prev_worst - 2:
                text += f" La proporción de huertos deteriorados mejoró {prev_worst - worst_pct:.0f} puntos porcentuales respecto al mes anterior."

    return text


def _interp_alerts(top_alerts: list[dict], n_total_huertos: int) -> str:
    if not top_alerts:
        return (
            "No se identificaron zonas de alerta prioritaria para este período. "
            "Esto puede indicar condiciones favorables o insuficientes datos históricos "
            "para detectar tendencias de declive."
        )

    n = len(top_alerts)
    needs_v = sum(1 for a in top_alerts if a.get("needs_verification"))
    types: dict[str, int] = {}
    for a in top_alerts:
        t = a.get("alert_type", "")
        types[t] = types.get(t, 0) + 1

    dominant_type = max(types, key=types.get) if types else ""
    dominant_es = _ALERT_TYPE_LABELS_ES.get(dominant_type, dominant_type)

    text = (
        f"Se identificaron **{n} zonas prioritarias** de inspección de campo "
        f"({'%.1f' % (100 * n / n_total_huertos)}% del total de huertos analizados). "
    )
    if dominant_type:
        text += f"El tipo de alerta predominante es **{dominant_es}** ({types[dominant_type]} huertos). "
    if needs_v:
        text += (
            f"{needs_v} de las zonas tienen incertidumbre elevada (≥ 0,40) y "
            "**requieren verificación en campo** antes de tomar decisiones de gestión. "
        )
    text += (
        "\n\nLa tabla siguiente muestra las zonas ordenadas por puntuación de prioridad "
        "(severidad × confianza). Los números en la primera columna se corresponden con "
        "las etiquetas del mapa de alertas."
    )
    return text


def _interp_trend(trend_data: dict[str, list[tuple[str, float]]], period: str) -> str:
    iep_series = trend_data.get("IEP", [])
    n = len(iep_series)
    if n < 2:
        return (
            "No hay suficientes períodos históricos para calcular una tendencia significativa "
            f"(se requieren al menos 2 meses; disponibles: {n}). "
            "Los gráficos de tendencia estarán disponibles a partir del segundo período procesado."
        )
    vals = [v for _, v in iep_series]
    first, last = vals[0], vals[-1]
    overall = last - first
    sign = "mejorado" if overall > 0 else "empeorado"
    n_months = n
    text = (
        f"La serie histórica abarca **{n_months} período(s)** con datos disponibles. "
    )
    if abs(overall) > 0.02:
        text += (
            f"El IEP ha {sign} en **{_fmt_change(overall)}** puntos desde el primer registro "
            f"hasta el período actual."
        )
    else:
        text += "El IEP se ha mantenido relativamente estable a lo largo de la serie."
    text += (
        " Los gráficos muestran la media mensual de los huertos con datos fiables "
        "(incertidumbre < 0,40). Las líneas discontinuas marcan el período de referencia de este boletín."
    )
    return text


def _interp_quality(iep_summary: dict[str, Any]) -> str:
    mean_unc = iep_summary.get("mean_uncertainty")
    pct_rel = iep_summary.get("pct_reliable", 0.0)

    if mean_unc is None:
        return "No hay datos de incertidumbre disponibles para este período."

    if mean_unc < 0.20:
        confidence = "alta"
        qual_note = "Los datos presentan buena calidad general."
    elif mean_unc < 0.40:
        confidence = "moderada"
        qual_note = "La calidad de los datos es aceptable, pero puede haber huertos afectados por cobertura nubosa."
    else:
        confidence = "baja"
        qual_note = (
            "⚠️ La calidad de los datos es baja en este período. "
            "Posibles causas: cobertura nubosa persistente, problemas de corrección atmosférica "
            "o escasez de escenas Sentinel-2/Landsat válidas. "
            "Los resultados de este mes son orientativos."
        )

    return (
        f"La incertidumbre media del IEP es **{_fmt(mean_unc)}** (confianza {confidence}). "
        f"El {pct_rel:.0f}% de los huertos dispone de datos considerados fiables "
        f"(incertidumbre < 0,40). {qual_note}"
    )


# ── Placeholder context ───────────────────────────────────────────────────────


def _placeholder_context(period: str) -> dict[str, Any]:
    """Return a fully-formed context with synthetic values and a placeholder flag."""
    import random
    rng = random.Random(42)

    def _fake_summary(code: str, base: float) -> dict[str, Any]:
        mean = base + rng.uniform(-0.05, 0.05)
        return {
            "code": code,
            "mean": mean, "std": 0.12, "q10": mean - 0.18, "q90": mean + 0.18,
            "mean_uncertainty": 0.24,
            "n_total": 120, "n_reliable": 95, "pct_reliable": 79.2,
            "change": rng.uniform(-0.04, 0.04),
            "prev_mean": mean + rng.uniform(-0.04, 0.04),
            "status_counts": {"good": 42, "watch": 48, "concern": 22, "critical": 8},
            "prev_status_counts": {"good": 38, "watch": 52, "concern": 21, "critical": 9},
            "status_pct": {"good": 35.0, "watch": 40.0, "concern": 18.3, "critical": 6.7},
            "mean_str": _fmt(mean),
            "std_str": "0,120",
            "range_str": _fmt(mean - 0.18) + "–" + _fmt(mean + 0.18),
            "change_str": _fmt_change(rng.uniform(-0.03, 0.03)),
            "mean_uncertainty_str": "0,240",
            "reliability_str": "95/120 (79,2%)",
            "period": period,
        }

    fake_alerts = [
        {
            "rank": i + 1,
            "unit_id": f"HRT-{100 + i:04d}",
            "alert_type": ["VEGETATION_DECLINE", "MOISTURE_STRESS", "THERMAL_STRESS"][i % 3],
            "alert_type_es": list(_ALERT_TYPE_LABELS_ES.values())[i % 4],
            "priority_score": round(0.80 - i * 0.08, 2),
            "severity": round(0.85 - i * 0.06, 2),
            "uncertainty": 0.22,
            "needs_verification": i == 2,
            "n_alerts": 2 - (i // 3),
            "why": "Valor de ejemplo generado por la plantilla.",
            "all_types_es": "Declive vegetativo",
        }
        for i in range(5)
    ]

    period_label = _period_label(period)
    prev = _prev_period(period)
    iep_s = _fake_summary("IEP", 0.58)
    iep_s["period"] = period

    return {
        "is_placeholder": True,
        "period": period, "period_label": period_label,
        "prev_period": prev, "prev_period_label": _period_label(prev),
        "generated_at": datetime.now(timezone.utc).strftime("%d de %B de %Y, %H:%M UTC"),
        "n_huertos": 120, "n_huertos_reliable": 95,
        "pct_reliable": 79.2, "n_low_quality": 25,
        "iep": iep_s,
        "ivp": _fake_summary("IVP", 0.62),
        "ieh": _fake_summary("IEH", 0.44),
        "iet": _fake_summary("IET", 0.38),
        "top_alerts": fake_alerts,
        "n_improved": 8, "n_declined": 12, "n_unchanged": 75,
        "top_improvers": [
            {"unit_id": f"HRT-{200+i:04d}", "change": 0.08 - i*0.02,
             "change_str": _fmt_change(0.08 - i*0.02),
             "curr_status": "buen estado", "prev_status": "vigilancia"}
            for i in range(3)
        ],
        "top_decliners": [
            {"unit_id": f"HRT-{300+i:04d}", "change": -0.07 + i*0.02,
             "change_str": _fmt_change(-0.07 + i*0.02),
             "curr_status": "preocupación", "prev_status": "vigilancia"}
            for i in range(3)
        ],
        "interp_iep": (
            "[PLANTILLA] El palmeral de Elche presentó un **estado de vigilancia** en "
            f"{period_label} con un IEP medio de **0,580**. "
            "*Valor ficticio — ejecutar el pipeline para obtener datos reales.*"
        ),
        "interp_iep_distribution": "[PLANTILLA] Distribución ficticia con fines de ilustración.",
        "interp_ivp": "[PLANTILLA] Texto de IVP de ejemplo.",
        "interp_ieh": "[PLANTILLA] Texto de IEH de ejemplo.",
        "interp_iet": "[PLANTILLA] Texto de IET de ejemplo.",
        "interp_alerts": "[PLANTILLA] Texto de alertas de ejemplo.",
        "interp_trend": "[PLANTILLA] Texto de tendencias de ejemplo.",
        "interp_quality": "[PLANTILLA] Texto de calidad de datos de ejemplo.",
        "trend_data": {
            c: [(f"2024-{m:02d}", 0.55 + (m - 1) * 0.01) for m in range(1, 7)]
            for c in ("IVP", "IEH", "IET", "IEP")
        },
        "fig_trend": None,
        "fig_distribution": None,
        "fig_map_status": None,
        "fig_map_alerts": None,
    }


# ── Real context builder ──────────────────────────────────────────────────────


def _build_context(period: str, data_root: Path) -> dict[str, Any]:
    """Load data and build the Jinja2 template context."""
    import pandas as pd

    indicators_dir = data_root / "data" / "outputs" / "indicators"
    alerts_dir = data_root / "data" / "outputs" / "alerts"
    prev = _prev_period(period)

    # Load indicator DataFrames
    dfs: dict[str, pd.DataFrame] = {}
    prev_dfs: dict[str, pd.DataFrame] = {}
    for code in ("IVP", "IEH", "IET", "IEP"):
        dfs[code] = _load_indicator(indicators_dir, code, period)
        prev_dfs[code] = _load_indicator(indicators_dir, code, prev)

    # Check data availability
    if dfs["IEP"].empty and dfs["IVP"].empty:
        logger.warning("No indicator data found for period %s — using placeholder", period)
        return _placeholder_context(period)

    # Summaries
    summaries: dict[str, dict] = {}
    for code in ("IVP", "IEH", "IET", "IEP"):
        summaries[code] = _indicator_summary(dfs[code], prev_dfs[code], code)
        summaries[code]["period"] = period

    iep = summaries["IEP"]
    ivp = summaries["IVP"]
    ieh = summaries["IEH"]
    iet = summaries["IET"]

    n_total = iep["n_total"]
    n_reliable = iep["n_reliable"]
    pct_reliable = iep["pct_reliable"]
    n_low_quality = n_total - n_reliable

    # Alerts
    top_alerts = _load_alerts(alerts_dir, period)

    # Notable changes (IEP only)
    changes = _notable_changes(dfs["IEP"], prev_dfs["IEP"])

    # Trend (all periods)
    trend_data = _load_trend_data(indicators_dir)

    # Interpretation texts
    interp_iep = _interp_iep_full(iep)
    interp_distribution = _interp_distribution(
        iep["status_counts"],
        iep["prev_status_counts"] if not prev_dfs["IEP"].empty else None,
    )

    now_es = datetime.now(timezone.utc)
    month_num = now_es.month
    generated_str = f"{now_es.day} de {_MONTHS_ES[month_num]} de {now_es.year}, {now_es.strftime('%H:%M')} UTC"

    return {
        "is_placeholder": False,
        "period": period,
        "period_label": _period_label(period),
        "prev_period": prev,
        "prev_period_label": _period_label(prev),
        "generated_at": generated_str,
        "n_huertos": n_total,
        "n_huertos_reliable": n_reliable,
        "pct_reliable": pct_reliable,
        "n_low_quality": n_low_quality,
        # Indicator summaries (template accesses as {{ iep.mean_str }} etc.)
        "iep": iep,
        "ivp": ivp,
        "ieh": ieh,
        "iet": iet,
        # Alerts
        "top_alerts": top_alerts[:10],
        # Notable changes
        "n_improved": changes["n_improved"],
        "n_declined": changes["n_declined"],
        "n_unchanged": changes["n_unchanged"],
        "top_improvers": changes["top_improvers"],
        "top_decliners": changes["top_decliners"],
        # Interpretation (pre-computed prose; template just renders)
        "interp_iep": interp_iep,
        "interp_iep_distribution": interp_distribution,
        "interp_ivp": _interp_indicator("IVP", ivp["mean"], ivp["change"], ivp["pct_reliable"], higher_is_better=True),
        "interp_ieh": _interp_indicator("IEH", ieh["mean"], ieh["change"], ieh["pct_reliable"], higher_is_better=False),
        "interp_iet": _interp_indicator("IET", iet["mean"], iet["change"], iet["pct_reliable"], higher_is_better=False),
        "interp_alerts": _interp_alerts(top_alerts, n_reliable),
        "interp_trend": _interp_trend(trend_data, period),
        "interp_quality": _interp_quality(iep),
        # Trend data (for charts)
        "trend_data": trend_data,
        # Figure paths set later by generate()
        "fig_trend": None,
        "fig_distribution": None,
        "fig_map_status": None,
        "fig_map_alerts": None,
    }


# ── Jinja2 template rendering ─────────────────────────────────────────────────


def _render_template(context: dict[str, Any]) -> str:
    """Render the Jinja2 Markdown template and return the resulting string."""
    try:
        from jinja2 import Environment, FileSystemLoader, StrictUndefined
    except ImportError:
        raise RuntimeError("jinja2 is required: pip install jinja2")

    templates_dir = Path(__file__).parent / "templates"
    env = Environment(
        loader=FileSystemLoader(str(templates_dir)),
        undefined=StrictUndefined,
        keep_trailing_newline=True,
    )
    # Custom filter for %.2f formatting
    env.filters["fmt2"] = lambda v: f"{v:.2f}".replace(".", ",") if v is not None else "N/D"

    template = env.get_template("bulletin.md.j2")
    return template.render(**context)


# ── PDF rendering ─────────────────────────────────────────────────────────────

_PDF_CSS = """
@page { margin: 2.5cm; size: A4; }
body {
    font-family: 'Helvetica Neue', Arial, sans-serif;
    font-size: 11pt; color: #1f2937; line-height: 1.6;
}
h1 { font-size: 18pt; color: #14532d; border-bottom: 2px solid #16a34a; padding-bottom: 8px; }
h2 { font-size: 14pt; color: #15803d; margin-top: 1.5em; }
h3 { font-size: 12pt; color: #1f2937; }
table { border-collapse: collapse; width: 100%; margin: 1em 0; font-size: 9pt; }
th, td { border: 1px solid #d1d5db; padding: 5px 8px; }
th { background: #f0fdf4; font-weight: 600; }
img { max-width: 100%; height: auto; margin: 0.5em 0; page-break-inside: avoid; }
blockquote {
    border-left: 4px solid #fcd34d; background: #fffbeb;
    padding: 8px 14px; margin: 1em 0;
}
code { background: #f3f4f6; padding: 1px 4px; border-radius: 3px; font-size: 9pt; }
pre { background: #f3f4f6; padding: 10px; border-radius: 4px; overflow-x: auto; }
"""


def _try_render_pdf(md_path: Path, out_dir: Path) -> Path | None:
    """Attempt PDF conversion; return path on success, None on failure."""
    pdf_path = out_dir / (md_path.stem + ".pdf")
    md_content = md_path.read_text(encoding="utf-8")

    # Strategy 1: markdown + weasyprint (pure Python)
    try:
        import markdown
        import weasyprint

        html = markdown.markdown(
            md_content,
            extensions=["tables", "fenced_code", "nl2br", "sane_lists"],
        )
        full_html = f"""<!DOCTYPE html>
<html lang="es"><head><meta charset="utf-8">
<title>Boletín del Palmeral</title></head>
<body>{html}</body></html>"""
        css = weasyprint.CSS(string=_PDF_CSS)
        weasyprint.HTML(string=full_html, base_url=str(out_dir)).write_pdf(
            str(pdf_path), stylesheets=[css]
        )
        logger.info("PDF written via weasyprint: %s", pdf_path)
        return pdf_path
    except ImportError:
        logger.debug("weasyprint/markdown not available; trying pandoc")
    except Exception:
        logger.warning("weasyprint PDF render failed", exc_info=True)

    # Strategy 2: pandoc (system binary)
    import subprocess
    pandoc_bin = shutil.which("pandoc")
    if pandoc_bin:
        try:
            result = subprocess.run(
                [
                    pandoc_bin, str(md_path),
                    "-o", str(pdf_path),
                    "--pdf-engine=xelatex",
                    "-V", "geometry:margin=2.5cm",
                    "-V", "lang=es",
                    "--standalone",
                ],
                capture_output=True,
                timeout=120,
            )
            if result.returncode == 0 and pdf_path.exists():
                logger.info("PDF written via pandoc: %s", pdf_path)
                return pdf_path
            logger.warning("pandoc exited %d: %s", result.returncode, result.stderr.decode())
        except Exception:
            logger.warning("pandoc PDF render failed", exc_info=True)
    else:
        logger.debug("pandoc not found in PATH")

    logger.info(
        "PDF conversion skipped — install 'weasyprint' + 'markdown' or 'pandoc' for PDF output."
    )
    return None


# ── Main entry point ──────────────────────────────────────────────────────────


def generate(period: str, data_root: Path | None = None) -> dict[str, Path]:
    """
    Generate the bulletin for *period* and return a dict of output paths.

    Parameters
    ----------
    period : str
        Reference month in YYYY-MM format.
    data_root : Path | None
        Project root (auto-detected if None).

    Returns
    -------
    dict with keys: ``markdown``, ``pdf`` (optional), ``figures_dir``.
    """
    if data_root is None:
        data_root = _detect_data_root()
    logger.info("Generating bulletin for period %s (data root: %s)", period, data_root)

    # ── Output directories ────────────────────────────────────────────────────
    reports_dir = data_root / "reports" / period
    report_figs_dir = reports_dir / "figures"
    archive_figs_dir = data_root / "data" / "outputs" / "bulletins" / period / "figures"
    for d in (report_figs_dir, archive_figs_dir):
        d.mkdir(parents=True, exist_ok=True)

    # ── Build context ─────────────────────────────────────────────────────────
    context = _build_context(period, data_root)
    indicators_dir = data_root / "data" / "outputs" / "indicators"

    # ── Generate charts ───────────────────────────────────────────────────────
    from palmeral.bulletin import charts as _charts

    trend_path = _charts.plot_trend_chart(
        context["trend_data"], period,
        output_path=report_figs_dir / "trend_chart.png",
    )
    if trend_path:
        shutil.copy2(trend_path, archive_figs_dir / trend_path.name)
        context["fig_trend"] = f"figures/{trend_path.name}"

    dist_path = _charts.plot_status_distribution(
        status_counts=context["iep"]["status_counts"],
        prev_status_counts=context["iep"].get("prev_status_counts"),
        period_label=context["period_label"],
        prev_period_label=context.get("prev_period_label"),
        output_path=report_figs_dir / "status_distribution.png",
    )
    if dist_path:
        shutil.copy2(dist_path, archive_figs_dir / dist_path.name)
        context["fig_distribution"] = f"figures/{dist_path.name}"

    # ── Generate maps ─────────────────────────────────────────────────────────
    from palmeral.bulletin import maps as _maps

    gpkg_path = indicators_dir / f"IEP_{period}_huertos.gpkg"

    map_status_path = _maps.plot_status_map(
        gpkg_path=gpkg_path,
        period=period,
        output_path=report_figs_dir / "map_status.png",
    )
    if map_status_path:
        shutil.copy2(map_status_path, archive_figs_dir / map_status_path.name)
        context["fig_map_status"] = f"figures/{map_status_path.name}"

    if context["top_alerts"]:
        map_alert_path = _maps.plot_alert_map(
            gpkg_path=gpkg_path,
            top_alerts=context["top_alerts"][:8],
            period=period,
            output_path=report_figs_dir / "map_alerts.png",
        )
        if map_alert_path:
            shutil.copy2(map_alert_path, archive_figs_dir / map_alert_path.name)
            context["fig_map_alerts"] = f"figures/{map_alert_path.name}"

    # ── Render Markdown ───────────────────────────────────────────────────────
    md_content = _render_template(context)
    md_path = reports_dir / f"bulletin_{period}.md"
    md_path.write_text(md_content, encoding="utf-8")
    logger.info("Markdown bulletin written to %s", md_path)

    # ── Optional PDF ─────────────────────────────────────────────────────────
    pdf_path = _try_render_pdf(md_path, reports_dir)

    result: dict[str, Path] = {"markdown": md_path, "figures_dir": report_figs_dir}
    if pdf_path:
        result["pdf"] = pdf_path
    return result


# ── CLI ───────────────────────────────────────────────────────────────────────


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Generate a monthly bulletin for the Palmeral de Elche.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  python -m palmeral.bulletin.generate --period 2024-06
  python -m palmeral.bulletin.generate --period 2024-06 --data-root /srv/palmeral
  python -m palmeral.bulletin.generate --period 2024-06 --placeholder
  palmeral-bulletin --period 2024-06

The bulletin is always written as Markdown.  PDF output requires either:
  - pip install weasyprint markdown
  - or pandoc + xelatex available in PATH
""",
    )
    parser.add_argument(
        "--period",
        required=True,
        metavar="YYYY-MM",
        help="Reference month (e.g. 2024-06).",
    )
    parser.add_argument(
        "--data-root",
        default=None,
        metavar="PATH",
        help="Project root directory (auto-detected if omitted).",
    )
    parser.add_argument(
        "--placeholder",
        action="store_true",
        help="Force placeholder mode even if data exists (for template testing).",
    )
    parser.add_argument(
        "--verbose", "-v",
        action="store_true",
        help="Enable DEBUG logging.",
    )
    return parser.parse_args()


def main() -> None:
    args = _parse_args()

    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(asctime)s %(levelname)-8s %(name)s — %(message)s",
        datefmt="%H:%M:%S",
        stream=sys.stderr,
    )

    # Validate period
    if not re.match(r"^\d{4}-(0[1-9]|1[0-2])$", args.period):
        sys.exit(f"Error: period must be YYYY-MM (e.g. 2024-06), got: {args.period!r}")

    data_root = Path(args.data_root).resolve() if args.data_root else _detect_data_root()

    if args.placeholder:
        # Inject placeholder into context before normal flow
        period = args.period
        reports_dir = data_root / "reports" / period
        report_figs_dir = reports_dir / "figures"
        report_figs_dir.mkdir(parents=True, exist_ok=True)

        from palmeral.bulletin import charts as _charts
        ctx = _placeholder_context(period)

        trend_path = _charts.plot_trend_chart(
            ctx["trend_data"], period,
            output_path=report_figs_dir / "trend_chart.png",
        )
        if trend_path:
            ctx["fig_trend"] = f"figures/{trend_path.name}"

        dist_path = _charts.plot_status_distribution(
            ctx["iep"]["status_counts"], ctx["iep"]["prev_status_counts"],
            ctx["period_label"], ctx.get("prev_period_label"),
            output_path=report_figs_dir / "status_distribution.png",
        )
        if dist_path:
            ctx["fig_distribution"] = f"figures/{dist_path.name}"

        md_content = _render_template(ctx)
        md_path = reports_dir / f"bulletin_{period}.md"
        md_path.write_text(md_content, encoding="utf-8")
        print(f"[placeholder] Markdown: {md_path}")
        return

    try:
        result = generate(args.period, data_root=data_root)
    except Exception:
        logger.exception("Bulletin generation failed")
        sys.exit(1)

    # ── Print summary ─────────────────────────────────────────────────────────
    print(f"\nBoletín generado para el período {args.period}")
    print(f"  Markdown : {result['markdown']}")
    if "pdf" in result:
        print(f"  PDF      : {result['pdf']}")
    else:
        print("  PDF      : (no disponible — instale weasyprint+markdown o pandoc)")
    print(f"  Figuras  : {result['figures_dir']}/")


if __name__ == "__main__":
    main()
