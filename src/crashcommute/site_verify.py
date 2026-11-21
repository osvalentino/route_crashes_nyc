"""Verify committed website provenance using only the Python standard library.

Used by the Quarto build: no analytical environment, data regeneration or API keys.
"""
from pathlib import Path
import hashlib
import json
import xml.etree.ElementTree as ET


def verify(root=None):
    root = Path(root) if root else Path(__file__).resolve().parents[2]
    digest = lambda path: hashlib.sha256(path.read_bytes()).hexdigest()
    published = root/'data/published'
    manifest = json.loads((published/'manifest.json').read_text())
    snapshot = json.loads((root/'site/assets/snapshot.json').read_text())
    assert snapshot['source_manifest_sha256']==digest(published/'manifest.json'), 'Refresh website assets after publishing data'
    for key, name in [('generator_sha256','site_assets.py'),('commutes_generator_sha256','site_commutes.py')]:
        assert snapshot[key]==digest(root/'src/crashcommute'/name), 'Refresh website generator fingerprint'
    for entry in manifest['files']:
        assert digest(root/entry['path'])==entry['sha256'], entry['path']
    for entry in snapshot['assets']:
        assert digest(root/entry['path'])==entry['sha256'], entry['path']
    source = json.loads((published/'preset_commutes.json').read_text())
    compact = json.loads((root/'site/assets/commutes.json').read_text())
    assert compact['scoring_policy']==source['scoring_policy']
    assert compact['matching_context']==source['matching_context']
    assert compact['generated_at']==source['generated_at']
    originals = {p['id']:p for p in source['presets']}
    assert len(compact['presets'])==12 and set(originals)=={p['id'] for p in compact['presets']}
    assert compact['reference_count']==snapshot['reference_count']
    for preset in compact['presets']:
        original = originals[preset['id']]
        assert len(preset['routes'])==len(original['result']['routes'])
        ids = {e.get('id') for e in ET.parse(root/'site'/preset['map']).iter()}
        for index, route in enumerate(preset['routes']):
            assert f'route-{index}' in ids
            assert 'crash_points' not in route and 'geometry' not in route
            for key, value in route.items():
                assert value==original['result']['routes'][index][key], (preset['id'],key)
    print(f'Verified published hashes, website assets and all 12 preset route summaries ({compact["scoring_policy"]}).')


if __name__=='__main__':
    verify()
