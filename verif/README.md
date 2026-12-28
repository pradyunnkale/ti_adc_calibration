# RTL verification

cocotb 2.x and Verilator environment for `rtl/`. Results and findings are in
[docs/rtl_verification_report.md](../docs/rtl_verification_report.md).

## Setup

    ../.venv/bin/pip install -r requirements.txt
    nix --extra-experimental-features 'nix-command flakes' build nixpkgs#verilator \
        -o ~/.local/share/ti-adc-tools/verilator

cocotb 2.x needs Verilator 5.036 or newer. The Makefile uses the Nix link above if it exists and
otherwise the `verilator` on PATH (`VERILATOR_BIN_DIR=/dir/bin` overrides both). Tested with cocotb 2.1.0,
Verilator 5.054, Python 3.14.

## Run (from `verif/`)

| Command | What it does | Time, 8 jobs |
|---|---|---|
| `make gain_offset` (or `sample_buffer`, `fir_differentiator`, `timing_correction`, `correction_top`) | One suite | seconds |
| `make quick` | All suites, 1 seed, 8 Monte Carlo ADCs, 10 tones | about 15 s with compilation |
| `make full` | All suites, 8 seeds x 20000, 1000 ADCs, 49 tones | a few minutes |
| `make sfdr` | Frequency sweep and Monte Carlo only | under 1 min |
| `make coverage` | Functional and structural coverage | about 20 s |
| `make faults` | Fault injection on copies of the RTL | about 3 min |
| `make gates` | `correction_top` and SFDR on the newest `runs/*/final` netlist, plus a copy with one wrong gate that must fail. `NETLIST=path` picks another | about 3 min |
| `make waves TEST=correction_top CASE=directed_fir_impulse_response` | VCD for GTKWave or Surfer | seconds |
| `make lint`, `make clean` | | |

Options: `SEEDS=1,2,3 LENGTH=20000 TRIALS=100 JOBS=4`. To reproduce a failure, use the printed suite and
seed with the same `LENGTH`, for example `make correction_top SEEDS=5 LENGTH=20000`. Logs are in
`build/runs/<run>/<suite>-seed<n>/sim.log`. Any failing test, crash or missing result gives a nonzero exit.

## Structure

| File | Role |
|---|---|
| `tb/contract.py` | Port ranges, latency and rounding points of the RTL, as literal numbers |
| `tb/golden.py` | Adapter to `model/fixed_point.py`; the only place that converts C to `gain_delta` |
| `tb/reference.py` | Second, independent integer reference; does not import the model |
| `tb/stimulus.py` | Constrained-random values, and `Trace`: one row of pin values per clock |
| `tb/scoreboard.py` | Predicts (cycle, word, channel, value) and checks every cycle |
| `tb/stream.py` | Clocked driver and monitor |
| `tb/coverage.py` | Declared bins, sampled only after a check has passed |
| `tests/` | One test module per RTL module, plus `test_sfdr.py` |
| `faults.py`, `run.py` | Fault list; build, parallel runs and reports |
| `gates.py` | Gate-level runs: port wrapper, SKY130 cell models, broken-gate control |

## Multiplier test

`make multiplier` checks a signed multiplier against `*` for every input pair (`tests/multiplier_tb.sv`,
plain SystemVerilog, no cocotb). The default is `booth_multiplier`; any module with ports `clk, a, b, product` works.

    make multiplier                                # booth_multiplier, 12x12, one register
    make multiplier MULT=my_module LATENCY=2       # another module

`LATENCY` is the number of registers from input to output (0 to 8, default 1). A new pair goes in every clock.

## Stimulus rules

- All `correction_top` inputs, including `skew_coeff`, change just after a rising clock edge, as if driven by flip-flops. Only
  reset is also asserted between edges, because it is asynchronous.
- Calibration is foreground: gain, offset and skew are static until the last output of a burst has been taken.
  The predictor rejects a trace that breaks this rule.

## Extending it

- **Adding or removing a pipeline stage:** change that module's `*_DELAY` in `tb/contract.py`. The module bench and
  `correction_top` both follow it. `make faults` proves this on a copy of the RTL with one extra output register.
- **Calibration engine:** add its suite to `SUITES` in `run.py` and its bins to `DECLARED` in `tb/coverage.py`.
  `model/calibration.py` holds the reference estimators. At top level it would drive the registers that
  `Trace` drives now, so the predictor and scoreboard can stay.
