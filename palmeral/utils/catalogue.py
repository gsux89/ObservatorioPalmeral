"""
palmeral.utils.catalogue
========================
Read and validate data/catalogue.yaml against a Pydantic schema.

Quick usage
-----------
    from palmeral.utils.catalogue import load_catalogue, get_now, get_by_indicator

    cat = load_catalogue()
    for entry in get_now(cat):
        print(entry.id, entry.format, entry.path_pattern)

CLI
---
    python -m palmeral.utils.catalogue           # print full summary
    python -m palmeral.utils.catalogue --status later
    python -m palmeral.utils.catalogue --indicator IVP
"""

from __future__ import annotations

import argparse
import sys
from enum import Enum
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, Field, field_validator

# IndicatorCode is the canonical enum for indicator codes; import to reuse
# its validation logic rather than duplicating the allowed values.
from palmeral.schemas import IndicatorCode

_ROOT = Path(__file__).resolve().parents[2]
CATALOGUE_FILE = _ROOT / "data" / "catalogue.yaml"

# ── Catalogue schema ──────────────────────────────────────────────────────────


class DatasetType(str, Enum):
    eo_source = "eo_source"
    climate = "climate"
    ancillary = "ancillary"
    processed = "processed"
    output = "output"


class DatasetStatus(str, Enum):
    now = "now"
    later = "later"


class CatalogueEntry(BaseModel):
    """Schema for one entry in data/catalogue.yaml."""

    id: str = Field(..., min_length=1, description="Unique kebab-case dataset identifier.")
    title: str = Field(..., description="Short human-readable title.")
    description: str = Field(..., description="One-sentence description.")
    type: DatasetType = Field(..., description="Dataset category.")
    source: str = Field(..., description="Data provider or upstream dataset id.")
    source_url: str | None = Field(default=None, description="Canonical download URL.")
    format: str = Field(..., description="File format: COG | GeoPackage | Parquet | …")
    cadence: Literal["monthly", "annual", "static", "on-demand"] = Field(
        ..., description="Temporal update frequency."
    )
    spatial_unit: str = Field(..., description="What each feature / pixel represents.")
    path_pattern: str = Field(
        ...,
        description=(
            "File path template relative to the project root. "
            "Use {YYYY-MM} as a period placeholder for time-varying datasets."
        ),
    )
    indicator_codes: list[str] = Field(
        default_factory=list,
        description="Indicator codes (IVP, IEH, IET, IEP) this dataset contributes to.",
    )
    license: str = Field(..., description="Licence name or SPDX expression.")
    license_url: str | None = Field(default=None, description="URL to licence text.")
    status: DatasetStatus = Field(
        ..., description="Pipeline status: 'now' (v1 scope) or 'later' (deferred)."
    )
    notes: str = Field(default="", description="Caveats, access notes, known issues.")

    @field_validator("indicator_codes", mode="before")
    @classmethod
    def _validate_codes(cls, v: list[str]) -> list[str]:
        valid = {e.value for e in IndicatorCode}
        unknown = [c for c in v if c not in valid]
        if unknown:
            raise ValueError(
                f"Unknown indicator code(s) {unknown}. Valid codes: {sorted(valid)}"
            )
        return v


class Catalogue(BaseModel):
    """Top-level catalogue container matching the structure of data/catalogue.yaml."""

    version: str = Field(default="1.0")
    datasets: list[CatalogueEntry]

    @property
    def ids(self) -> list[str]:
        """Return all dataset IDs."""
        return [e.id for e in self.datasets]

    def __len__(self) -> int:
        return len(self.datasets)

# ── I/O ───────────────────────────────────────────────────────────────────────


def load_catalogue(path: Path | str | None = None) -> Catalogue:
    """
    Load and validate data/catalogue.yaml (or a custom path).

    Parameters
    ----------
    path : Path | str | None
        Override the default catalogue path.  Useful in tests.

    Returns
    -------
    Catalogue
        Validated catalogue model.

    Raises
    ------
    FileNotFoundError
        If the catalogue file does not exist.
    pydantic.ValidationError
        If the YAML content does not match the schema.
    """
    catalogue_path = Path(path) if path else CATALOGUE_FILE

    if not catalogue_path.exists():
        raise FileNotFoundError(
            f"Catalogue not found at {catalogue_path}.\n"
            "Ensure data/catalogue.yaml exists in the project root, or pass an "
            "explicit path to load_catalogue()."
        )

    with catalogue_path.open(encoding="utf-8") as fh:
        raw = yaml.safe_load(fh)

    return Catalogue.model_validate(raw)

# ── Filters ───────────────────────────────────────────────────────────────────


