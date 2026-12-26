"""Build and run the cocotb suites. `python run.py --help`; the Makefile wraps it."""
import argparse
import csv
import hashlib
import json
import logging
import os
import re
import shutil
import subprocess
import sys
import time
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from xml.etree import ElementTree

VERIF = Path(__file__).resolve().parent
ROOT = VERIF.parent
RTL = ROOT / "rtl"
BUILD = VERIF / "build"
RESULTS = ROOT / "results" / "rtl_verification"
sys.path[:0] = [str(VERIF), str(VERIF / "tests"), str(ROOT / "model"), str(ROOT / "characterization")]

from cocotb_tools.runner import get_runner

import faults

# suite -> (HDL top level, test module)
SUITES = {m: (m, f"test_{m}") for m in
          ("gain_offset", "sample_buffer", "fir_differentiator", "timing_correction", "correction_top")}
# WIDTHEXPAND only: the RTL relies on sign extension in shift-add terms (see the report).
# UNOPTFLAT: kogge_stone_adder keeps its prefix stages in one array; stage s + 1 reads only stage s, so there is no loop.
BASE_ARGS = ["-Wno-WIDTHEXPAND", "-Wno-UNOPTFLAT", "--x-initial", "unique", "--x-assign", "unique", "-O3"]
VARIANTS = {"plain": ["-CFLAGS", "-O2"], "coverage": ["-CFLAGS", "-O2", "--coverage"],
            "waves": ["-CFLAGS", "-O1", "--trace-structs"], "fault": ["-CFLAGS", "-O0"]}   # faults: compile time dominates


def rtl_hash(folder=RTL):
    h = hashlib.sha256()
    for p in sorted(folder.glob("*.sv")):
        h.update(p.name.encode() + p.read_bytes())
    return h.hexdigest()


def build(top, variant="plain", rtl=RTL, base=BUILD):
    """Compile once per (RTL content, options); returns the build directory."""
    folder = base / "sim" / f"{top}-{variant}"
    stamp, key = folder / "stamp", f"{rtl_hash(rtl)} {BASE_ARGS} {VARIANTS[variant]}"
    if stamp.exists() and stamp.read_text() == key:
        return folder
    shutil.rmtree(folder, ignore_errors=True)
    folder.mkdir(parents=True)
    get_runner("verilator").build(
        sources=sorted(rtl.glob("*.sv")), hdl_toplevel=top, build_dir=folder, waves=variant == "waves",
        build_args=BASE_ARGS + VARIANTS[variant], timescale=("1ns", "1ps"), log_file=folder / "build.log")
    stamp.write_text(key)
    return folder


def simulate(job):
    """One simulator process. Returns a result row; never raises on test failure."""
    out = Path(job["out"])
    shutil.rmtree(out, ignore_errors=True)
    out.mkdir(parents=True)
    env = {"TB_SEED": str(job["seed"]), "TB_LENGTH": str(job["length"]), "TB_OUT": str(out),
           "OMP_NUM_THREADS": "1", "OPENBLAS_NUM_THREADS": "1"} | job.get("env", {})
    xml, t0, crash = out / "results.xml", time.time(), ""
    try:
        get_runner("verilator").test(
            test_module=job["module"], hdl_toplevel=job["top"], hdl_toplevel_lang="verilog", build_dir=job["build"], test_dir=out,
            results_xml=str(xml), testcase=job.get("testcase"), seed=job["seed"], extra_env=env,
            waves=job.get("waves", False), log_file=out / "sim.log", timescale=("1ns", "1ps"),
            plusargs=["+verilator+rand+reset+2", f"+verilator+seed+{job['seed']}"])
    except (SystemExit, Exception) as e:
        crash = str(e)
    cases = list(ElementTree.parse(xml).iter("testcase")) if xml.exists() else []
    failed = [c.get("name") for c in cases if c.find("failure") is not None or c.find("error") is not None]
    row = {"job": job["name"], "seed": job["seed"], "tests": len(cases), "failed": failed,
           "seconds": round(time.time() - t0, 1), "out": str(out)}
    if not cases:                                   # a crash must never look like a pass
        row["failed"] = [f"no results ({crash or 'simulator produced none'})"]
    return row


