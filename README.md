# TI-ADC digital calibration

Behavioural model and algorithm characterization for a four-channel, 10-bit, 400 MS/s
time-interleaved ADC with foreground gain, offset and timing-skew calibration. The correction datapath RTL is in `rtl/`.

The results and the recommended RTL specification are in
[docs/characterization_report.md](docs/characterization_report.md).

The RTL is verified with cocotb and Verilator: see [verif/README.md](verif/README.md) and
[docs/rtl_verification_report.md](docs/rtl_verification_report.md).

## Setup

    python -m venv .venv                 # skip if .venv exists
    .venv/bin/pip install -r requirements.txt

## Run

    .venv/bin/python characterization/run_all.py            # everything, about 1 minute on 16 threads
    .venv/bin/python characterization/run_all.py --quick    # smoke test, about 10 seconds
    .venv/bin/python -m pytest                              # tests, about 40 seconds with ngspice and SKY130

Single experiments (each accepts `--quick`). Run `fir_comparison` first; `pareto` needs the CSV
files of the sweep and Monte Carlo stages.

| Script in `characterization/` | Purpose |
|---|---|
| `fir_comparison.py` | Design and verify 35 differentiators |
| `frequency_sweep.py` | SFDR, SNDR, ENOB and spurs over all 1024 odd bins |
| `coefficient_optimization.py` | Rounded, power-of-two, CSD and integer-minimax coefficients |
| `precision_sweep.py` | Word lengths with the bit-accurate model |
| `monte_carlo.py` | 1000 time-domain trials and 50 000 analytic trials |
| `sensitivity.py` | One-at-a-time sensitivity, aperture jitter, common delay |
| `pareto.py` | Complexity estimates and architecture selection |

Run on its own after `monte_carlo.py`: `rounding_pareto.py` compares rounding points in the 9-tap
datapath (output only, after gain and offset, after the slope), about 1 minute.

Not part of `run_all.py`, because they need ngspice and a SKY130 PDK:

| Script | Purpose |
|---|---|
| `sky130_skew.py` | Channel skew from SKY130 mismatch models, about 3 minutes |
| `skew_scenarios.py` | Pass rate at realistic skew levels; run after `sky130_skew.py` |
| `sky130_skew_drift.py` | Skew change with temperature and supply |

All settings, including the assumed mismatch distributions, are in `characterization/config.toml`.
Full results go to `results/characterization/`, quick results to `results/characterization_quick/`.

## Layout

    model/              floating-point and bit-accurate models, FIR design, metrics, cost estimates
    characterization/   experiments and configuration
    tests/              pytest suite for the models
    rtl/                SystemVerilog correction datapath
    verif/              cocotb testbenches, coverage and fault injection
    baseline/           untouched copy of the original source and results, with checksums
    results/            original plots, plus characterization/

The original demos still work: `.venv/bin/python model/main.py` and `model/sweep.py`. They write to
`results/` and overwrite the original plots there; `baseline/results/` keeps the originals.
