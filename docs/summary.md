# Digital calibration for a 4-channel time-interleaved ADC: modelling summary

**Status:** behavioural modelling is complete; RTL has not been started. All results are from simulation.

## Result

A 9-tap correction filter that needs no multipliers in the filter itself meets the 60 dBc target across the band. In a bit-accurate model, all 1000 randomly generated ADCs passed. The worst reached 63.9 dBc with a 12-bit output.

## Background

A time-interleaved ADC reaches a high sample rate by having several slower ADCs take turns sampling. Here, four 10-bit channels at 100 MS/s combine to give 400 MS/s. Small differences between channels create false tones (spurs) in the output spectrum. There are three kinds of difference:

- **Gain:** the channels scale the signal differently.
- **Offset:** the channels have different zero levels.
- **Timing skew:** the channels sample slightly early or late. This error grows with input frequency.

This project models a digital block that removes all three. The goal is to take it from behavioural model through RTL to a GDSII layout. The ADC itself is outside the scope and is represented by a Python model.

**Target:** spurious-free dynamic range (SFDR, the gap between the signal and the largest spur) of at least 60 dBc for inputs up to 150 MHz.

## How the correction works

1. Correct each channel's gain and offset.
2. Estimate the signal's slope with a short FIR filter that uses neighbouring samples from all channels.
3. Multiply the slope by the channel's known timing error, and subtract the result.

The planned hardware processes four samples per clock at 100 MHz. The gain, offset and skew values are measured once with known test signals, then held constant.

## Choosing the filter

Sixteen filters were compared on estimated hardware cost and on performance across 1000 random ADCs. Seven are Pareto-optimal, meaning no other filter tested is both cheaper and better:

| Taps | Coefficients | Cost (adder bits) | SFDR exceeded by 99% of ADCs (dBc) | Meets target |
|---|---|---|---|---|
| 5 | [15, -6]/16 | 1712 | 54.1 | No |
| 7 | [31, -10, 4]/32 | 1864 | 59.95 | No |
| 9 | [15, -6, 2, -1]/16 | 1984 | 64.9 | Yes |
| **9** | **[15, -6, 3, -1]/16** | **2060** | **66.5** | **Yes (selected)** |
| 9 | [120, -48, 20, -9]/128 | 2220 | 68.3 | Yes |
| 11 | [60, -25, 12, -5, 2]/64 | 2420 | 71.8 | Yes |
| 11 | [965, -402, 194, -88, 35]/1024 | 3264 | 72.2 | Yes |

*Cost is an estimate of the arithmetic in the whole four-lane datapath, not silicon area. SFDR here uses floating-point data and unrounded output. Coefficients are listed for one side; the other side is the same with opposite sign, and the centre tap is zero.*

The selected filter costs 4% more than the cheapest one that passes, and gains 1.6 dB of margin. Its coefficients reduce to shifts and adds. Nine taps is also the longest filter that needs only one clock of look-ahead with four samples per clock.

## Does it hold across different ADCs?

Each of the 1000 trials used a random ADC, tested at 16 input frequencies. A trial passed only if its worst frequency reached 60 dBc.

| Correction | Median SFDR (dBc) | Trials passed |
|---|---|---|
| None | 40.8 | 0% |
| Gain and offset only | 45.6 | 0.6% |
| Original 5-tap (Taylor) filter | 51.1 | 5.6% |
| **Selected filter, bit-accurate, 12-bit output** | **73.2** | **100%** |
| Selected filter, bit-accurate, 10-bit output | 70.2 | 100% |

With 1000 passes out of 1000, the 95% confidence interval puts the true pass rate at 99.63% or higher under the assumptions below.

## What limits performance

- **Timing skew dominates.** The main results assume a skew spread (one sigma) of 10 ps. In a separate 200-trial sweep, the pass rate was 100% at 15 ps, 97% at 20 ps and 81% at 30 ps.
- **Gain and offset spread had no measurable effect** in the floating-point sweeps, because calibration removes them.
- **The skew calibration frequency matters.** Calibration fails completely at 50, 100 and 150 MHz. The results use 156.25 MHz.
- **Signal level matters.** The results use a sine at 400 of 512 full-scale steps. Below about 100 steps, noise alone pulls SFDR under 60 dBc, even for a perfect ADC.

## Assumptions and limits

- Channel differences are assumed to be Gaussian, with one-sigma spreads of 1% gain, 2 LSB offset and 10 ps skew, plus 0.5 LSB of noise. These are not measurements of a real ADC, so the pass rates are not yield predictions.
- As a check on the 10 ps figure, two published 65 nm interleaved ADCs report skew of about 3 ps or less ([UC Berkeley](https://www2.eecs.berkeley.edu/Pubs/TechRpts/2012/EECS-2012-225.pdf), [Wei et al.](https://www.seas.ucla.edu/brweb/papers/Journals/Hegong_JSSC14.pdf)). This supports 10 ps for channels on one chip, but not for separate ADC chips.
- Changes in skew after calibration, for example with temperature or supply voltage, are not included in the pass rates.
- Area, power and timing are unknown until synthesis and layout.

## Next steps

1. Write the RTL and check that it matches the bit-accurate Python model exactly.
2. Synthesise it and replace the cost estimates with real area and timing.
3. Complete place and route, timing closure, and DRC and LVS checks to produce the GDSII.
