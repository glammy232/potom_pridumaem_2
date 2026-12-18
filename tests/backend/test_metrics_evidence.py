"""Published acceptance artifacts must remain self-consistent; never calls AI."""
from pathlib import Path
import subprocess
import sys


def test_published_metrics_evidence_is_reproducible_offline():
    root = Path(__file__).resolve().parents[2]
    result = subprocess.run(
        [sys.executable, str(root / 'docs/metrics/check_results.py')],
        cwd=root, capture_output=True, text=True, timeout=60,
    )
    assert result.returncode == 0, result.stdout + result.stderr
