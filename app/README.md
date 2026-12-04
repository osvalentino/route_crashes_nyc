# Interactive route app

A Panel app over `crashcommute.score.score_route()`: pick walk/bike/drive, type a start and an end
(GeoSearch suggestions appear in a list under the box) or click the map, and see the recorded crashes along each ORS route (2021–2025):
crashes per covered km, counts by severity, people hurt by road user, coverage and what is not covered
(and why), the percentile against reference routes, crashes by hour and by severity, crash points and
hotspot centres, alternatives side by side. Twelve preset commutes work with no network at all.

Code: `app/app.py` (UI only) and `src/crashcommute/app_logic.py` (summary card, map layers, messages,
presets-only switch, result cache, progressive scoring; unit-tested in `tests/test_app_logic.py`).
A compact [screenshot gallery](screenshots/README.md) shows desktop modes, mobile layout and the units toggle.

**Start/end boxes.** Each box is a plain text input. About 0.4 s after you stop typing (3+ characters, not an
intersection), the app asks GeoSearch for up to 6 matches in a worker thread and lists them in a select under the
box; picking one sets that endpoint ("Matched: …"). Enter (or leaving the box) geocodes the typed text, and
**Score route** looks up any typed but unconfirmed text first. A response that comes back after you have typed
more is dropped, and typing handlers never write to the box (`app_logic.Suggester`, unit-tested). This replaced
Panel's `AutocompleteInput` on Dec 2: it reset the typed text whenever new options arrived after a pick or Enter,
and it only opens its menu on a keystroke, so it could not show debounced suggestions.

**Units (km | mi).** The toggle next to the travel mode switches every displayed distance between kilometres
(the default, as on the website) and miles: route, covered and not-covered lengths, crashes, injury/fatal crashes
and people per covered km or mile (summary card and alternatives table), the percentile sentence and its
length bin (for example 1.5–3 km → 0.9–1.9 mi), the map's not-covered hover, the hotspot "spread out" flag and
any distance inside a data note. It is display only (`app_logic.convert`, 1 mi = 1.609344 km): switching
re-renders the current result and keeps the selected route, with no re-scoring and no ORS requests. Scores,
percentiles and published data stay in km, so percentiles are the same in either unit. Screenshots:
`desktop_12_units_km.png`, `desktop_13_units_mi.png`.

## Run locally

```bash
panel serve app/app.py --show
```

* Live routing needs `ORS_API_KEY` in the environment (or `.env`). Without it, or with fewer than
  20 ORS requests left today, the app switches to presets only and says so.
* `CRASHCOMMUTE_APP_OFFLINE=1` (developer flag) uses `score_route_stub()` instead of live scoring.
* `MAP_TILES` picks the basemap (default `Esri.WorldGrayCanvas`, no key; CARTO tiles now need a key).
* `APP_CACHE_DIR` sets where scored results are cached (default `data/raw/app_cache/`). ORS and GeoSearch
  responses are cached by `routing`/`geocode` too, so repeating a query spends no ORS requests.

Map choice: plain Bokeh (Panel's own rendering engine) instead of GeoViews or ipyleaflet. Bokeh's `Tap`
event reaches Python the same way in a local server and on Hugging Face Spaces, with no ipywidgets bridge;
the WebGL backend keeps ~3,000 crash points smooth; tooltips, dashed not-covered sections and route
selection need no extra dependencies (GeoViews would add cartopy).

## Deploy to Hugging Face Spaces (Docker)

The Space repository is assembled from this project by `app/build_space.sh` (Dockerfile, requirements,
Space README card, `app/`, `src/crashcommute/`, all of `data/published/` ≈ 50 MB with Parquet files in
git LFS).

1. **Create the Space.** On huggingface.co: *New Space* → name `nyc_crashes` → License
   MIT (or your choice) → SDK **Docker** → template **Blank** → hardware **CPU basic (free)** →
   visibility Public → *Create Space*.
2. **Add the ORS key as a secret.** Space → *Settings* → *Variables and secrets* → *New secret* →
   name `ORS_API_KEY`, value your OpenRouteService key (no `Bearer` prefix). Do not put the key in any file.
3. **Push the files** (needs `git` and `git-lfs`; use a Hugging Face access token with *write* scope as
   the password when git asks):

   ```bash
   git lfs install
   ```

   ```bash
   git clone https://huggingface.co/spaces/ovaceves/nyc_crashes hf-space
   ```

   ```bash
   app/build_space.sh hf-space
   ```

   ```bash
   cd hf-space && git add -A && git commit -m "Deploy the commute app" && git push
   ```

4. The Space builds the image (≈3 minutes) and starts `panel serve` on port 7860. Open
   https://huggingface.co/spaces/ovaceves/nyc_crashes and check a preset and one live query.

To redeploy after changes, run steps 3's last two commands again.

Notes: the free CPU Space sleeps after inactivity (first load then takes ~30–60 s). Its disk is
ephemeral, so caches start empty after each restart. The ORS key's limit is 2,000 requests a day
on `api.heigit.org` (since Nov 28), shared with the reference top-ups; the app stops live routing below 20 left.
