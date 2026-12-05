#!/usr/bin/env python3
"""Archive ignored Priority 4 recovery evidence with SHA-256 verification."""
import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import zipfile

ROOT = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output-dir', type=Path, default=ROOT / 'results/priority4_mixed_timing')
    parser.add_argument('--campaign', type=Path, default=ROOT / 'outputs/priority4-mixed-timing')
    parser.add_argument('--standalone-run', type=Path, default=ROOT / 'outputs/connected-smoke-55dbc3f34e09')
    args = parser.parse_args()
    output_dir = args.output_dir.resolve()
    campaign = args.campaign.resolve()
    standalone = args.standalone_run.resolve()
    if not campaign.is_relative_to(ROOT) or not standalone.is_relative_to(ROOT):
        raise SystemExit('Evidence inputs must stay inside this repository.')
    archive = output_dir / 'recovery_evidence.zip'
    manifest_path = output_dir / 'recovery_evidence.manifest.json'
    if archive.exists() or manifest_path.exists():
        raise SystemExit('Evidence archive or manifest already exists; refusing to overwrite.')
    if not (campaign / 'campaign.json').is_file() or not (standalone / 'result.json').is_file():
        raise SystemExit('Expected campaign and standalone timed recovery evidence are missing.')
    campaign_info = json.loads((campaign / 'campaign.json').read_text())

    sources = []
    for folder in (campaign, standalone):
        sources.extend(path for path in sorted(folder.rglob('*'))
                       if path.is_file() and not path.is_symlink()
                       and path.resolve().is_relative_to(ROOT))
    records = []
    payloads = []
    for path in sources:
        relative = path.relative_to(ROOT).as_posix()
        content = path.read_bytes()
        records.append({'path': relative, 'size_bytes': len(content),
                        'sha256': hashlib.sha256(content).hexdigest()})
        payloads.append((relative, content))
    manifest = {
        'schema_version': 1,
        'created_at': datetime.now(timezone.utc).isoformat(),
        'scope': (f"{campaign_info.get('planned_repetitions', 'declared')} "
                  f"{campaign_info.get('case', 'recovery')} timing repetitions "
                  'and one standalone CPU timed recovery run'),
        'archive': archive.name,
        'files': records,
    }
    manifest_bytes = (json.dumps(manifest, indent=2) + '\n').encode()
    output_dir.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(archive, 'x', compression=zipfile.ZIP_DEFLATED) as bundle:
        bundle.writestr('recovery_evidence.manifest.json', manifest_bytes)
        for relative, content in payloads:
            bundle.writestr(relative, content)
    with zipfile.ZipFile(archive) as bundle:
        for record in records:
            content = bundle.read(record['path'])
            if hashlib.sha256(content).hexdigest() != record['sha256']:
                archive.unlink(missing_ok=True)
                raise RuntimeError(f'Archive verification failed: {record["path"]}')
    manifest_path.write_bytes(manifest_bytes)
    archive_hash = hashlib.sha256(archive.read_bytes()).hexdigest()
    print(f'Archived {len(records)} evidence files: {archive}')
    print(f'Manifest: {manifest_path}')
    print(f'Archive SHA-256: {archive_hash}')


if __name__ == '__main__':
    main()
