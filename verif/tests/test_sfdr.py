"""System level: SFDR of the RTL output against the saved characterization CSVs.

Each 4096-sample record is padded with its own last and first word, so the
stream reproduces the model's circular windows and all 4096 outputs exist. The
RTL must equal the model bit for bit AND give the SFDR in the saved results.
"""
import csv
import os

import numpy as np

import common
from fixed_point import quantise_parameters
from metrics import analyse_samples

from tb import contract, golden
from tb.env import OUT
from tb.harness import verify
from tb.scoreboard import Expected
from tb.stimulus import Trace
from tb.stream import play, start

SUITE = "sfdr"
RESULTS = common.ROOT / "results" / "characterization"
TOLERANCE_DB = 1e-4                 # CSV files keep 8 significant digits


async def records(dut, ports, raw, est):
    """(tones, N) raw codes of one ADC -> RTL output in input LSB, scoreboarded."""
    regs = quantise_parameters(*est, None, golden.FMT, fir_ints=list(golden.INTS))
    ports_regs = golden.rtl_regs(regs)
    want = golden.run(raw, *ports_regs).reshape(len(raw), -1, 4)
    traces, cycles, at = [], [], 0
    for y in raw:
        w = y.reshape(-1, 4)
        t = Trace.constant_registers(np.concatenate([w[:1], w[-1:], w, w[:1]]), *ports_regs)
        t.valid[0] = False                                      # flush the previous record
        traces.append(t)
        cycles.append(at + 3 + np.arange(len(w)))
        at += len(t)
    cycles = np.concatenate(cycles)
    traces.append(Trace.constant_registers(np.zeros((1 + contract.EXTRA_PIPELINE, 4)), *ports_regs,
                                           valid=[False] * (1 + contract.EXTRA_PIPELINE)))
    board = await play(dut, ports, Trace.join(traces), Expected(cycles + contract.EXTRA_PIPELINE, cycles - contract.LOOKAHEAD, want.reshape(-1, 4)))
    board.finish()
    return np.array(board.outputs, dtype=float).reshape(raw.shape) / 2 ** golden.FMT.out_frac


def save(name, rows):
    OUT.mkdir(parents=True, exist_ok=True)
    common.write_csv(OUT / name, rows)


@verify(SUITE)
async def monte_carlo(dut):
    """Trials TB_TRIALS = start:stop of the 1000-ADC study, 16 tones each."""
    cfg = golden.CFG
    first, last = map(int, os.environ.get("TB_TRIALS", "0:2").split(":"))
    bins = common.snap_bins(cfg["monte_carlo"]["freqs_hz"], cfg["test"]["fft_length"])
    with open(RESULTS / "mc_worst_sfdr_per_trial.csv", newline="") as fh:
        saved = {int(r["trial"]): float(r["fixed_12b_out"]) for r in csv.DictReader(fh)}
    ports = await start(dut)
    rows = []
    for trial in range(first, last):
        mm = common.draw_mismatch(cfg, [trial])
        est = common.calibrate(cfg, mm, [trial])
        raw = common.acquire(cfg, mm, [trial], bins)[0]
        out = await records(dut, ports, raw, tuple(e[0] for e in est))
        worst = analyse_samples(out, bins)["sfdr"].min()
        rows.append({"trial": trial, "rtl_worst_sfdr": worst, "saved_worst_sfdr": saved[trial],
                     "raw_worst_sfdr": analyse_samples(raw, bins)["sfdr"].min()})
    save("mc.csv", rows)
    bad = [r for r in rows if abs(r["rtl_worst_sfdr"] - r["saved_worst_sfdr"]) > TOLERANCE_DB]
    assert not bad, f"SFDR differs from the saved characterization: {bad[:3]}"
    assert min(r["rtl_worst_sfdr"] for r in rows) >= cfg["spec"]["sfdr_dbc"]


@verify(SUITE)
async def frequency_sweep(dut):
    """The deterministic ADC at the 49 tones of fixed_vs_float.csv."""
    import precision_sweep
    step = int(os.environ.get("TB_SWEEP_STEP", "1"))
    bench = precision_sweep.build_bench(golden.CFG)
    bins, est = bench["bins"], tuple(e[0] for e in bench["est"])
    saved = common.read_csv(RESULTS / "fixed_vs_float.csv")
    assert len(saved) == len(bins)
    pick = np.unique(np.r_[np.arange(0, len(bins), step), len(bins) - 1])
    ports = await start(dut)
    out = await records(dut, ports, bench["raw"][0][pick], est)
    sfdr = analyse_samples(out, bins[pick])["sfdr"]
    raw = analyse_samples(bench["raw"][0][pick], bins[pick])["sfdr"]
    save("sweep.csv", ({"freq_mhz": saved[i]["freq_mhz"], "rtl_sfdr": s, "raw_sfdr": u,
                        "saved_model_12b": saved[i]["Bit-accurate, 12-bit output"],
                        "saved_float": saved[i]["Float, unquantised output"]}
                       for i, s, u in zip(pick, sfdr, raw)))
    for i, s in zip(pick, sfdr):
        assert abs(s - saved[i]["Bit-accurate, 12-bit output"]) <= TOLERANCE_DB, f"bin {bins[i]}: {s}"
    assert sfdr.min() >= golden.CFG["spec"]["sfdr_dbc"]
