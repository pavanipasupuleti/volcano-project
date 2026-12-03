"""Serialize recovery workflows with experiment runners on this workstation.

Recovery demos use generated, explicitly named namespaces in their manifests.
The session namespace is an audit grouping, not a default for API requests.
Nested evaluation trials run synchronously in the parent's process/session.
"""
from contextlib import redirect_stdout, redirect_stderr
import io
from pathlib import Path
import runpy
import subprocess
import sys
import traceback

from execution_scope import ExecutionScope
from experiment_session import ACTIVE, ExperimentSession, ROOT

RECOVERY_SCOPE = ExecutionScope("kind-volcano-project", "recovery-workflows")


def recovery_launch(main):
    if "--execute" not in sys.argv[1:]:
        return main()
    if (ROOT / "LIVE_EXPERIMENTS_PAUSED").exists():
        raise RuntimeError("Live experiments are paused pending safety review")
    parent = ACTIVE.get()
    if parent is not None:
        if parent.scope != RECOVERY_SCOPE:
            raise RuntimeError("Recovery workflow cannot reuse a different execution scope")
        result = main()
        if result not in (None, 0):
            raise RuntimeError(f"Recovery trial failed with status {result}")
        return result
    with ExperimentSession(RECOVERY_SCOPE):
        result = main()
        if result not in (None, 0):
            raise RuntimeError(f"Recovery workflow failed with status {result}")
        return result


def run_nested_demo(path, arguments):
    """Capture a synchronous trial without reacquiring the parent's live lock."""
    session = ACTIVE.get()
    if session is None or session.scope != RECOVERY_SCOPE:
        raise RuntimeError("Nested recovery requires the recovery session")
    path = Path(path).resolve()
    allowed = {ROOT / "scripts" / f"live_{name}_recovery.py"
               for name in ("cpu", "taint", "mixed")}
    if path not in allowed:
        raise ValueError("Unsupported nested recovery entry point")
    previous = sys.argv
    output, errors = io.StringIO(), io.StringIO()
    code = 0
    try:
        sys.argv = [str(path), *arguments]
        with redirect_stdout(output), redirect_stderr(errors):
            try:
                runpy.run_path(str(path), run_name="__main__")
            except SystemExit as exc:
                code = exc.code if isinstance(exc.code, int) else (0 if exc.code is None else 1)
            except Exception:
                traceback.print_exc()
                code = 1
    finally:
        sys.argv = previous
    return subprocess.CompletedProcess([str(path), *arguments], code,
                                       output.getvalue(), errors.getvalue())
