"""
palmeral.bulletin
=================
Generate monthly HTML (and optionally PDF) bulletins from processed indicators.

A bulletin summarises the state of the Palmeral for a given month:
- Overall status (green / amber / red per indicator).
- Map thumbnails per indicator.
- Top-N huertos by stress rank.
- Data quality and coverage notes.
- Plain-language interpretation (template-driven, not AI-generated in v1).

Outputs are written to data/outputs/bulletins/ as standalone HTML files,
suitable for email distribution or embedding in the web dashboard.

Templates live in palmeral/bulletin/templates/ (Jinja2).

TODO: implement generate.py   — orchestrate bulletin generation for a given month
TODO: implement charts.py     — matplotlib chart rendering to PNG
TODO: implement maps.py       — static map thumbnail generation
TODO: implement templates/    — Jinja2 HTML templates
TODO: implement pdf.py        — optional HTML → PDF via weasyprint (later)
"""
