# How Crash-Prone Is My Commute?

*MUSA 5500 (Penn) final project by Osvaldo Aceves and Youni Chen.*

A public tool for New York City. Enter an origin and a destination, pick walking,
cycling, or driving, and see how many reported crashes happened along that route
from 2021 to 2025: crashes per km for that mode, injuries and deaths, and the
worst hours. The tool also shows how the route ranks against about 1,000
reference routes of similar length. It describes how common *recorded* crashes
are on a route. It does not measure anyone's personal risk.

Data: NYC Open Data, [Motor Vehicle Collisions – Crashes](https://data.cityofnewyork.us/d/h9gi-nx95) (`h9gi-nx95`).

## Setup

```bash
conda env create -f environment.yml
```

```bash
conda activate crashcommute
```

```bash
cp .env.example .env   # optional: add SOCRATA_APP_TOKEN, later ORS_API_KEY
```

`environment.yml` installs this repo as an editable package (`pip install -e .`),
so `import crashcommute` works from notebooks and scripts.

## Phase 1: crash data

Download, clean, and write `data/processed/crashes_2021_2025.parquet` plus
`data/reports/cleaning_report.md`:

```bash
python -m crashcommute.pipeline
```

Raw API pages are cached in `data/raw/`, so later runs don't download again
(pass `--force` to refresh). `notebooks/01_collect_and_clean.ipynb` runs the same
steps and plots the results.

```bash
pytest
```

## Layout

See [CLAUDE.md](CLAUDE.md) for the folder layout, conventions, and decisions log.
