# Original development plan (historical)

This is the original phase-based schedule and responsibility map, preserved from
`PROJECT_GUIDE.md` during the December 3 documentation reorganization. It records planning
history, not the current workflow or deployment status. Dates, phase numbers and
status statements below are retained as historical text.

For the current project flow and progress, use [the root README](../../README.md).
For operational instructions, use [the reproduction guide](../reproduce.md).

### 3. How the phases connect

Exact handoff schemas live in `docs/interfaces.md` (to be written and agreed by Fri Nov 13). If a handoff is late, the consumer keeps building against the schema/stub.

```mermaid
flowchart LR
  P1["1 · Crash data<br/>Osvaldo · done"] --> P2a["2a · Network + snapping<br/>Osvaldo"]
  P1 --> P3["3 · Hotspots<br/>Youni"]
  P1 --> P7["7 · Quarto site<br/>Youni"]
  P2a -->|"layers · Nov 17"| P2b["2b · Limited-access rates<br/>Youni"]
  P2a -->|"intersections · Nov 17"| P3
  P2a -->|"layers · Nov 17"| P7
  P2a --> P4["4 · Reference routes<br/>Osvaldo"]
  P2b -->|"rates · Nov 22"| P4
  P2b -->|"rates · Nov 22"| P5["5 · score_route()<br/>Osvaldo"]
  P3 -->|"hotspots · Nov 22"| P5
  P3 -->|"hotspots · Nov 22"| P6["6 · Panel app<br/>Youni"]
  P3 -->|"hotspots · Nov 22"| P7
  P4 --> P5
  P5 -->|"stub Nov 13 · real Nov 25"| P6
  P5 -->|"preset commutes · Nov 27"| P7
  P8["8 · DOT counts<br/>Youni · stretch"] -.-> P7
  P6 --> P9["9 · Website content<br/>Both"]
  P7 --> P9
  P9 --> P10["10 · Cross-QA + submit<br/>Both"]
```

### 4. Week by week

**Wed Nov 11 – Tue Nov 17**
- Osvaldo: Phase 2a + `score_route()` stub.
- Youni: setup (regenerate Phase 1 data), Phase 3, site skeleton live.
- ✔ Sync **Fri Nov 13**: `docs/interfaces.md` agreed, Decisions announced to both. `score_route()` stub ready for Youni (6).
- ✔ Sync **Tue Nov 17**: 2a merged, layers handed off.
  - Osvaldo → Youni (2b, 3 naming, 7): segments, intersections, `*_crashes`, `hourly_crashes`, `crashes_snapped` parquet files.
  - Osvaldo → Youni (2b): `crashes_limited_access*.parquet` + reviewed limited-access name list.

**Wed Nov 18 – Tue Nov 24**
- Osvaldo: Phase 4, start Phase 5.
- Youni: Phase 2b, explorer, app on stub.
- ✔ Sync **Sun Nov 22**: 2b rates and hotspots handed off.
  - Youni → Osvaldo (4, 5): `limited_access_rates.parquet` (4 may start with surface streets only and add these later).
  - Youni → Osvaldo (5), Youni (6, 7): `hotspots.parquet`.

**Wed Nov 25 – Mon Nov 30 (Thanksgiving week)**
- Osvaldo: finish Phase 5 + preset commutes + website pages.
- Youni: app on real scorer + deploy + website pages.
- ✔ Sync **Wed Nov 25**: real scoring available to the app (`score_route(origin, destination, mode) → dict`, Osvaldo → Youni 6).
- **Fri Nov 27**: preset commute results, Osvaldo → Youni (6, 7).
- ✔ Sync **Mon Nov 30**: numbers frozen — no changes to figures after this without both agreeing.

**Tue Dec 1 – Thu Dec 3**: Phase 10 and Canvas submission. **Fri Dec 4**: presentation.

### 5. Phase reference

- **0 · Repo setup** — Osvaldo — *Done.*
- **1 · Crash collection & cleaning (+ diagnostics)** — Osvaldo — *Done.* Produces `crashes_2021_2025.parquet` for Youni (3, 7); Youni regenerates it locally.
- **2a · OSM drive network, intersection consolidation, crash snapping, segment/intersection crash layers** — Osvaldo; corrections/QA by Youni — *Done (merged Nov 14, PR #4).*
- **2b · Corridor-level crash rates for limited-access roads (expressways, bridges, tunnels) by road name, including crashes without coordinates** — Youni — *Done (merged Nov 14, PR #4).*
- **3 · HDBSCAN injury-crash hotspots, sensitivity tests, hotspot naming from the intersections layer** — Youni — *Done (merged Nov 15, PR #5).*
- **4 · Reference routes per mode (realistic commute lengths), scored with the shared scoring function; percentile tables by length bin; "low data" threshold** — Osvaldo — *Done Nov 28: 600 routes (200 per mode, target met) scored with policy v4; eligible walk/bike/drive 191/193/198; all nine length bins stand alone (62–67 eligible each) and no longer provisional.*
- **5 · Route scoring: GeoSearch → OpenRouteService → match route to segments/intersections → summary; stub `score_route()` by Nov 13; preset commutes** — Osvaldo — *Stub merged Nov 16 (PR #6). `score_line`/`score_route`, GeoSearch and ORS clients built Nov 18; live ORS verified Nov 18 (corrected key); percentiles wired in (Phase 4). Nov 20: sidewalk (v3) and bike-lane (v4) street rules, 12 preset commutes and crash points (`crashes_snapped.parquet`, ties reconciled) published.*
- **6 · Panel app on Hugging Face Spaces (built against the stub, then the real scorer)** — Osvaldo (picked up Nov 20) — *App built on the real scorer and packaged (`app/build_space.sh`). Space: https://huggingface.co/spaces/ovaceves/nyc_crashes (Docker, CPU basic; renamed Nov 28). ORS now at `api.heigit.org`.*
- **7 · Quarto site on GitHub Pages: skeleton deployed early, citywide crash explorer (client-side interactivity, e.g. Observable JS), website URL in README** — Youni — *Nov 21: five-page site now includes 12 real preset commutes with 29 route choices, coverage maps, counts, hourly charts and provisional percentiles. Pages deployment workflow prepared; first activation requires repository-admin access. Full citywide mode/year explorer remains pending.*
- **8 · DOT traffic counts as context (optional, first to cut)** — Youni — *Stretch.*
- **9 · Website content** — Both; completed by Youni under flexible ownership — *Nov 24: narrative complete across six pages (Youni). Nov 28: numbers refreshed to the 600-route final snapshot, provisional wording removed where no longer true, app link added (Osvaldo).*
- **10 · Cross-QA (each tests the other's work from a fresh clone), decide committed datasets, README final, Canvas submission** — Both — *Dec 1–3. Osvaldo's side done Nov 28 (fresh clone reproduces tests, site assets and the reference rebuild; review of 2b/3/7/9 filed; LICENSE, README top, sources/licences, `docs/submission.md`). Pending: Youni's cross-QA of Osvaldo's phases, Pages activation (admin), Space check/redeploy.*

### 6. If we fall behind: scope cuts (in order)

1. Phase 8 traffic counts.
2. Alternative routes side by side in the app.
3. Hotspot sensitivity grid reduced to 3 settings.
4. Live routing → preset commutes only.

Never cut: the website, the README website URL, a reproducible pipeline.

