"""Evaluate the estimator against the benchmark projects.

    python run_harness.py                 simulated AI (no API key needed)
    python run_harness.py --live          use the AI provider configured under Admin
    python run_harness.py --label "note"  store a note with the run

Results: estimator_data/harness/latest.md (and latest.json; Admin > Evaluation shows the same).
"""
import os
import runpy
import sys

if __name__ == "__main__":
    root = os.path.dirname(os.path.abspath(__file__))
    os.chdir(root)
    sys.path.insert(0, root)
    runpy.run_module("estimator.harness", run_name="__main__")
