# Research website

[Open the website](https://osvalentino.github.io/route_crashes_nyc/) ·
[Explore published commutes](https://osvalentino.github.io/route_crashes_nyc/commute.html)

The deployed Quarto site explains the project and lets readers explore results
without API keys, network tiles or a running route app.

## Reading order

| Page | Purpose |
|---|---|
| [`index.qmd`](index.qmd) | Introduce the question, dataset and analysis |
| [`findings.qmd`](findings.qmd) | Connect the main findings to qualified follow-up work |
| [`methods.qmd`](methods.qmd) | Explain sources, exclusions, matching, comparisons and limitations |
| [`hotspots.qmd`](hotspots.qmd) | Explore injury-crash clusters and sensitivity flags |
| [`corridors.qmd`](corridors.qmd) | Compare named corridors with their density denominators |
| [`commute.qmd`](commute.qmd) | Open the live app or explore twelve published commutes |

The commute page's first-screen **Explore my commute** action opens
https://ovaceves-nyc-crashes.hf.space/app. Its static examples remain available
independently of that app. The app is packaged and deployed separately; see
[the app guide](../app/README.md).

## Preview and build

From the repository root, with Quarto installed:

```bash
quarto preview site --port 8765
```

```bash
python src/crashcommute/site_verify.py
quarto render site
```

CI uses Quarto **1.8.25**. Rendering writes ignored `site/_site/`. For environment
setup and the development Mac's Quarto location, see
[the reproduction guide](../docs/reproduce.md).

## Where the displayed results come from

The committed assets in `assets/` are generated from `data/published/`. They are
intentionally versioned so site builds need no Python analysis or live routing.
After a deliberate input or generator change:

```bash
python -m crashcommute.site_assets
python src/crashcommute/site_verify.py
```

The generator verifies published checksums. `site_commutes.py` exports compact
route summaries, an SVG per preset containing its actual alternatives, and the
generated `_includes/preset-explorer.qmd`. It does not run the scorer or make API
calls. OSM background geometry uses EPSG:32618 to preserve aspect ratio; route
sections distinguish street context, corridor estimates and unavailable coverage.
Individual incident identifiers and crash-point records are omitted from website
assets.

Mode, preset and alternative controls update maps and summaries together. Links
retain `?preset=...&route=...` for sharing. The initial result and a table of all
twelve main routes remain readable without JavaScript or if JSON loading fails.
Null percentiles mean unavailable; a displayed zero is valid. Hourly charts omit
midnight placeholders and corridor estimates.

`assets/snapshot.json` records generator, input and output hashes. The
standard-library verifier rejects stale generated assets. The current narrative
uses the finalized November 28 v4 snapshot; dated matching experiments are
identified in [the reports index](../data/reports/README.md).

## GitHub Pages deployment

The site is deployed at https://osvalentino.github.io/route_crashes_nyc/.

[The workflow](../.github/workflows/site-build.yml) validates and renders relevant
pull requests. When changes reach `main`, it also packages and deploys the site to
Pages. Development on `youni` or `valentino` does not update the public website.
No separate publishing branch is needed.

A successful `build` alone is not proof of deployment: confirm that the `deploy`
job succeeds. The workflow also keeps a downloadable `commute-nyc-site` artifact.
Only the deployment job receives `pages:write` and `id-token:write` permissions.

If setting up a new copy of the repository, an administrator must first choose
**Settings → Pages → Source: GitHub Actions**, then run the workflow on `main`.
That first-time setup is already complete for this repository.
