"""The evaluation harness must pass in full on one benchmark project (the whole suite runs with: python run_harness.py)."""
import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_harness_passes_on_one_benchmark_project(tmp_path):
    env = dict(os.environ, PYTHONIOENCODING="utf-8")
    env.pop("ESTIMATOR_DATA_DIR", None)
    done = subprocess.run([sys.executable, str(ROOT / "run_harness.py"), "--cases", "hospital-discharge", "--out", str(tmp_path)],
                          cwd=str(ROOT), env=env, capture_output=True, text=True, timeout=600, encoding="utf-8", errors="replace")
    assert done.returncode == 0, done.stderr[-2000:]
    report = json.loads((tmp_path / "latest.json").read_text(encoding="utf-8"))
    assert report["checks_total"] > 100
    assert not report["failed"], [f"{c['name']} :: {c['detail']}" for c in report["failed"]]
    assert report["overall"] == 100.0
    assert {c["name"] for c in report["categories"]} >= {"Estimation engine", "Clarification workflow", "AI guardrails", "Evidence verification"}
