"""Run one authorized isolated experiment independently of Streamlit reruns."""
import argparse
import json
import os
import subprocess
import sys
from pathlib import Path
from services import ROOT, CASES, now, settings


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--folder', type=Path, required=True)
    parser.add_argument('--case', choices=CASES, required=True)
    args = parser.parse_args()
    folder = args.folder.resolve()
    if folder.parent != (ROOT / settings()['jobs']).resolve():
        parser.error('Output must be a direct child of the dashboard run directory')
    state = {'id': folder.name, 'case': args.case, 'pid': os.getpid(), 'started_at': now(), 'status': 'running'}
    def save():
        temporary = folder / 'process.tmp'
        with temporary.open('w') as f:
            json.dump(state, f, indent=2)
            f.flush()
            os.fsync(f.fileno())
        temporary.replace(folder / 'process.json')
    save()
    try:
        result = subprocess.run([sys.executable, str(ROOT / 'scripts/run_recovery_smoke.py'),
                                 '--case', args.case, '--timing', '--diagnostic-patches', '--output-parent', str(folder / 'runs'), '--execute'], cwd=ROOT)
        state.update(status='completed' if result.returncode == 0 else 'failed', returncode=result.returncode)
    except Exception as error:
        state.update(status='failed', error=f'{type(error).__name__}: {error}')
    finally:
        state['finished_at'] = now()
        save()


if __name__ == '__main__':
    main()
