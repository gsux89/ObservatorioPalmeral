# User Guide

**Observatorio del Palmeral de Elche** — how to read the dashboard, understand
the indicators, interpret alerts responsibly, submit citizen observations, and
download data.

This guide is for **citizens, educators, grove technicians, and heritage
managers** — no satellite-imagery experience is needed.

> **Important caveat:** all indicators are estimates derived from satellite
> imagery.  They are decision-support tools, not certified measurements.
> Always confirm with a field visit before taking action based on an alert.

---

## Table of contents

1. [Opening the dashboard](#1-opening-the-dashboard)
2. [Reading the map](#2-reading-the-map)
3. [What the colours mean](#3-what-the-colours-mean)
4. [The four indicators — plain language](#4-the-four-indicators--plain-language)
5. [Using the time slider](#5-using-the-time-slider)
6. [Clicking on a huerto — the detail panel](#6-clicking-on-a-huerto--the-detail-panel)
7. [Understanding alerts](#7-understanding-alerts)
8. [Submitting a citizen observation](#8-submitting-a-citizen-observation)
9. [Downloading data](#9-downloading-data)
10. [Reading the monthly bulletin](#10-reading-the-monthly-bulletin)
11. [Known limitations and data gaps](#11-known-limitations-and-data-gaps)
12. [Contact and feedback](#12-contact-and-feedback)

---

## 1. Opening the dashboard

Open the URL provided by your administrator (typically
`https://<your-domain>/` or `http://localhost:3000` for a local installation).

The dashboard loads with the Palmeral map centred on Elche.  No account or
login is required to view the map, time-series charts, or alerts.

```
[Screenshot placeholder: full dashboard on first load — map centred on the
Palmeral, indicator selector in the top-left, legend in the bottom-left,
time slider at the bottom]
```

---

## 2. Reading the map

The main view is an interactive map showing the **individual orchards**
(*huertos*) of the Palmeral.  Each huerto is drawn as a coloured polygon.

### Panning and zooming

- **Pan:** click and drag.
- **Zoom in/out:** scroll wheel, pinch-to-zoom on a touchscreen, or the +/− buttons.
- **Reset view:** double-click the Palmeral logo in the top-left.

### Layers

The layer selector (top-right of the map) lets you switch between:

| Layer | What it shows |
|-------|--------------|
| **IEP** (default) | Overall grove state — combines all three indicators |
| **IVP** | Vegetation vitality — how green and healthy each huerto is |
| **IEH** | Water stress — how dry or drought-stressed the canopy is |
| **IET** | Thermal stress — how unusually hot each huerto is |

You can also toggle the **citizen observations** layer to see field reports
submitted by members of the public.

```
[Screenshot placeholder: layer selector open, IVP selected, showing the
map with green/amber/red huertos]
```

---

## 3. What the colours mean

### IEP — Overall grove state

The IEP colour scale runs from **red** (critical) through **amber** to
**green** (good).

| Colour | Label | IEP score | What it means |
|--------|-------|-----------|---------------|
| 🟢 Dark green | Good | ≥ 0.70 | Thriving — no action needed |
| 🟡 Yellow-green | Watch | 0.50 – 0.70 | Within normal range — keep monitoring |
| 🟠 Amber | Concern | 0.30 – 0.50 | Degraded — schedule a field inspection |
| 🔴 Red | Critical | < 0.30 | Failing — field response needed urgently |
| ⬜ Light grey | No data | — | Cloud cover or missing data this month |

### IVP, IEH, IET

The component indicators use the same colour ramp, but the direction differs:

- **IVP (vitality):** green = healthy canopy, red = dead or very stressed.
- **IEH (water stress):** green = well-watered, red = severe drought stress.
- **IET (thermal stress):** green = normal temperature, red = critically hot.

```
[Screenshot placeholder: legend panel expanded, showing the colour gradient
with labels]
```

---

## 4. The four indicators — plain language

### IVP — Índice de Vitalidad del Palmeral (Vitality)

**What it asks:** *How healthy is this palm canopy right now?*

IVP combines three satellite signals:

1. **How green the canopy is** — measured by how much near-infrared light
   the leaves reflect (NDVI).  Healthy palms are very green and reflective.
2. **Whether it is greener or drier than usual** — compared with the same
   huerto's average over the past three years.  A sudden drop from normal
   is a warning sign even if the absolute level is still acceptable.
3. **Leaf water content** — measured by short-wave infrared light (NDMI).
   Well-hydrated leaves absorb more SWIR; dry leaves reflect more.

A high IVP (green) means the canopy is actively growing and well-hydrated.
A low IVP (red) means the canopy is sparse, yellowing, or desiccated.

> **Seasonal note:** IVP is naturally lower in late summer when palms
> reduce water use during peak heat.  A single amber month in August is
> normal; amber for three consecutive months is a concern.

---

### IEH — Índice de Estrés Hídrico (Water Stress)

**What it asks:** *Is this huerto under water stress?*

IEH fuses satellite canopy-moisture signals with regional weather data:

- Leaf water content (NDMI, from satellite) — 30 % of the score
- Red-edge chlorophyll depletion (early drought sign, from satellite) — 20 %
- Regional rainfall deficit vs. the 1991–2020 average — 30 %
- Regional soil moisture deficit — 20 %

High IEH (red) means the canopy looks dry **and** the wider region has had
a precipitation or soil-moisture deficit.

> **Important:** the precipitation and soil-moisture components are the same
> for every huerto in the Palmeral (the satellite data that measures them is
> at ~9 km resolution and covers the entire grove in a single pixel).
> Differences in IEH between neighbouring huertos reflect different canopy
> water content as seen from the satellite, not locally different rainfall.

---

### IET — Índice de Estrés Térmico (Thermal Stress)

**What it asks:** *Is this huerto unusually hot?*

IET measures Land Surface Temperature (LST) from the Landsat 8/9 satellite
and compares it two ways:

1. **Spatial comparison:** how much hotter is this huerto compared with the
   average of all huertos in the Palmeral this month?
2. **Temporal comparison:** how much hotter is this huerto compared with its
   own 36-month history for the same calendar month?

A huerto with high IET (red) is an anomalous heat island — it is running
hotter than its neighbours *and* hotter than its own past temperature.  This
can indicate loss of canopy cover (palms no longer shading the soil), reduced
transpiration due to water stress, or proximity to paved surfaces.

> **Resolution caveat:** the Landsat thermal sensor resolves details at
> approximately 100 m.  For small huertos (less than roughly 100 × 100 m),
> the temperature reading includes surrounding land — walls, roads, or
> adjacent plots — not just the palm canopy.  Treat IET for small huertos
> as indicative, not precise.

---

### IEP — Índice de Estado del Palmeral (Overall State)

**What it asks:** *What is the overall health state of this huerto?*

IEP is the summary indicator.  It combines IVP, IEH, and IET:

- IVP contributes **40 %** (vitality is the primary health signal)
- IEH contributes **35 %** (water stress dominates in this arid climate)
- IET contributes **25 %** (thermal stress is secondary but important)

Because IEH and IET are stress measures (higher = worse), they are
mathematically inverted before combining: a well-watered, cool-temperature
huerto scores high on IEP.

**The status label** (good / watch / concern / critical) is what appears on
the map and in alerts.  Think of it as a traffic-light for each orchard.

---

## 5. Using the time slider

The time slider at the bottom of the map controls which **month** is
displayed.  Each position represents one calendar month (for example,
`June 2024`).

```
[Screenshot placeholder: time slider at bottom showing a timeline from
Jan 2024 to current month, with current position marker and play button]
```

- **Drag the handle** to jump to a specific month.
- **Click the ◀ ▶ arrows** to step back or forward one month at a time.
- **Click ▶ Play** to animate through months in sequence.

The map colours, alert count, and detail panel all update when you move the
slider.

**No data for a month** means cloud cover was too high that month for the
satellite to see the ground, or the pipeline has not yet run for that period.
Huertos with no data appear in light grey.

---

## 6. Clicking on a huerto — the detail panel

Click any huerto on the map to open the **detail panel** on the right side
of the screen.

```
[Screenshot placeholder: detail panel open for a selected huerto, showing
IEP score, status badge, time-series chart for IVP, and component scores]
```

The panel shows:

### Current period at a glance

| Field | Meaning |
|-------|---------|
| Huerto ID | Stable identifier for this orchard |
| IEP score | Numeric score 0–1 and status label |
| Uncertainty | How confident the system is (0 = fully reliable, 1 = unusable) |
| Valid pixels | How many satellite pixels contributed to this reading |

A grey `~` or `needs verification` badge means the reading this month is
uncertain — likely due to cloud cover.  Treat it as provisional until the
next clear-sky month confirms the trend.

### Component scores

Three small bars show IVP, IEH, and IET individually.  This lets you see
*why* a huerto has a particular IEP:

- If only IEH is red but IVP is green → the canopy looks healthy but the
  region is in a rainfall deficit.  Confirm irrigation status.
- If IVP is red and IEH is also red → canopy is visibly degraded *and*
  water-stressed.  Likely serious; field inspection recommended.
- If only IET is red → this huerto is unusually hot.  Could be bare soil
  after crown loss, proximity to pavement, or a heat dome event.

### Time-series chart

The chart below the scores shows the selected indicator's evolution over
all processed months.  Grey shading indicates uncertain periods.

---

## 7. Understanding alerts

The **alerts panel** (tab at the top of the right sidebar, or a dedicated
Alerts page) lists huertos that have exceeded a concern threshold this month.

```
[Screenshot placeholder: alerts panel showing a ranked list of huertos
with alert type badge, severity bar, and verification flag]
```

### Alert types

| Alert | Triggered when |
|-------|---------------|
| **Vegetation decline** | IVP has dropped ≥ 0.10 over the past 3 months, with a sustained downward slope |
| **Thermal stress** | IET ≥ 0.65 (huerto is significantly hotter than its own history and peers) |
| **Moisture stress** | IEH ≥ 0.60 (canopy is significantly water-stressed) |
| **Composite critical** | IEP ≤ 0.35 (overall state is critical across multiple indicators) |

### Priority score

Alerts are ranked by **priority score = severity × confidence**.  Severity
measures how far beyond the threshold the indicator is; confidence is
1 minus the uncertainty.  A very severe alert from a cloudy month ranks
lower than a moderate alert from a cloud-free month.

### The "Needs verification" flag

An alert marked ⚠ **Needs verification** was triggered this month but the
underlying indicator has high uncertainty (likely due to cloud cover or very
few valid pixels).  **Do not dispatch a field team based solely on a
needs-verification alert** — wait for the next clear-sky month to confirm,
or do a quick visual check first if the huerto is accessible.

### What to do when you see an alert

1. **Check the uncertainty** — if it is above 0.40 or the alert says
   "needs verification", it may be a cloud artefact.  Compare with the
   previous clear month.
2. **Look at the time-series** — a single bad month is less concerning than
   a three-month declining trend.
3. **Check neighbouring huertos** — if all huertos in a zone are red on the
   same month, the cause is likely regional (drought, heat wave) rather than
   a problem specific to one orchard.
4. **Field verification** — for any alert you plan to act on, visit the
   huerto and confirm the condition on the ground before deciding on
   intervention.

---

## 8. Submitting a citizen observation

> **Note:** citizen observation submission requires a full-stack deployment
> with a live backend (see `docs/deployment.md` — Option B or C).  The
> static GitHub Pages version shows an explanatory notice instead.

Anyone can submit a field observation from the map.  These observations are
reviewed by a moderator before they appear publicly.

### How to submit

1. **Navigate to the location** on the map where you observed something.
2. **Click the + button** (Floating Action Button, bottom-right of the map).
3. **Click on the map** to drop a marker at the exact location.
4. **Fill in the form:**

```
[Screenshot placeholder: observation submission form with category dropdown,
description text area, and submit button]
```

| Field | Options / guidance |
|-------|--------------------|
| Category | `damage` — visible physical damage to palms or walls; `disease` — signs of disease or pests; `general` — general observation or question |
| Description | Describe what you see in as much detail as possible: which fronds are affected, approximate number of palms, any visible signs (yellowing, browning, fallen fronds, unusual insect activity) |

5. **Submit** — you will receive a confirmation and a reference number.

### What happens next

Your observation is sent to a moderator for review.  It will appear on the
public map once validated.  Observations can be:

- **Validated** — confirmed as genuine and shown on the map.
- **Linked** — validated and associated with a specific huerto (the most
  useful outcome for management).
- **Rejected** — if it is a duplicate, spam, or clearly outside the area.

Validated observations are displayed as small markers on the map.  Click one
to see its description and date.

---

## 9. Downloading data

### Indicator data (GeoJSON and CSV)

The **Downloads** panel appears in the bottom of the detail panel when a
huerto is selected, or in the toolbar when no huerto is selected.

```
[Screenshot placeholder: downloads section showing GeoJSON and CSV buttons
below the indicator cards]
```

| Button | What you get |
|--------|-------------|
| **GeoJSON** | The full per-huerto spatial layer for the selected indicator and period — includes geometry and all computed scores.  Open in QGIS or any GIS tool. |
| **CSV** | The same data without geometry — one row per huerto, easy to open in Excel or LibreOffice Calc. |
| **Alerts CSV** | Priority-ranked alert table for the selected month (requires full-stack deployment; not available in static mode). |

### Field names in the CSV

| Column | Meaning |
|--------|---------|
| `unit_id` | Huerto identifier |
| `period` | Month (YYYY-MM) |
| `indicator_code` | IVP, IEH, IET, or IEP |
| `value` | Score from 0 to 1 |
| `uncertainty` | 0 = reliable, 1 = unusable |
| `is_reliable` | `true` when uncertainty < 0.40 |
| `n_valid_pixels` | How many satellite pixels contributed |

### API access

If you need data programmatically, a full REST API is available when the
backend is running.  Interactive documentation is at `/docs` (Swagger UI)
and `/redoc`.  See `docs/developer-guide.md` for endpoint reference.

---

## 10. Reading the monthly bulletin

A monthly bulletin summarising the grove's condition is generated by the
pipeline and can be linked from the dashboard or distributed by email.

The bulletin includes:

- **Executive summary:** a one-paragraph plain-language status update.
- **Status table:** IEP and status label for every huerto.
- **Priority zones:** the top-ranked huertos for field inspection this month.
- **Maps:** colour-coded maps of IVP, IEH, IET, and IEP.
- **Time-series charts:** for each indicator, grove-wide monthly evolution.
- **Climate context:** regional precipitation and temperature anomaly vs. the
  1991–2020 climatological baseline.
- **Data quality notes:** months or huertos with elevated uncertainty.

The bulletin is in Markdown format and can be converted to PDF with Pandoc
or read directly in any Markdown viewer.

```
[Screenshot placeholder: first page of the monthly bulletin showing the
executive summary, status table, and IEP map]
```

---

## 11. Known limitations and data gaps

**This platform is a monitoring and decision-support tool, not an
authoritative measurement system.**  Please read the full
[limitations document](limitations.md) before making management decisions
based on indicator values.

Key points to keep in mind:

- **Cloud cover** in winter months (November–February) can produce
  missing data or uncertain readings.  Huertos in light grey on the map
  have no reliable data for that month.
- **Small huertos** (less than ~50 × 50 m) have fewer satellite pixels and
  are more affected by mixed-pixel effects from adjacent roads or bare soil.
  Their indicators carry higher uncertainty.
- **Thermal readings (IET)** have an effective resolution of ~100 m, much
  larger than most huertos.  Do not compare IET between neighbouring
  small huertos as if the values were independent.
- **A single alert is a hypothesis, not a diagnosis.** Field confirmation
  is always required before intervening.
- **The system has not yet been validated** against ground-truth field
  measurements.  Alert thresholds are initial estimates and will be
  refined as operational experience accumulates.

---

## 12. Contact and feedback

- **Report a problem with the dashboard or data:** open an issue at
  github.com/gsux89/ObservatorioPalmeral/issues
- **Report a field observation:** use the citizen observation form on the map
  (see §8 above).
- **Request a bulletin or custom data extract:** contact the project team via
  the repository.

For general questions about the Palmeral de Elche UNESCO site:
- Ajuntament d'Elx: www.elx.es
- UNESCO World Heritage: whc.unesco.org/en/list/930
