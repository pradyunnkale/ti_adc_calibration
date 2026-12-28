"""Gate-level simulation: the correction_top and SFDR suites on a synthesized or routed netlist.

The netlist is flat, so a wrapper restores the RTL's array ports and the tests run unchanged. Cells are the
PDK's functional models without delays: this checks logic, not timing. A second copy with one wrong gate must fail.
"""
import argparse
import logging
import os
import re
import shutil
import sys
import time
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import run

# Set at import, so that pool workers see the same options.
run.BASE_ARGS = ["-Wno-fatal", "-Wno-lint", "-Wno-UNOPTFLAT", "-Wno-MULTITOP", "-Wno-TIMESCALEMOD", "-Wno-STMTDLY",
                 "--no-timing", "-DFUNCTIONAL", "-DUNIT_DELAY=", "--x-initial", "unique", "--x-assign", "unique", "-O3"]
run.VARIANTS = {"plain": ["-CFLAGS", "-O1"]}
CELLS = "sky130_fd_sc_hd/verilog/sky130_fd_sc_hd.v"
# Element 0 of an unpacked port is the most significant field of the flat netlist port.
ARRAYS = {"adc_in": ("input", 10), "gain_delta": ("input", 12), "offset_coeff": ("input", 10),
          "skew_coeff": ("input", 12), "corrected_out": ("output", 12)}
# Verilator has no sequential table primitives; these are the equivalents of the ones used here.
PRIMITIVES = """`timescale 1ns/1ps
module sky130_fd_sc_hd__udp_dff$P (output reg Q, input D, input CLK);
  always @(posedge CLK) Q <= D;
endmodule
module sky130_fd_sc_hd__udp_dff$PR (output reg Q, input D, input CLK, input RESET);
  always @(posedge CLK or posedge RESET) if (RESET) Q <= 1'b0; else Q <= D;
endmodule
module sky130_fd_sc_hd__udp_mux_2to1 (output X, input A0, input A1, input S);
  assign X = S ? A1 : A0;
endmodule
module sky130_fd_sc_hd__udp_mux_2to1_N (output Y, input A0, input A1, input S);
  assign Y = ~(S ? A1 : A0);
endmodule
"""


def wrapper():
    ports = "".join(f",\n  {d} logic signed [{w - 1}:0] {n}[4]" for n, (d, w) in ARRAYS.items())
    pins = "".join(f",\n    .{n}({{{', '.join(f'{n}[{i}]' for i in range(4))}}})" for n in ARRAYS)
    return ("module correction_top (\n  input logic clk, input logic n_rst, input logic valid_in, output logic valid_out"
            f"{ports}\n);\n  correction_top_gates gates (.clk, .n_rst, .valid_in, .valid_out{pins}\n  );\nendmodule\n")


def newest_netlist():
    found = sorted(run.ROOT.glob("runs/*/final/nl/correction_top.nl.v"), key=lambda p: p.stat().st_mtime)
    if not found:
        sys.exit("no runs/*/final/nl/correction_top.nl.v; pass NETLIST=path")
    return found[-1]


def cell_models():
    roots = [Path(os.environ["PDK_ROOT"])] if "PDK_ROOT" in os.environ else [Path.home() / ".ciel", Path.home() / ".volare"]
    found = sorted({p.resolve() for r in roots for p in r.glob(f"**/{CELLS}")}, key=lambda p: p.stat().st_mtime)
    if not found:
        sys.exit(f"{CELLS} not found; set PDK_ROOT")
    return found[-1]


def break_one_gate(text):
    """Turn one XOR in the middle of the netlist into an OR."""
    gates = list(re.finditer(r"\bsky130_fd_sc_hd__xor2(?=_1 )", text))
    if not gates:
        raise ValueError("no xor2_1 to break")
    m = gates[len(gates) // 2]
    return text[:m.start()] + "sky130_fd_sc_hd__or2" + text[m.end():]


def prepare(netlist, folder, broken):
    text = netlist.read_text()
    if len(re.findall(r"^module correction_top\b", text, re.M)) != 1:
        sys.exit(f"{netlist} is not a flat correction_top netlist")
    text = re.sub(r"^module correction_top\b", "module correction_top_gates", text, flags=re.M)
    shutil.rmtree(folder / "src", ignore_errors=True)
    (folder / "src").mkdir(parents=True)
    (folder / "src/netlist.sv").write_text(break_one_gate(text) if broken else text)
    (folder / "src/wrapper.sv").write_text(wrapper())
    (folder / "src/cells.sv").write_text(PRIMITIVES + cell_models().read_text())


def build(folder):
    return run.build("correction_top", rtl=folder / "src", base=folder)


def main():
    logging.disable(logging.INFO)
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--netlist", type=Path, default=None, help="default: the newest runs/*/final netlist")
    p.add_argument("--seeds", type=lambda s: [int(v) for v in s.split(",")], default=list(range(1, 9)))
    p.add_argument("--length", type=int, default=20000)
    p.add_argument("--trials", type=int, default=100)
    p.add_argument("--jobs", type=int, default=min(8, os.cpu_count() or 1))
    a = p.parse_args()
    if shutil.which("verilator") is None:
        sys.exit("verilator is not on PATH; see verif/README.md")
    netlist = (a.netlist or newest_netlist()).resolve()
    print(f"netlist: {netlist}")
    good, bad = run.BUILD / "gates/netlist", run.BUILD / "gates/broken"
    prepare(netlist, good, False)
    prepare(netlist, bad, True)
    t0 = time.time()
    with ProcessPoolExecutor(2) as pool:
        good_sim, bad_sim = pool.map(build, [good, bad])
    print(f"compiled in {time.time() - t0:.0f} s", flush=True)

    base = {"top": "correction_top", "module": "test_correction_top", "build": str(good_sim), "length": a.length}
    jobs = [base | {"name": "correction_top", "seed": s, "out": str(good / f"runs/seed{s}")} for s in a.seeds]
    sfdr = base | {"module": "test_sfdr", "seed": 1, "length": 0}
    jobs.append(sfdr | {"name": "sfdr_sweep", "testcase": "frequency_sweep", "out": str(good / "runs/sweep"),
                        "env": {"TB_SWEEP_STEP": "1"}})
    edges = [a.trials * i // a.jobs for i in range(a.jobs + 1)]
    jobs += [sfdr | {"name": f"sfdr_mc_{x}_{y}", "testcase": "monte_carlo", "out": str(good / f"runs/mc_{x}_{y}"),
                     "env": {"TB_TRIALS": f"{x}:{y}"}} for x, y in zip(edges, edges[1:]) if y > x]
    rows = run.execute(jobs, a.jobs)
    run.sfdr_summary([r for r in rows if r["job"].startswith("sfdr")], save=False)
    status = run.finish(rows, "gates")

    r = run.simulate(base | {"name": "broken", "build": str(bad_sim), "seed": 1, "length": 2000, "out": str(bad / "runs")})
    caught = r["tests"] > 0 and bool(r["failed"])                    # it ran and failed; a crash does not count
    print(f"control, one wrong gate: {'detected' if caught else 'PROBLEM'} ({len(r['failed'])}/{r['tests']} tests failed)")
    return status or (0 if caught else 1)


if __name__ == "__main__":
    sys.exit(main())
