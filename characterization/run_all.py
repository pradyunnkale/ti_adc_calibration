"""Run the complete characterization suite.

FIR design runs first because it writes the coefficient cache. The independent
experiments then run side by side, and the Pareto stage reads their CSV files.
"""
import argparse
import os
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
STAGES = [["fir_comparison"],
          ["frequency_sweep", "coefficient_optimization", "precision_sweep", "monte_carlo", "sensitivity"],
          ["pareto"]]


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--quick", action="store_true", help="reduced smoke-test settings")
    args = p.parse_args()
    out = HERE.parent / "results" / ("characterization_quick" if args.quick else "characterization")
    (out / "logs").mkdir(parents=True, exist_ok=True)
    env = os.environ | {"OMP_NUM_THREADS": "2", "OPENBLAS_NUM_THREADS": "2"}
    failed = []
    for stage in STAGES:
        running = []
        for name in stage:
            log = open(out / "logs" / f"{name}.log", "w")
            cmd = [sys.executable, str(HERE / f"{name}.py")] + ["--quick"] * args.quick
            running.append((name, time.perf_counter(), log,
                            subprocess.Popen(cmd, stdout=log, stderr=subprocess.STDOUT, env=env)))
        for name, start, log, proc in running:
            code = proc.wait()
            log.close()
            print(f"{name:26s} {'ok' if code == 0 else f'FAILED ({code})'}", flush=True)
            if code:
                failed.append(name)
        if failed:
            sys.exit(f"failed: {', '.join(failed)}; see {out / 'logs'}")


if __name__ == "__main__":
    main()