def get_now(catalogue: Catalogue) -> list[CatalogueEntry]:
    """Return all entries with status == 'now' (in v1 scope)."""
    return [e for e in catalogue.datasets if e.status == DatasetStatus.now]


def get_later(catalogue: Catalogue) -> list[CatalogueEntry]:
    """Return all entries with status == 'later' (deferred to a future phase)."""
    return [e for e in catalogue.datasets if e.status == DatasetStatus.later]


def get_by_indicator(catalogue: Catalogue, code: str) -> list[CatalogueEntry]:
    """
    Return all entries that contribute to a given indicator code.

    Parameters
    ----------
    catalogue : Catalogue
    code : str
        One of 'IVP', 'IEH', 'IET', 'IEP'.
    """
    valid = {e.value for e in IndicatorCode}
    if code not in valid:
        raise ValueError(f"Unknown indicator code '{code}'. Valid: {sorted(valid)}")
    return [e for e in catalogue.datasets if code in e.indicator_codes]


def get_by_type(catalogue: Catalogue, dataset_type: str) -> list[CatalogueEntry]:
    """Return all entries of a given type ('eo_source', 'climate', 'ancillary', …)."""
    return [e for e in catalogue.datasets if e.type == dataset_type]


def get_by_id(catalogue: Catalogue, dataset_id: str) -> CatalogueEntry:
    """
    Look up a single entry by its id.

    Raises
    ------
    KeyError
        If no entry with that id exists.
    """
    for entry in catalogue.datasets:
        if entry.id == dataset_id:
            return entry
    raise KeyError(
        f"No catalogue entry with id '{dataset_id}'. "
        f"Available: {catalogue.ids}"
    )

# ── Summary ───────────────────────────────────────────────────────────────────


def print_summary(catalogue: Catalogue, *, status_filter: str | None = None) -> None:
    """Print a human-readable summary of the catalogue to stdout."""
    now_entries = get_now(catalogue)
    later_entries = get_later(catalogue)

    print(f"Catalogue v{catalogue.version} — {len(catalogue)} datasets total")
    print(f"  Active (now):  {len(now_entries)}")
    print(f"  Deferred (later): {len(later_entries)}")

    sections: list[tuple[str, list[CatalogueEntry]]] = []
    if status_filter in (None, "now"):
        sections.append(("Active datasets (v1 scope)", now_entries))
    if status_filter in (None, "later"):
        sections.append(("Deferred datasets (post-v1)", later_entries))

    for header, entries in sections:
        print(f"\n{header}:")
        for entry in entries:
            codes = (
                f"  [{', '.join(entry.indicator_codes)}]"
                if entry.indicator_codes
                else ""
            )
            print(f"  {entry.id:<30} {entry.type.value:<12} {entry.format:<12}{codes}")
            if entry.notes and status_filter:
                # Show notes only in filtered (single-section) mode
                note_preview = entry.notes.strip().replace("\n", " ")[:80]
                print(f"    └─ {note_preview}")

# ── CLI ───────────────────────────────────────────────────────────────────────


def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="python -m palmeral.utils.catalogue",
        description="Validate and summarise data/catalogue.yaml.",
    )
    parser.add_argument(
        "--status",
        choices=["now", "later"],
        default=None,
        help="Filter output by dataset status.",
    )
    parser.add_argument(
        "--indicator",
        choices=[e.value for e in IndicatorCode],
        default=None,
        metavar="CODE",
        help="Filter by indicator code (IVP, IEH, IET, IEP).",
    )
    parser.add_argument(
        "--type",
        dest="dataset_type",
        choices=[e.value for e in DatasetType],
        default=None,
        help="Filter by dataset type.",
    )
    parser.add_argument(
        "--catalogue",
        type=Path,
        default=None,
        metavar="PATH",
        help="Override the catalogue file path.",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> None:
    """CLI entry point: python -m palmeral.utils.catalogue [options]."""
    args = _parse_args(argv)

    try:
        cat = load_catalogue(args.catalogue)
    except (FileNotFoundError, Exception) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        sys.exit(1)

    if args.indicator:
        entries = get_by_indicator(cat, args.indicator)
        print(f"Datasets contributing to {args.indicator} ({len(entries)} found):")
        for e in entries:
            status_tag = "[NOW]" if e.status == "now" else "[LATER]"
            print(f"  {status_tag} {e.id} — {e.title}")
        return

    if args.dataset_type:
        entries = get_by_type(cat, args.dataset_type)
        print(f"Datasets of type '{args.dataset_type}' ({len(entries)} found):")
        for e in entries:
            status_tag = "[NOW]" if e.status == "now" else "[LATER]"
            print(f"  {status_tag} {e.id} — {e.title}")
        return

    print_summary(cat, status_filter=args.status)


if __name__ == "__main__":
    main()
