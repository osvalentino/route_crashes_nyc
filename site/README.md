# Commute NYC website

Six-page Quarto site: overview, findings/next steps, full data/methods, hotspot
exploration, named-corridor comparisons and 12 real preset commutes. The existing paper/forest/vermilion
visual style is preserved. No external tiles, fonts, API keys or live route service
are needed for the static site.

## Preview and regenerate

```bash
python -m crashcommute.site_assets
python src/crashcommute/site_verify.py
quarto preview site --port 8765
```

On this Mac, Quarto is also available at
`/Applications/RStudio.app/Contents/Resources/app/quarto/bin/quarto`.
`quarto render site` writes ignored `site/_site/`.

The generator verifies every published manifest checksum. `site_commutes.py`
reads the published preset results and reference table without running the scorer
or making API calls. It exports compact route summaries, one SVG per preset with
all actual alternatives, a generated include and a no-JavaScript main-route table.
Background streets use the published OSM geometry in EPSG:32618 to preserve aspect
ratio; the route sections use the recorded coverage categories. Individual incident
identifiers and crash-point records are omitted from the website assets.

Switch walking/cycling/driving, choose a preset and select a route alternative.
The map, numbers, hourly chart, uncovered reasons and full notes update together.
Links retain `?preset=...&route=...` for sharing. The initial result and all 12
main-route summaries remain readable with JavaScript disabled or a failed JSON
request. Null percentiles remain unavailable; zero percentiles display as zero.
Hourly charts exclude midnight placeholders and corridor estimates.

`assets/snapshot.json` records generator/input/asset hashes. CI runs the
standard-library-only `site_verify.py` before rendering. Refresh committed assets
after updating published data; stale assets fail verification instead of silently
mixing snapshots. Scoring is policy v4; no analytical output is modified here.

## GitHub Pages

Target: https://osvalentino.github.io/route_crashes_nyc/

`.github/workflows/site-build.yml` validates and renders relevant PRs. Main
pushes additionally upload a Pages artifact, check whether Pages has been enabled,
and deploy with `actions/deploy-pages`. Only that deployment job receives
`pages:write` and `id-token:write`. Development stays on `youni`/`valentino`;
no publishing branch is needed.

**First activation requires a repository administrator:**

1. Open https://github.com/osvalentino/route_crashes_nyc/settings/pages.
2. Choose **Build and deployment → Source → GitHub Actions**.
3. Run **Actions → Build and deploy Quarto website → Run workflow → main**.
4. Confirm the `deploy` job succeeds and open the Pages URL above.

On Nov 21 the current collaborator had push but no admin permission; both reading
and creating the Pages configuration returned 404. The repository is private, so
its owner's account must support Pages for private repositories. No repository
visibility or billing settings are changed by this workflow. Until first activation,
CI reports the missing configuration and retains the downloadable
`commute-nyc-site` build artifact; a successful build alone does not mean the site
has deployed.

The live Panel app is separate: https://huggingface.co/spaces/ovaceves/how-crash-prone-is-my-commute
(linked from the commute page). The website's real presets work without it.

## Phase 9 narrative

`findings.qmd` connects the measured results to qualified follow-up questions.
`methods.qmd` distinguishes reference eligibility from user-route low-data checks,
explains v4 street-context assumptions and documents original-input/tie uncertainty.
The hotspot, corridor and commute pages retain their controls and add interpretation.
All current figures use the November 28 v4 snapshot; November 18 matching reports
and saved notebooks are explicitly historical. Proposed city actions are interpretation,
not estimated treatment effects. No new analytical run is required for these pages.