def suite_jobs(names, seeds, length, variant="plain", jobs=8, tag="", testcase=None):
    tops = sorted({SUITES[n][0] for n in names})
    with ProcessPoolExecutor(min(4, jobs)) as pool:
        builds = dict(zip(tops, pool.map(build, tops, [variant] * len(tops))))
    return [{"name": n, "top": SUITES[n][0], "module": SUITES[n][1], "build": str(builds[SUITES[n][0]]),
             "seed": s, "length": length, "waves": variant == "waves", "testcase": testcase,
             "out": str(BUILD / "runs" / (tag or variant) / f"{n}-seed{s}")} for n in names for s in seeds]


def sfdr_jobs(trials, sweep_step, shards, jobs):
    top = build("correction_top")
    base = {"top": "correction_top", "module": "test_sfdr", "build": str(top), "seed": 1, "length": 0}
    edges = [trials * i // shards for i in range(shards + 1)]
    out = [base | {"name": "sfdr_sweep", "testcase": "frequency_sweep", "out": str(BUILD / "runs/sfdr/sweep"),
                   "env": {"TB_SWEEP_STEP": str(sweep_step)}}]
    return out + [base | {"name": f"sfdr_mc_{a}_{b}", "testcase": "monte_carlo", "env": {"TB_TRIALS": f"{a}:{b}"},
                          "out": str(BUILD / "runs/sfdr" / f"mc_{a}_{b}")}
                  for a, b in zip(edges, edges[1:]) if b > a]


def execute(jobs, workers, quiet=False):
    before = rtl_hash()
    with ProcessPoolExecutor(workers) as pool:
        rows = []
        for r in pool.map(simulate, jobs):
            rows.append(r)
            if not quiet:
                print(f"{'FAIL' if r['failed'] else 'ok':4s} {r['job']:24s} seed {r['seed']:<6} "
                      f"{r['tests']:2d} tests {r['seconds']:6.1f} s  {' '.join(r['failed'])}", flush=True)
                if r["failed"]:
                    print(f"     log: {r['out']}/sim.log")
    assert rtl_hash() == before, "rtl/ changed during the run"
    return rows


def finish(rows, label):
    bad = sum(bool(r["failed"]) for r in rows)
    print(f"{label}: {sum(r['tests'] for r in rows)} tests in {len(rows)} simulations, {bad} simulations failed")
    return 1 if bad else 0


def write_rows(path, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", newline="") as fh:
        w = csv.DictWriter(fh, list(rows[0]))
        w.writeheader()
        w.writerows(rows)


def sfdr_summary(rows, save):
    import numpy as np
    from metrics import clopper_pearson
    load = lambda p: [{k: float(v) for k, v in r.items()} for r in csv.DictReader(open(p, newline=""))]
    files = {n: [Path(r["out"]) / f"{n}.csv" for r in rows if (Path(r["out"]) / f"{n}.csv").exists()] for n in ("sweep", "mc")}
    sweep, mc = (sum((load(p) for p in files[n]), []) for n in ("sweep", "mc"))
    if sweep:
        d = max(abs(r["rtl_sfdr"] - r["saved_model_12b"]) for r in sweep)
        print(f"sweep: {len(sweep)} tones, RTL min SFDR {min(r['rtl_sfdr'] for r in sweep):.2f} dBc "
              f"(uncorrected {min(r['raw_sfdr'] for r in sweep):.2f}), largest difference to saved model {d:.1e} dB")
    if mc:
        v = np.array([r["rtl_worst_sfdr"] for r in mc])
        d = max(abs(r["rtl_worst_sfdr"] - r["saved_worst_sfdr"]) for r in mc)
        lo, hi = clopper_pearson(int((v >= 60).sum()), len(v))
        print(f"monte carlo: {len(v)} ADCs, pass {(v >= 60).sum()}/{len(v)} (95 % CI {lo:.4f} to {hi:.4f}), "
              f"min {v.min():.2f}, 1st percentile {np.percentile(v, 1):.2f}, median {np.median(v):.2f} dBc, "
              f"largest difference to saved model {d:.1e} dB")
    if save and sweep and mc:
        write_rows(RESULTS / "rtl_frequency_sweep.csv", sweep)
        write_rows(RESULTS / "rtl_monte_carlo.csv", mc)


def one_fault(args):
    index, seed, length = args
    fault = faults.CONTROLS[index] if index < 0 else faults.FAULTS[index]
    extra = {"TB_EXTRA_PIPELINE": "1"} if "EXTRA_PIPELINE" in fault[1] else {}
    base = BUILD / "faults" / (f"{index:02d}_{fault[1]}" if index >= 0 else f"control{-index}")
    shutil.rmtree(base, ignore_errors=True)
    faults.apply(fault, RTL, base / "rtl")
    suites = list(SUITES) if index < 0 else ([fault[2]] if fault[2] else []) + ([] if len(fault) > 4 else ["correction_top"])
    row = {"category": fault[0], "fault": fault[1], "control": index < 0}
    for n in suites:
        top, module = SUITES[n]
        try:
            folder = build(top, "fault", base / "rtl", base)
        except (SystemExit, Exception) as e:
            row[n] = f"BUILD ERROR {e}"
            continue
        r = simulate({"name": n, "top": top, "module": module, "build": str(folder), "seed": seed, "length": length, "env": extra,
                      "out": str(base / "runs" / n)})
        row[n] = r["failed"]
        row[n + "_tests"] = r["tests"]
    return row


def run_faults(args):
    before = rtl_hash()
    for f in faults.FAULTS + faults.CONTROLS:                         # a stale pattern fails before anything is built
        faults.mutate(f, RTL)
    todo = [(i, args.seeds[0], args.length) for i in range(-len(faults.CONTROLS), len(faults.FAULTS))]
    ok, table = True, []
    with ProcessPoolExecutor(args.jobs) as pool:
        for row in pool.map(one_fault, todo):
            suites = [s for s in SUITES if s in row]
            control = row["control"]
            real = all(isinstance(row[s], list) and row[f"{s}_tests"] for s in suites)     # it ran; not a crash
            good = real and all(bool(row[s]) != control for s in suites)
            ok &= good
            status = ("clean" if control else "detected") if good else "PROBLEM"
            print(f"{status:9s} {row['category']:11s} {row['fault']:36s} " + "  ".join(
                f"{s}: {len(row[s]) if isinstance(row[s], list) else row[s]}/{row.get(s + '_tests', 0)} failed" for s in suites),
                flush=True)
            table.append({"category": row["category"], "fault": row["fault"], "status": status,
                          "suites": " ".join(suites), "failing_tests": " ".join(
                              f"{s}.{t}" for s in suites if isinstance(row[s], list) for t in row[s])})
    assert rtl_hash() == before, "rtl/ changed during fault injection"
    write_rows(RESULTS / "fault_injection.csv", table)
    print(f"faults: {sum(r['status'] == 'detected' for r in table)}/{len(faults.FAULTS)} detected, "
          f"{sum(r['status'] == 'clean' for r in table)}/{len(faults.CONTROLS)} controls clean, rtl/ unchanged")
    return 0 if ok else 1


def run_coverage(args):
    from tb import coverage
    jobs = suite_jobs(list(SUITES), args.seeds, args.length, "coverage", args.jobs)
    rows = execute(jobs, args.jobs)
    outs = [Path(r["out"]) for r in rows]
    text, hit, declared = coverage.report(coverage.merge([o / "functional.json" for o in outs if (o / "functional.json").exists()]))
    folder = BUILD / "coverage"
    shutil.rmtree(folder, ignore_errors=True)
    folder.mkdir(parents=True)
    lines = [f"Seeds {args.seeds}, length {args.length}. Only stimulus that passed its check is counted.\n",
             f"## Functional: {hit}/{declared} bins\n", text]
    # structural coverage of the integration level, then of each module bench
    lines.append("## Structural (Verilator), points hit at least once\n\n| Bench | Line | Branch | Expression | Toggle |\n|---|---|---|---|---|")
    for n in SUITES:
        dats = [str(o / "coverage.dat") for r, o in zip(rows, outs) if r["job"] == n]
        merged = folder / f"{n}.dat"
        subprocess.run(["verilator_coverage", "--write", str(merged), *dats], check=True, stdout=subprocess.DEVNULL)
        kinds = {}
        for m in re.finditer(r"^C '(.*)' (\d+)$", merged.read_text(), re.M):
            kind = re.search(r"\x01page\x02v_(\w+)", m[1])
            kind = kind[1] if kind else "other"
            a = kinds.setdefault(kind, [0, 0])
            a[0] += int(m[2]) > 0
            a[1] += 1
        cell = lambda k: "{}/{}".format(*kinds[k]) if k in kinds else "-"
        lines.append(f"| {n} | {cell('line')} | {cell('branch')} | {cell('expr')} | {cell('toggle')} |")
    subprocess.run(["verilator_coverage", "--annotate", str(folder / "annotated"), "--annotate-min", "1",
                    str(folder / "correction_top.dat")], check=True, stdout=subprocess.DEVNULL)
    report = "# RTL coverage report\n\n" + "\n".join(lines) + "\n"
    RESULTS.mkdir(parents=True, exist_ok=True)
    (RESULTS / "coverage.md").write_text(report)
    print(report)
    print(f"annotated sources: {folder / 'annotated'}")
    return finish(rows, "coverage")


def main():
    logging.disable(logging.INFO)
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("command", choices=[*SUITES, "quick", "full", "sfdr", "faults", "coverage"])
    p.add_argument("--seeds", type=lambda s: [int(v) for v in s.split(",")], default=None, help="comma separated")
    p.add_argument("--length", type=int, default=None, help="vectors or clock cycles per random test")
    p.add_argument("--trials", type=int, default=None, help="Monte Carlo ADCs, at most 1000")
    p.add_argument("--jobs", type=int, default=min(8, os.cpu_count() or 1))
    p.add_argument("--waves", action="store_true", help="single suites only")
    p.add_argument("--testcase", default=None, help="single suites only")
    a = p.parse_args()
    if shutil.which("verilator") is None:
        sys.exit("verilator is not on PATH; see verif/README.md")
    full = a.command == "full"
    a.seeds = a.seeds or (list(range(1, 9)) if full else [1, 2, 3, 4] if a.command == "coverage" else [1])
    a.length = a.length or {"full": 20000, "coverage": 8000}.get(a.command, 2000)
    if a.command == "faults":
        return run_faults(a)
    if a.command == "coverage":
        return run_coverage(a)
    if a.command in SUITES:
        rows = execute(suite_jobs([a.command], a.seeds, a.length, "waves" if a.waves else "plain", a.jobs,
                                  testcase=a.testcase), a.jobs)
        for r in rows if a.waves else []:
            print(f"waveform: {r['out']}/dump.vcd")
        return finish(rows, a.command)
    trials = a.trials or (1000 if a.command != "quick" else 8)
    jobs = [] if a.command == "sfdr" else suite_jobs(list(SUITES), a.seeds, a.length, jobs=a.jobs, tag=a.command)
    jobs += sfdr_jobs(trials, 1 if a.command != "quick" else 6, a.jobs * (3 if trials > 100 else 1), a.jobs)
    rows = execute(jobs, a.jobs)
    sfdr_summary([r for r in rows if r["job"].startswith("sfdr")], save=trials == 1000)
    return finish(rows, a.command)


if __name__ == "__main__":
    sys.exit(main())
