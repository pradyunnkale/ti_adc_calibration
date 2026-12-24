# RTL verification report: TI-ADC correction datapath

24 December 2026. cocotb 2.1.0, Verilator 5.054. How to run it: [verif/README.md](../verif/README.md).

## Result

**No arithmetic, channel-mapping or latency error was found. The RTL matches `model/fixed_point.py` bit for bit on every
compared sample.** Two integration behaviours need a decision (findings 1 and 2). Neither the RTL nor the model was changed.

| Check | Result |
|---|---|
| Full regression: 5 suites x 8 seeds, 1000 ADCs, 49 tones | 315 of 315 tests pass |
| Functional coverage | 317 of 317 declared bins |
| Structural coverage, `correction_top` | Lines 10/10, expressions 4/4, toggles 2782/2830 |
| Fault injection | 26 of 26 faults detected; 2 of 2 controls clean |

## SFDR of the RTL output (12 bits)

| Study | RTL | Difference to saved model results |
|---|---|---|
| Deterministic ADC, 49 tones to 150 MHz | Minimum 65.97 dBc at 137.6 MHz (35.74 uncorrected) | None in the 8 saved digits |
| Monte Carlo, 1000 ADCs x 16 tones | 1000/1000 reach 60 dBc; minimum 63.92, 1st percentile 66.19, median 73.25 dBc | None in the 8 saved digits |

The comparison is with `fixed_vs_float.csv` and `mc_worst_sfdr_per_trial.csv`. The RTL processes the same
input codes, so agreement confirms the implementation. It adds no evidence about the assumed mismatch statistics.

## Findings

1. **Changing `skew_coeff` can corrupt the last word of a burst.** `skew_coeff` reaches `corrected_out` through logic only.
   If it changes in the cycle after the last valid input, `corrected_out` changes while `valid_out` is still
   high, before a downstream register captures it. Either hold skew one cycle longer than `valid_in`, or
   register the coefficient or the output. Test: `skew_change_reaches_a_valid_output`.
2. **Registers do not switch on the same sample.** During streaming, new gain and offset act on the word being captured,
   but new skew acts on a word captured earlier. This matters only if calibration writes registers
   while data is flowing. The specification does not define it. Test: `register_update_while_streaming`.
3. **Each gap in `valid_in` costs two output words.** A burst of M words gives M - 2 outputs, because the first and last
   lack a neighbour. This is consistent behaviour, but a one-cycle gap is not free. The final word of a
   stream needs one more word behind it to come out.
4. **Outputs are not registered.** Window register, FIR, skew multiplier and saturation form one path. This is not a
   functional error, but it is likely the critical path in synthesis.
5. **`fir_differentiator` relies on the input range.** Its accumulator can overflow if samples exceed about +-5241 codes. The
   datapath produces at most -4736 to 4727, so it cannot happen here. It matters only if the module is reused.
6. **Lint:** `-Wall` reports WIDTHEXPAND on the three FIR shift-add lines, and unused low bits after rounding.
   Both are intended (signed extension, discarded fractions). `make lint` waives these two classes and is otherwise clean.

## Latency

An output word is valid just after the clock edge that captures the **next** word, which is the second rising
edge counting the word's own. `valid_out` first rises on the third consecutive valid word. Reset is asynchronous.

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
| Gap and reset control | 2 | 2 |

Faults are applied to copies in `verif/build/`, and `rtl/` is hashed before and after. Each fault in a single module is
caught by both that module's suite and `correction_top`. The controls are an unmodified copy and a copy with one extra output
register, which passes once the bench is told about it. Full list:
[fault_injection.csv](../results/rtl_verification/fault_injection.csv).

## Failures during development

- One hand-computed expected value was wrong: `(511, 2047, 511)` gives 4726.5005, so 4727, not 4726. The RTL was right. Exact
  fractions and the model's width table confirm it.
- The extra-register control first failed on the last word of bursts. That exposed finding 1. The bench now
  holds skew for the extra cycle and tests the hazard separately.
- Two fault patterns first failed to match the source, because the RTL uses tabs. Patterns are now checked before any build.

## Limits

- **Functional bins are self-chosen.** Full coverage means every listed case occurred and was checked. It is not a proof.
- **48 toggle points are never hit** and cannot be: they are constant-zero bits (14 in `adc_aligned`, 9 in
  `offset_aligned`, bit 0 of `term2`).
- **Two-state simulation.** Verilator has no X. Registers start with random values instead, seeded per run.
- **RTL only.** No timing, gate-level, clock-domain or reset-recovery checks.
- **Module inputs stay in the reachable range** for the FIR and timing blocks. `sample_buffer` is tested over all 14-bit codes.
- **The model has static registers.** Updates during streaming are checked only against the second reference, and that test
  records current behaviour, not a requirement.
- **SFDR uses single tones** at the levels and frequencies of the existing characterization.

Data: [coverage.md](../results/rtl_verification/coverage.md),
[rtl_frequency_sweep.csv](../results/rtl_verification/rtl_frequency_sweep.csv),
[rtl_monte_carlo.csv](../results/rtl_verification/rtl_monte_carlo.csv).
