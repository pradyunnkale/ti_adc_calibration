# RTL verification report: TI-ADC correction datapath

27 December 2026, for the pipelined datapath with `booth_multiplier` and the two-stage FIR. cocotb 2.1.0, Verilator 5.054. How to run it: [verif/README.md](../verif/README.md).

## Result

**No arithmetic, channel-mapping or latency error was found. The RTL matches `model/fixed_point.py` bit for bit on every
compared sample.** Neither the RTL nor the model was changed.

| Check | Result |
|---|---|
| Full regression: 5 suites x 8 seeds, 1000 ADCs, 49 tones | 317 of 317 tests pass (12 jobs; the count depends on how the Monte Carlo is split) |
| `booth_multiplier` against `*`, exhaustive | All 16,777,216 input pairs match |
| Functional coverage | 316 of 316 declared bins |
| Structural coverage, `correction_top` | Lines 19/19, branches 2/2, expressions 639/642, toggles 5506/6060 |
| Fault injection | 35 of 35 faults detected; 2 of 2 controls clean |
| Gate level, routed netlist: 8 seeds, 100 ADCs, 49 tones | 105 of 105 tests pass (8 jobs); a copy with one wrong gate fails |

## SFDR of the RTL output (12 bits)

| Study | RTL | Difference to saved model results |
|---|---|---|
| Deterministic ADC, 49 tones to 150 MHz | Minimum 65.97 dBc at 137.6 MHz (35.74 uncorrected) | None in the 8 saved digits |
| Monte Carlo, 1000 ADCs x 16 tones | 1000/1000 reach 60 dBc; minimum 63.92, 1st percentile 66.19, median 73.25 dBc | None in the 8 saved digits |

The comparison is with `fixed_vs_float.csv` and `mc_worst_sfdr_per_trial.csv`. The RTL processes the same
input codes, so agreement confirms the implementation. It adds no evidence about the assumed mismatch statistics.

## Operating assumptions

- Inputs, including `skew_coeff`, come from registers on the same clock and change just after a rising edge.
- Calibration is foreground. Coefficients change only after the last output of a burst has been taken, never during
  processing. Behaviour outside this rule is not tested. Background calibration would need it revisited, because
  the coefficients do not travel through the whole pipeline with their data.

## Findings

1. **Each gap in `valid_in` costs two output words.** A burst of M words gives M - 2 outputs, because the first and last
   lack a neighbour. This is consistent behaviour, but a one-cycle gap is not free. The final word of a
   stream needs one more word behind it to come out.
2. **Outputs come from logic, not directly from a register.** The final rounding and saturation follow the last register, so
   their delay adds to whatever reads `corrected_out`. This is not a functional error.
3. **`fir_differentiator` relies on the input range.** Its accumulator can overflow if samples exceed about +-5241 codes. The
   datapath produces at most -4736 to 4727, so it cannot happen here. It matters only if the module is reused.
4. **Lint:** `-Wall` reports WIDTHEXPAND on the three FIR shift-add lines, and unused low bits after rounding.
   Both are intended (signed extension, discarded fractions). `make lint` waives these two classes and is otherwise clean.

## Latency

Each word leaves 9 rising edges after it is applied, counting the edge that captures it. One edge captures the word in the
first pipeline register, and one is for the **next** word, which the FIR needs. The other seven are pipeline registers.

| Block | Registers |
|---|---|
| `gain_offset` | 2: inside the Dadda tree, product |
| `sample_buffer` | 1, plus 1 to wait for the next word |
| `fir_differentiator` | 2: weighted differences, slope; the centre sample is delayed to match |
| `timing_correction` | 3: inside the Dadda tree, product, result |

Throughput is still one word per clock. `valid_out` stays aligned with the data through bursts, gaps and resets. Reset is
asynchronous. The module benches apply a new vector every clock and require each result at exactly the delay above.

## Gate-level simulation

