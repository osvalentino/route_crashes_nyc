"""Protect the static website handoff from stale or mixed published results."""
import json
from pathlib import Path
import pytest
from crashcommute import site_verify

ROOT = Path(__file__).resolve().parents[1]


def test_committed_website_matches_published_routes_and_fingerprints():
    site_verify.verify(ROOT)


def test_ci_rejects_asset_changed_without_regeneration(tmp_path):
    # The freshness guard runs before the data-reading portion of verification.
    (tmp_path/'site/assets').mkdir(parents=True)
    (tmp_path/'data/published').mkdir(parents=True)
    (tmp_path/'data/published/manifest.json').write_text('{"files": []}')
    (tmp_path/'site/assets/snapshot.json').write_text(json.dumps({'source_manifest_sha256':'old snapshot'}))
    with pytest.raises(AssertionError, match='Refresh website assets'):
        site_verify.verify(tmp_path)
