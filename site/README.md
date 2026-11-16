# Phase 7 — Commute NYC website

Quarto website skeleton with five pages: overview, data/methods, hotspot explorer,
named-corridor comparisons and the planned commute app. Uses local SVG/JSON/CSS/JS;
no online tiles, external fonts, API keys or live route service are needed.

## Preview

Install Quarto CLI (tested with 1.8.25), then from the repository root:

```bash
quarto preview site --port 8765
```

If Quarto is bundled with RStudio on this Mac but absent from PATH:

```bash
/Applications/RStudio.app/Contents/Resources/app/quarto/bin/quarto preview site --port 8765
```

Render for static hosting:

```bash
quarto render site
```

Output is `site/_site/` (ignored). The GitHub workflow `site-build.yml` renders
and uploads a review artifact for relevant PRs/main pushes; it does **not** deploy.
The planned GitHub Pages URL is
<https://osvalentino.github.io/route_crashes_nyc/>. It has not been deployed by
this implementation. A Pages deployment can use the `_site` output without
creating another development branch.

## Update the data illustration and explorer

Small derived assets are committed so a clean clone can render with Quarto alone.
To refresh them after deliberately changing the published snapshot:

```bash
conda activate crashcommute
python -m crashcommute.site_assets
quarto render site
```

The generator verifies all nine published data hashes before reading the network,
hotspots and corridor rates. `assets/snapshot.json` records the published input
checksums and derived-asset hashes. SVG background roads are simplified by 12 m
for display; hotspot anchor positions and counts come from the published layer.
No analytical datasets or cluster assignments are changed. Check headline
numbers in `.qmd` pages against the snapshot when refreshing data.

Hotspot controls search names/IDs, filter parameter stability, select anchors and
zoom around the selected anchor. A searchable list offers keyboard access. The
corridor comparison switches crash-involvement groups; the display uses corridors
with at least 100 total named incidents, and shows the top eight available
densities. This is a readability filter, not an inferential threshold.

## Structure and scope

- `_quarto.yml`, `_includes/`: shared document template, header and footer.
- `assets/styles.css`: responsive editorial design, system fonts, reduced-motion
  support, visible focus and print rules.
- `assets/site.js`: navigation and local-data interaction; no analytics.
- `index.qmd`, `methods.qmd`, `hotspots.qmd`, `corridors.qmd`, `commute.qmd`:
  public-facing content and transparent links to methods/reports.

The commute page explains the future Phase 6 app. It contains no simulated
scores, live route form or unimplemented app link. Validated preset commutes,
reference-route percentiles, full citywide mode/year exploration and deployment
remain later integration work. The website's existing findings work independently
of the future Panel app.
