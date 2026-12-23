"""Channel-to-channel sampling skew of SKY130 clock paths, from foundry mismatch models.

Many copies of one clock path are driven by the same edge. Each copy draws its own
device mismatch from the PDK (corner *_mm), so the spread of the delays is the
skew between nominally identical channels. Schematic level: wiring mismatch,
layout gradients and supply differences are NOT included; the load study gives
the delay per femtofarad needed to budget the wiring.

Needs ngspice and a SKY130 PDK. Set PDK_PATH to the sky130A folder, or keep it
under ~/.volare or ~/.ciel.
"""
import os
import re
import subprocess
import tempfile
from concurrent.futures import ProcessPoolExecutor

from common import *

LOAD_FF = 100                       # switch gates plus local wiring, per channel
COPIES = 24                          # per ngspice run; several seeds are pooled
CELL = "sky130_fd_sc_hd__"
PATHS = {                            # cells after the last point shared by the channels
    "1 large buffer": ["clkbuf_16"],
    "3-stage buffer chain": ["clkbuf_4", "clkbuf_8", "clkbuf_16"],
    "flip-flop + 2 buffers": ["dfxtp_4", "clkbuf_4", "clkbuf_16"],
    "small flip-flop + 3 small buffers": ["dfxtp_1", "clkbuf_2", "clkbuf_2", "clkbuf_2"],
}
CORNERS = {"tt, 1.80 V, 27 C": ("tt", 1.8, 27), "ss, 1.62 V, 100 C": ("ss", 1.62, 100),
           "ff, 1.98 V, -40 C": ("ff", 1.98, -40)}


def find_pdk():
    if os.environ.get("PDK_PATH"):
        return Path(os.environ["PDK_PATH"])
    for base in (".volare", ".ciel"):
        for p in sorted((Path.home() / base).glob("**/versions/*/sky130A")):
            if (p / "libs.tech/ngspice/sky130.lib.spice").exists():
                return p
    raise SystemExit("SKY130 PDK not found; set PDK_PATH")


def simulate(pdk, cells, corner, vdd, temp, seed, copies, loads=None, mismatch=True):
    """Delay from the common clock edge to every copy's output, seconds."""
    loads = loads or [LOAD_FF] * copies
    lines = ["* SKY130 clock-path skew",
             f'.lib "{pdk}/libs.tech/ngspice/sky130.lib.spice" {corner}{"_mm" if mismatch else ""}',
             f'.include "{pdk}/libs.ref/sky130_fd_sc_hd/spice/sky130_fd_sc_hd.spice"',
             f".option seed={seed}", f".temp {temp}", f"vdd vdd 0 {vdd}",
             f"vck ck 0 pulse(0 {vdd} 0.2n 50p 50p 0.85n 1.8n)", f"vd d 0 pulse(0 {vdd} 1.3n 50p 50p 20n 40n)"]
    for i, load in enumerate(loads):
        node = "ck"
        for s, cell in enumerate(cells):
            out = f"n{i}_{s}"
            pins = f"{node} d" if cell.startswith("dfx") else node
            lines.append(f"x{i}_{s} {pins} 0 0 vdd vdd {out} {CELL}{cell}")
            node = out
        lines.append(f"cl{i} {node} 0 {load}f")
    # A flip-flop path is measured on the 2nd clock edge: the 1st loads a 0 and
    # D rises in between. Buffer paths use the 1st edge.
    half, edge, clocked = vdd / 2, 1, cells[0].startswith("dfx")
    ends = " ".join(f"v(n{i}_{len(cells) - 1})" for i in range(len(loads)))
    lines += [f".save v(ck) {ends}", f".tran 2p {4.2 if clocked else 1.6}n", ".control", "run"]
    lines += [f"meas tran d{i} trig v(ck) val={half} rise={2 if clocked else 1} targ v(n{i}_{len(cells) - 1}) val={half} rise={edge}"
              for i in range(len(loads))]
    lines += [f"meas tran slew trig v(n0_{len(cells) - 1}) val={0.4 * vdd} rise={edge} "
              f"targ v(n0_{len(cells) - 1}) val={0.6 * vdd} rise={edge}", "quit", ".endc", ".end"]
    with tempfile.TemporaryDirectory() as tmp:
        Path(tmp, "run.spice").write_text("\n".join(lines) + "\n")
        Path(tmp, ".spiceinit").write_text(
            "set ngbehavior=hsa\nset ng_nomodcheck\nset num_threads=1\n")
        r = subprocess.run(["ngspice", "-b", "run.spice"], cwd=tmp, capture_output=True, text=True, timeout=300)
    values = dict(re.findall(r"^(d\d+|slew)\s*=\s*([-+.\deE]+)", r.stdout, re.M))
    if len(values) != len(loads) + 1:
        raise RuntimeError(f"ngspice returned {len(values)} of {len(loads) + 1} results\n{(r.stdout + r.stderr)[-1500:]}")
    return np.array([float(values[f"d{i}"]) for i in range(len(loads))]), 0.2 * vdd / float(values["slew"])


def main(cfg, out):
    pdk = find_pdk()
    quick = cfg["quick_mode"]
    corners = dict(list(CORNERS.items())[:1]) if quick else CORNERS
    seeds = {c: [1] if quick else [1, 2] if c.startswith("ff") else [1, 2, 3, 4, 5, 6] if c.startswith("ss") else [1, 2, 3, 4] for c in corners}
    with ProcessPoolExecutor(max_workers=14) as pool:
        jobs = {(p, c, s): pool.submit(simulate, pdk, PATHS[p], *corners[c], s, COPIES)
                for p in PATHS for c in corners for s in seeds[c]}
        step = {p: pool.submit(simulate, pdk, PATHS[p], *CORNERS["tt, 1.80 V, 27 C"], 1, 2, [LOAD_FF, LOAD_FF + 10], False)
                for p in PATHS}
        res = {k: f.result() for k, f in jobs.items()}
        step = {p: f.result()[0] for p, f in step.items()}
    rows, raw = [], []
    for p in PATHS:
        for c in corners:
            d = np.concatenate([res[p, c, s][0] for s in seeds[c]]) * 1e12
            slew = res[p, c, 1][1] * 1e-12                 # V/ps
            # Sampling switch: Vth spread divided by clock slope, 10/0.15 um nfet
            vth = 3.356e-3 / np.sqrt(10 * 0.15)
            row = {"path": p, "corner": c, "copies": len(d), "mean_delay_ps": d.mean(),
                   "sigma_ps": d.std(ddof=1), "sigma_rel_error": 1 / np.sqrt(2 * (len(d) - 1)),
                   "switch_vth_sigma_ps": vth / slew,
                   "load_sensitivity_ps_per_ff": (step[p][1] - step[p][0]) * 1e12 / 10}
            rows.append(row)
            raw += [{"path": p, "corner": c, "delay_ps": v} for v in d]
            print(f"{p:36s}{c:20s} n={len(d)} delay {row['mean_delay_ps']:7.1f} ps  sigma {row['sigma_ps']:.2f} ps  "
                  f"switch {row['switch_vth_sigma_ps']:.2f} ps  load {row['load_sensitivity_ps_per_ff']:.3f} ps/fF")
    write_csv(out / "sky130_skew.csv", rows)
    write_csv(out / "sky130_skew_raw.csv", raw)


if __name__ == "__main__":
    run_script(main, __doc__)
