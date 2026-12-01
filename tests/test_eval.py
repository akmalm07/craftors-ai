"""The offline evaluation suite must meet its regression thresholds."""
import subprocess
import sys


def test_local_evaluation_meets_thresholds():
    result = subprocess.run([sys.executable, "-m", "benchmarks.eval", "--mode", "local", "--check"],
                            capture_output=True, text=True, timeout=900, encoding="utf-8", errors="replace")
    assert result.returncode == 0, (result.stdout[-3000:], result.stderr[-2000:])
    assert "REGRESSION" not in result.stdout
