# User Types — Observatorio del Palmeral de Elche

> Four primary users for v1. Real users will blur across these profiles.
> The platform gives indicators, not ground truth — all personas must understand this.

---

## 1. Municipal Technician (Tècnic/a Municipal)

**Role:** Staff at the Ajuntament d'Elx responsible for green infrastructure, UNESCO site management, or environmental monitoring.

**Goals:**
- Detect deteriorating huertos before a field visit is needed.
- Produce periodic reports for elected officials or UNESCO bodies.
- Justify budget requests with documented evidence of stress trends.

**What they need:**
- Reliable, timestamped monthly data per huerto.
- Export (CSV or PDF) for use in internal reporting.
- Clear confidence labels so they can defend the data if questioned.

**Example task:**
> "I want to check whether the huertos in the northern sector showed higher heat stress last summer compared to the previous two years, and flag the three worst-performing ones for field inspection."

---

## 2. Researcher / Environmental Scientist

**Role:** Academic or NGO researcher studying palm ecology, urban heat, or Mediterranean drought.

**Goals:**
- Access longitudinal indicator data without building their own EO pipeline.
- Correlate platform indicators with their own field measurements.
- Understand methodology well enough to cite it or flag limitations.

**What they need:**
- Documented methodology (satellite source, band indices, compositing method).
- Downloadable raw indicator time-series per huerto.
- Honest uncertainty ranges — no false precision.

**Example task:**
> "I need the monthly NDVI series for all huertos from 2019 to present so I can compare it against my soil moisture sensor data collected during the 2022 drought."

---

## 3. Concerned Citizen / Local Resident

**Role:** Resident of Elche or visitor interested in the Palmeral's condition; may include journalists, students, or heritage advocates.

**Goals:**
- Understand whether the Palmeral is healthy or under stress, in plain language.
- Know if a specific area they care about (or walk through) is being monitored.
- Trust the platform enough to share or cite it.

**What they need:**
- Map-first interface with no jargon.
- Plain-language summaries ("this huerto showed above-average heat stress in June").
- Clear disclaimer that indicators are estimates, not official measurements.

**Example task:**
> "I walk past the Hort del Gat every week. I want to see whether its vegetation health has changed since last summer and whether anyone is tracking it."

---

## 4. Palmerero / Gardner (Propietari o Llaurador)

**Role:** Owner or traditional cultivator of one or more huertos; often elderly, may have limited digital literacy.

**Goals:**
- Know if their huerto looks anomalous compared to neighbours.
- Receive an early warning if something seems wrong, before visiting.
- Not be overwhelmed by technical data.

**What they need:**
- Simple, per-huerto summary: green/amber/red status (not raw index values).
- Optional notification (email or SMS) when their plot moves to amber or red.
- A way to provide local knowledge back ("the well was dry in August") — deferred to v2.

**Example task:**
> "I want to check the status of my two huertos and receive an alert if either goes into stress, so I can plan a visit."

---

## Cross-cutting note

All users share one requirement: **they must be able to tell what the platform does not know.** Every indicator page should surface data gaps (missing months, cloud-contaminated composites) as prominently as the indicators themselves.
