"""End-to-end Phase 1: download -> clean -> GeoParquet -> cleaning report.

Run with ``python -m crashcommute.pipeline`` (add ``--force`` to re-download).
"""

from __future__ import annotations

import argparse
import logging
from pathlib import Path

from . import clean, collect, config, report

OUTPUT_PATH = config.PROCESSED_DIR / "crashes_2021_2025.parquet"


def run_phase1(force_download: bool = False, output_path: Path = OUTPUT_PATH, verbose: bool = True) -> dict:
    metadata = collect.fetch_metadata(save_to=config.RAW_DIR / "crashes_metadata.json")
    raw = collect.download_crashes(config.START_DATE, config.END_DATE, force=force_download)
    result = clean.clean_crashes(raw, verbose=verbose)

    output_path.parent.mkdir(parents=True, exist_ok=True)
    result["gdf"].to_parquet(output_path, index=False)

    rep = report.build_report(result, raw_rows=len(raw), manifest=collect.load_manifest(), metadata=metadata)
    md_path, json_path = report.write_report(rep)
    return {**result, "raw_rows": len(raw), "report": rep, "metadata": metadata,
            "paths": {"parquet": output_path, "report_md": md_path, "report_json": json_path}}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--force", action="store_true", help="ignore cached pages and re-download")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    out = run_phase1(force_download=args.force)
    for k, v in out["paths"].items():
        print(f"{k}: {v}")


if __name__ == "__main__":
    main()