`make gates` runs the `correction_top` and SFDR suites on a flat netlist, using the SKY130 functional cell models. The
synthesized netlist, `pnr_v2` and `pnr_v3_cts180` (including clock tree and hold buffers) all pass. On all three, the SFDR results
equal the saved model results. Replacing one XOR with an OR makes the suite fail, so it can see a single wrong gate.

There are no gate delays, so this checks logic, not timing. Setup and hold come from static timing analysis.

## Independence of the checks

- **Directed tests** use hand-computed literals or exact fractions. The scoreboard gets these values directly, not from the
  model. They cover signs, ties, extremes, saturation, impulse, constant, ramp, channel order, reset, valid and latency.
- **Model comparison** requires exact integers. A second reference, written from the specification table and not importing
  the model, must also agree with the model on random traces.
- **`gain_delta` versus C:** all 4096 register codes are checked against the full 16-bit coefficient in exact fractions at six
  input codes. The 12-bit port covers the model's C range, 14336 to 18431, exactly.
- **`np.roll`:** plain bursts are compared only on words with a complete window (1 to M - 2). For SFDR, each record is
  padded with its own last and first word. The stream then sees the model's circular windows, and all 4096 outputs count.

## Fault injection

| Category | Faults | Detected |
|---|---|---|
| Wrong coefficients, signs, gain representation, 16-bit offset overflow | 7 | 7 |
| Swapped or shifted channels | 6 | 6 |
| Truncation and ties rounded down, at all three rounding points | 6 | 6 |
| Saturation | 2 | 2 |
| Latency | 3 | 3 |
| Pipeline stages missing or misaligned | 5 | 5 |
| Multiplier: Booth encoding, final adder | 3 | 3 |
| Gap and reset control | 3 | 3 |

Faults are applied to copies in `verif/build/`, and `rtl/` is hashed before and after. Each fault in a single module is
caught by both that module's suite and `correction_top`, with one exception: a synchronous reset in `sample_buffer` is invisible
at the top, because `valid_out` has its own asynchronous reset. Only the module suite catches it. The controls are an unmodified copy and a copy with one extra output
register, which passes once the bench is told about it. Full list:
[fault_injection.csv](../results/rtl_verification/fault_injection.csv).

## Failures during development

- One hand-computed expected value was wrong: `(511, 2047, 511)` gives 4726.5005, so 4727, not 4726. The RTL was right. Exact
  fractions and the model's width table confirm it.
- The bench first drove inputs on the falling edge, so `skew_coeff` could change in the middle of a cycle. It also changed
  coefficients during and right after a burst. Neither occurs in this design. Inputs are now synchronous and static.
- Two fault patterns first failed to match the source, because the RTL uses tabs. Patterns are now checked before any build.

## Limits

- **Functional bins are self-chosen.** Full coverage means every listed case occurred and was checked. It is not a proof.
- **554 toggle points and 3 expression points are never hit** in `correction_top` and cannot be. They are constant bits: unused
  and fixed positions in the Booth and Dadda columns, and zeros in `adc_aligned`, `offset_aligned` and `term2`.
- **One Verilator warning is waived in the bench:** UNOPTFLAT on `kogge_stone_adder`. Its prefix stages share one array, which looks
  like a loop to Verilator, but each stage reads only the one before it.
- **Two-state simulation.** Verilator has no X. Registers start with random values instead, seeded per run.
- **No timing in simulation.** Gate-level runs have no delays, and there are no clock-domain or reset-recovery checks.
- **Module inputs stay in the reachable range** for the FIR and timing blocks. `sample_buffer` is tested over all 14-bit codes.
- **SFDR uses single tones** at the levels and frequencies of the existing characterization.

Data: [coverage.md](../results/rtl_verification/coverage.md),
[rtl_frequency_sweep.csv](../results/rtl_verification/rtl_frequency_sweep.csv),
[rtl_monte_carlo.csv](../results/rtl_verification/rtl_monte_carlo.csv).
