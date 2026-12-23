# TI-ADC calibration: algorithm characterization and recommended RTL specification

Four channels, 10 bits, 400 MS/s aggregate. Requirement: at least 60 dBc SFDR after calibration for
0-150 MHz inputs. All numbers come from the scripts in `characterization/` with master seed 20260101.
**The mismatch statistics are assumptions, not measured SKY130 data.** Section 9 checks the skew
assumption against SKY130 device models and published chips. Hardware numbers are
operation counts, not area, power or timing.

## 1. Summary

- **The original 5-tap Taylor filter does not meet the specification.** Its 78.4 dBc at 31.25 MHz falls
  to 44.2 dBc at 149.9 MHz. No 5-tap filter of any design method reaches 60 dBc over the band.
- **Recommended filter: 9 taps, c = [15, -6, 3, -1] / 16.** It needs 7 signed digits and no FIR
  multipliers. Minimum in-band SFDR is 66.3 dBc for the deterministic ADC.
- **Bit-accurate Monte Carlo: 1000 of 1000 trials pass** (95 % confidence: pass rate at least 99.63 %).
  The worst trial is 63.9 dBc with a 12-bit output and 63.6 dBc with a 10-bit output.
- **The design is limited by timing skew.** Gain and offset spread have no visible effect. At 20 ps
  skew sigma instead of 10 ps, the pass rate falls to about 97 %.
- **Do not calibrate timing at multiples of 50 MHz.** The estimator is singular there.

| Role | Coefficients | Deterministic min SFDR | MC 1st percentile | Complexity (adder bits) |
|---|---|---|---|---|
| Minimum complexity meeting 60 dBc | [15, -6, 2, -1]/16, 9 taps | 64.9 | 64.9 | 1984 |
| **Recommended; best shift-add trade-off** | **[15, -6, 3, -1]/16, 9 taps** | **66.3** | **66.5** | **2060** |
| Highest-performing shift-add | [60, -25, 12, -5, 2]/64, 11 taps | 72.6 | 71.8 | 2420 |
| Highest-performing overall | minimax, 11 taps, 10-bit coefficients | 72.6 | 72.2 | 3264 |

SFDR is in dBc with unquantised output. The minimum-complexity option already has more than the
preferred 3 dB margin. The recommendation spends one extra adder per lane (4 % in the estimate) for
1.4-1.6 dB more, because skew spread is both the dominant risk and the least certain assumption.

## 2. Model and assumptions

Channel i = n mod 4 samples a sine at t = n/Fs + tau_i:

    y[n] = clip(round((1 + g_i) x(n/Fs + tau_i) + o_i + noise))      signed 10 bits

| Quantity | Deterministic case | Monte Carlo (assumed, zero-mean Gaussian) |
|---|---|---|
| Gain error | 1, -2, 0.5, -1 % | sigma 1 % |
| Offset | 3, -2, 5, -4 LSB | sigma 2 LSB |
| Static skew | 10, -5, 15, -20 ps | sigma 10 ps |
| Additive noise | sigma 0.5 LSB | sigma 0.5 LSB |

Test tones: 400 LSB (-2.1 dBFS), 4096 samples, odd FFT bins, so no leakage and no spur collisions.
The FIR wraps around the record, which is exact for coherent tones only. Streaming hardware instead
has a start-up transient of 4 samples at each end.

### Calibration

    G_i = (P_i - N_i) / 800        P_i, N_i: channel means at +400 and -400 LSB
    o_i = (P_i + N_i) / 2
    tau_i = sum(e x') / sum(x'^2)      e = corrected sample - reference, tone at 156.25 MHz

    corrected:  yc = (y - o_i) / G_i
    final:      yc[n] - tau_i Fs sum_k c_k (yc[n+k] - yc[n-k])

Parameters are estimated once per ADC from separate noise records and then held constant.

### Metrics

- One-sided power spectrum: every bin is doubled except DC and Nyquist, so the sum equals the mean square.
- SFDR: carrier power over the largest other bin, excluding DC. A Nyquist spur is compared as power.
  The original `compute_sfdr` compares amplitudes, which reads up to 3 dB better at Nyquist. It is
  kept unchanged for regression.
- SNDR: carrier power over the sum of all other bins, excluding DC.
- ENOB = (SNDR - 1.76)/6.02 at the applied -2.1 dBFS. The CSV column `enob_fs` adds
  20 log10(512/A) to refer it to full scale.
- **Noise ceiling:** with 4096 points, a perfectly matched ADC with the same noise shows a minimum of
  74.7 dBc over the band. Results near this value measure the noise, not the filter.

## 3. FIR design

    H(w) = 2 sum_k c_k sin(k w),  ideal H = w,  w = 2 pi f / Fs,  band edge 0.75 pi

| Method | Formulation |
|---|---|
| Taylor | c_k = (-1)^(k+1) (M!)^2 / (k (M-k)! (M+k)!), M = (taps-1)/2 |
| Least squares | minimise sum (H - w)^2 over the band |
| Constrained LS | the same with 2 sum k c_k = 1, by null-space projection |
| Minimax | minimise E subject to -E <= H - w <= E (linear program, HiGHS) |
| Constrained minimax | the same with 2 sum k c_k = 1 |

Filters are designed on 4096 points and verified on 50 021 separate mid-band points.

**Why minimax fits this problem.** To first order, a slope error E leaves an image of |T_m| Fs E
relative to the carrier, where T_m is the 4-point DFT of the skews divided by 4. The spur follows the
*absolute* slope error, which is exactly what minimax minimises. The unity-slope constraint is not
needed: near DC the absolute error vanishes anyway, and the constraint costs 1-3 dB for 5 to 9 taps.

Maximum |H - w| in band (rad/sample):

| Taps | Taylor | LS | Constrained LS | Minimax | Constrained minimax |
|---|---|---|---|---|---|
| 3 | 1.649 | 1.181 | 1.649 | 0.827 | 1.649 |
| 5 | 1.247 | 0.552 | 0.685 | 0.303 | 0.435 |
| 7 | 0.972 | 0.252 | 0.295 | 0.117 | 0.149 |
| 9 | 0.771 | 0.114 | 0.129 | 0.0468 | 0.0559 |
| 11 | 0.618 | 0.0510 | 0.0564 | 0.0191 | 0.0220 |
| 13 | 0.500 | 0.0228 | 0.0249 | 0.0079 | 0.0089 |
| 15 | 0.407 | 0.0102 | 0.0110 | 0.0033 | 0.0036 |

RMS and relative errors, the frequency of the maximum, L1 norms, worst-case range and all
coefficients are in `fir_metrics.csv`.

![FIR error](../results/characterization/figures/fir_error.png)
![FIR response](../results/characterization/figures/fir_response.png)

## 4. Frequency sweep, deterministic mismatch

1024 tones, 0.195 MHz spacing. All methods process the same samples.
Minimum SFDR over 0-150 MHz (dBc):

| Taps | Taylor | LS | Constrained LS | Minimax | Constrained minimax |
|---|---|---|---|---|---|
| 3 | 41.7 | 44.7 | 41.7 | 47.4 | 41.7 |
| 5 | 44.2 | 51.5 | 49.5 | 55.8 | 52.8 |
| 7 | 46.4 | 58.7 | 57.2 | **62.9** | **61.1** |
| 9 | 48.5 | **66.4** | **65.2** | **69.3** | **68.1** |
| 11 | 50.4 | **73.1** | **73.0** | **72.6** | **72.5** |
| 13 | 52.3 | **73.0** | **73.0** | **72.6** | **72.6** |
| 15 | 54.2 | **72.7** | **72.8** | **72.6** | **72.6** |

| Reference | Min SFDR | Min SNDR | Bandwidth meeting 60 dBc, from the lowest tone |
|---|---|---|---|
| Uncalibrated | 35.7 | 33.2 | none |
| Offset only | 35.7 | 35.0 | none |
| Gain and offset | 38.6 | 37.7 | 12.8 MHz |
| Taylor, 5 taps | 44.2 | 43.0 | 95.8 MHz |
| Minimax, 7 taps | 62.9 | 53.1 | full band (149.9 MHz, last tone) |
| **Recommended, 9 taps** | **66.3** | **53.2** | **full band** |
| Ideal derivative | 74.8 | 53.4 | full band |
| Matched ADC | 74.7 | 53.5 | full band |

- Beyond 11 taps nothing improves: the noise ceiling and the second-order skew term dominate.
- The recommended design has a mean in-band ENOB of 8.63 bits (8.98 referred to full scale), against
  8.65 (9.00) for the matched ADC.
- Above 150 MHz the SFDR falls quickly, because every antisymmetric filter has H = 0 at Nyquist.

![SFDR vs frequency](../results/characterization/figures/sfdr_vs_frequency.png)
![Minimum SFDR vs taps](../results/characterization/figures/min_sfdr_vs_taps.png)

SNDR, ENOB and individual spur plots are in the same folder.

## 5. Hardware-oriented coefficients

Integer minimax is solved exactly as a mixed-integer program: c_k is a sum of signed powers of two, with
the CSD non-adjacency rule and optional limits on digits, L1 norm or DC slope. The noise-free SFDR
below assumes perfect calibration of the deterministic ADC.

| Taps | Digits | Integers | Max error | Noise-free SFDR |
|---|---|---|---|---|
| 5 | 4 | [15, -6]/16 | 0.359 | 54.9 |
| 7 | 3 | [8, -2, 1]/8 (power of two) | 0.312 | 56.2 |
| 7 | 5 | [31, -10, 4]/32 | 0.184 | 60.8 |
| 7 | 7 | [30, -11, 5]/32 | 0.138 | 63.1 |
| 9 | 6 | [15, -6, 2, -1]/16 | 0.104 | 65.9 |
| **9** | **7** | **[15, -6, 3, -1]/16** | **0.077** | **68.1** |
| 9 | 8 | [120, -48, 20, -9]/128 | 0.059 | 70.6 |
| 11 | 10 | [60, -25, 12, -5, 2]/64 | 0.028 | 77.6 |

- For the same 7 digits, 9 taps beat 7 taps by 5 dB. The cost is one pre-subtractor per lane and
  one more delay sample (section 10).
- One power of two per coefficient never reaches 60 dBc (best 58.5 dBc, 11 taps).
- Limiting the L1 norm to 1.25 costs 1-22 dB. Accumulator range is cheap, so this is not worthwhile.

![Coefficient optimisation](../results/characterization/figures/coefficient_optimization.png)

## 6. Fixed-point precision

Bench: the deterministic ADC plus 8 random ADCs, 49 tones each. The float reference has an
**unquantised** output and a minimum of 66.0 dBc. In this table one word is swept at a time, the others
are kept fine, and the output is 22 bits.

| Word | Fraction bits to keep 60 dBc | Bits for <= 0.5 dB SFDR loss on every ADC | Chosen |
|---|---|---|---|
| Gain coefficient C | 9 | 14 | 14 |
| Offset coefficient D | 1 | 4 | 5 |
| Skew coefficient K | 10 | 15 | 16 |
| Corrected sample yc | 0 | 2 | 3 |
| Slope | 0 | 0 | 0 |
| FIR coefficients (rounded minimax) | 3 (7 taps), 4 (9 taps) | - | 4, exact |

Output width for the chosen format, compared with the unquantised float output:

| Output | Min SFDR | Largest SFDR loss on any ADC | SNDR loss |
|---|---|---|---|
| 10 bits | 65.9 | 6.3 dB | 1.00 dB |
| 11 bits | 65.9 | 1.8 dB | 0.28 dB |
| **12 bits** | **66.0** | **0.6 dB** | **0.09 dB** |
| 14 bits | 66.0 | 0.4 dB | 0.03 dB |

- **10-bit output.** Rounding corrected codes back to the 10-bit grid makes an error that is correlated
  with the signal and differs per channel. It creates harmonic images such as 8f + 3Fs/4. Dithering the
  rounder removes most of them, which confirms the cause. The loss shows on ADCs that were near the
  noise ceiling, so the specification is still met. An ideal float path followed by a 10-bit rounder
  loses the same 6.2 dB: it is the output grid, not the datapath.
- **Rounding mode.** Nearest and nearest-even perform the same. Truncation has similar SFDR but adds a
  DC shift of -0.56 LSB at 10 bits.
- **Early rounding.** Rounding the slope to an integer costs nothing, since |K| < 2^-5 bounds the effect
  to 0.016 LSB. Rounding yc to an integer costs up to 13 dB on one ADC (10-bit output).
- **Folding.** Tau Fs is folded into K, so there is no runtime division. Folding further into K c_k
  needs 4 programmable multipliers per lane instead of 1 and gives no better accuracy.
- **Saturation.** At 530 LSB input, 10 % of outputs exceed the range. SFDR is 41 dBc with saturation and
  4 dBc with wrap-around.

![Taps versus precision](../results/characterization/figures/taps_vs_precision_heatmap.png)
![Fixed versus float](../results/characterization/figures/fixed_vs_float.png)

## 7. Monte Carlo

1000 time-domain trials, 16 in-band tones each. A trial passes if its *worst* tone reaches 60 dBc. The
analytic study evaluates the closed-form image level (`model/theory.py`) for 50 000 ADCs at 96
frequencies. It includes calibration error but excludes noise and quantisation.

| Architecture | 1st pct | 5th pct | Median | Pass rate [95 % interval] | Analytic failures in 50 000 |
|---|---|---|---|---|---|
| Uncalibrated | 35.3 | 37.0 | 40.8 | 0 [0, 0.4 %] | - |
| Gain and offset | 37.8 | 39.9 | 45.6 | 0.6 % [0.2, 1.3] | - |
| Taylor, 5 taps | 43.3 | 45.5 | 51.1 | 5.6 % [4.3, 7.2] | 47 654 |
| Minimax, 5 taps | 55.5 | 57.5 | 62.9 | 79.0 % [76.3, 81.5] | 9000 |
| Minimax, 7 taps | 63.4 | 65.1 | 70.2 | 100 % [99.63, 100] | 3 |
| [15, -6, 2, -1]/16 | 64.9 | 66.7 | 71.7 | 100 % [99.63, 100] | 0 |
| **Recommended, float data** | **66.5** | **68.5** | **73.3** | **100 % [99.63, 100]** | **0 (rate < 7.4e-5)** |
| **Recommended, bit-accurate, 12-bit out** | **66.2** | **68.4** | **73.2** | **100 % [99.63, 100]** | - |
| Recommended, bit-accurate, 10-bit out | 65.3 | 66.7 | 70.2 | 100 % [99.63, 100] | - |
| Minimax, 9 taps | 69.4 | 71.0 | 75.3 | 100 % [99.63, 100] | 0 |

| Calibration error, one sigma | Value |
|---|---|
| Gain | 32 ppm |
| Offset | 0.0126 LSB |
| Skew | 65.4 fs (theory 65.0 fs) |
| Relative skew, after removing the common part | 56.9 fs |

    var(tau) = 2 (sigma^2 + 1/12) / (G^2 N (2 pi f A)^2),  N samples per channel

![Monte Carlo SFDR](../results/characterization/figures/mc_sfdr_distribution.png)

## 8. Sensitivity (200 trials per point)

- **Skew spread dominates.** The recommended design passes 100 % at 15 ps sigma, 97 % at 20 ps and 81 % at
  30 ps. Longer filters do not rescue this: 9-tap minimax reaches 88 % at 30 ps, because the
  first-order correction itself runs out.
- **Gain (0-5 %) and offset (0-20 LSB) spread:** no measurable effect in floating point. The C and D
  register ranges in section 10 are narrower than the extremes of these sweeps.
- **Input amplitude.** Below about 100 LSB the 4096-point noise ceiling falls under 60 dBc, even for a
  perfect ADC. At 511 LSB the ADC clips and the pass rate falls to 84 %. The dBc requirement needs a
  stated input level.
- **Noise.** With *zero* noise calibration gets worse (skew error 235 fs, 96 % pass), because the averages
  lose their dither. From 0.1 to 2 LSB everything passes. At 4 LSB 60 % pass.
- **Calibration samples.** 256 per channel costs 0.7 dB at the 5th percentile compared with 1024. More than
  1024 gives nothing.
- **Calibration frequency.** 81-194 MHz is equivalent. Low frequencies are poor. **50, 100 and 150 MHz fail
  completely**: at multiples of Fs/8 some channels always sample where the reference slope is zero.
- **Common delay.** The original estimator treats a delay common to all channels as skew. At 100 ps it
  costs 6.7 dB at the 5th percentile. Subtracting the mean estimate recovers it. The baseline
  behaviour is kept as the default (`remove_common_skew = false`), but removal is recommended.
  With no common delay added, both versions give the same result, so the Monte Carlo figures still apply.
- **Random aperture jitter** (separate experiment): up to 2 ps rms costs less than 1 dB, 5 ps costs 2 dB.
  Jitter cannot be corrected and mainly lowers SNDR.

![Sensitivity](../results/characterization/figures/sensitivity.png)

## 9. Is 10 ps of skew realistic?

**Yes, if all four channels are on one chip.** It is conservative for a careful clock design and close to the
slow-corner result for a clock built from standard cells. **No, if the channels are separate ADC chips.**

### SKY130 simulation

`sky130_skew.py` drives many copies of a clock path from one edge in ngspice. Every transistor draws its
mismatch from the PDK model. The spread of the delays is the channel skew. Load: 100 fF per channel.

| Circuit after the last shared clock point | Fast corner | Typical | Slow corner |
|---|---|---|---|
| One large buffer | 0.6 ps | 1.1 ps | 2.5 ps |
| Three-stage buffer chain | 1.3 ps | 2.5 ps | 6.1 ps |
| Flip-flop and two buffers | 2.0 ps | 4.3 ps | 11.5 ps |
| Small flip-flop and three small buffers | 4.6 ps | 9.0 ps | 20.0 ps |

One sigma. Fast: 1.98 V, -40 C, 48 copies (10 % statistical error). Typical: 1.80 V, 27 C, 96 copies (7 %).
Slow: 1.62 V, 100 C, 144 copies (6 %).

- The sampling switch adds little: its threshold spread is 0.1-0.3 ps with a large final buffer.
- **Wiring is not included.** A large buffer slows by 0.43 ps per fF. Minimum-width met4 has about 0.08 fF/um,
  so 100 um of unequal wire adds about 3 ps.

### Published converters

| Converter | Skew | Source |
|---|---|---|
| 0.13 um, 16 channels, low-skew clock, no timing calibration | 0.6 ps rms, measured | [Louwsma, CICC 2007](https://ris.utwente.nl/ws/files/5419215/Louwsma_CICC2007.pdf) |
| Earlier chip by the same authors, conventional clock circuit (process not stated) | 6 ps rms, measured | same paper |
| 65 nm, 24 channels | 0.69 ps sigma, 2.1 ps maximum, four chips | [UC Berkeley EECS-2012-225](https://www2.eecs.berkeley.edu/Pubs/TechRpts/2012/EECS-2012-225.pdf) |
| 65 nm, 4 channels | about 3, 0 and 1.3 ps relative to channel 1 | [Wei, JSSC 2014](https://www.seas.ucla.edu/brweb/papers/Journals/Hegong_JSSC14.pdf) |
| TI ADS5272, 8 ADCs on one chip | +-20 ps at 3 sigma, so 6.7 ps sigma | [datasheet](https://www.ti.com/lit/ds/symlink/ads5272.pdf) |
| TI ADS5272, between two chips | "several hundred picoseconds" | same datasheet |

This is a small sample, and research chips tend to report good results.

### Consequence for the filter (1000 trials per point, float data)

| Skew sigma | 5 taps, [15, -6]/16 | 7 taps, [30, -11, 5]/32 | Recommended 9 taps |
|---|---|---|---|
| 3 ps | 100 % | 100 % | 100 % |
| 5 ps | 99.4 % | 100 % | 100 % |
| 7 ps | 94.1 % | 100 % | 100 % |
| 10 ps | 72.8 % | 99.9 % | 100 % |
| 12 ps | 56.5 % | 99.4 % | 100 % |
| 15 ps | 39.1 % | 97.0 % | 99.9 % |
| 20 ps | 20.1 % | 84.2 % | 98.6 % |

- **Keep 9 taps.** They still pass at the slow-corner skew of a standard-cell clock.
- 5 taps are enough only if skew is guaranteed below about 3-5 ps. That saves about 17 % of the estimated
  arithmetic, and it needs a custom clock path verified after layout.
- Separate chips exceed the +-78 ps register range and the first-order correction. They would need
  adjustable clock delays to bring the skew down first.

![Skew scenarios](../results/characterization/figures/skew_scenarios.png)

### Drift after calibration

`sky130_skew_drift.py` keeps the same devices, calibrates at 27 C and 1.80 V, and changes one condition. SFDR is
the limit at 150 MHz from the skew change alone, over 12 ADCs, typical corner.

| Clock path | Change | Skew change | Median limit | Worst of 12 |
|---|---|---|---|---|
| One large buffer | 85 C | 0.07 ps | 89 dBc | 82 dBc |
| One large buffer | 1.71 V | 0.18 ps | 82 dBc | 74 dBc |
| Three-stage chain | 85 C | 0.11 ps | 85 dBc | 80 dBc |
| Three-stage chain | 1.71 V | 0.36 ps | 74 dBc | 69 dBc |
| Flip-flop and two buffers | 85 C | 0.44 ps | 72 dBc | 67 dBc |
| Flip-flop and two buffers | 1.71 V | 0.81 ps | 69 dBc | **60 dBc** |

A long clock path can therefore use up the whole margin after a 5 % supply change. A short path avoids this;
otherwise recalibrate when the supply or temperature moves.

## 10. Recommended RTL specification

    yc    = round(C_i y + D_i)                          3 fraction bits
    d_k   = yc[n+k] - yc[n-k],  k = 1..4
    slope = round((15 d1 - 6 d2 + 3 d3 - d4) / 16)      integer
    out   = saturate(round(yc - K_i slope))             12 bits, LSB = 1/4 input LSB

    C_i = 1/G_i     D_i = -o_i/G_i     K_i = (tau_i - mean(tau)) Fs
    15 = 16 - 1     6 = 8 - 2     3 = 4 - 1             7 signed digits, 6 adders

All words are signed two's complement. Bounds hold for any 10-bit input and any register contents.

| Node | Total | Integer | Fraction | Worst-case range |
|---|---|---|---|---|
| y | 10 | 10 | 0 | -512 .. 511 |
| C_i | 16 (store C_i - 1 in 12) | 2 | 14 | 0.875 .. 1.125 |
| D_i | 10 | 5 | 5 | -16 .. 16 LSB |
| K_i | 12 | -4 | 16 | +-1/32 sample = +-78 ps, LSB 38 fs |
| C_i y | 25 | 11 | 14 | +-576 |
| C_i y + D_i | 25 | 11 | 14 | +-592 |
| yc | 14 | 11 | 3 | +-592 |
| d_k | 15 | 12 | 3 | +-1183 |
| Largest c_k d_k | 19 | 12 | 7 | +-1109 |
| FIR accumulator | 19 | 12 | 7 | +-1848 |
| slope | 12 | 12 | 0 | +-1848 |
| K_i slope | 23 | 7 | 16 | +-58 |
| yc - K_i slope | 27 | 11 | 16 | +-650 |
| Output before saturation | 13 | 11 | 2 | +-650 |
| Output | 12 | 10 | 2 | -512 .. 511.75 |

- **Rounding:** nearest, ties upward (add half, then shift), at exactly three places: yc, slope, output.
- **Guard bits:** none beyond the table. The L1 bound shows that the accumulator needs no more bits than
  the largest product, where the generic log2 rule would add 2.
- **Saturation:** at the output, and when writing C, D and K. No internal node can overflow.
- **10-bit option:** drop the two output fraction bits, with the penalty in section 6.

### Steady-state datapath, four lanes (estimates)

| Resource | Total |
|---|---|
| General multipliers | 8: four 10x12 (gain), four 12x12 (skew) |
| Constant multipliers | 0 |
| Adders/subtractors | 52: per lane 4 pre-subtract, 6 FIR, 3 other |
| Shift-add operations included above | 12 |
| Sample history | 12-sample window, 1 clock look-ahead |
| Delay registers | 8 samples x 14 bits = 112 bits |
| Coefficient registers | 136 bits (4 channels x 34) |

Pipeline registers are not included. Natural pipeline boundaries: after C y + D, after the
pre-subtractors, after the FIR adders, after K slope, after the output rounder.

Buffer note: with four lanes and a reach of M samples, the buffer holds 4 ceil(M/4) + M samples. A
9-tap filter (M = 4) is the longest that needs only one clock of look-ahead: 8 samples, against 7 for
7 taps and 13 for 11 taps.

![Pareto](../results/characterization/figures/pareto.png)

### Foreground calibration hardware (not in the totals above)

- Gain and offset: one 20-bit accumulator per channel, for 1024 samples of 10 bits.
- Skew: because the calibration tone is coherent, sum(x x') = 0, and the estimate reduces to one
  correlation, verified in the tests: tau_i = 2 sum(y cos) / (G_i N A 2 pi f). The reference repeats every
  64 samples, 16 per channel, so a small ROM is enough. The offset averages out.
- After acquisition, one divider and one multiplier can be time-multiplexed over the four channels for
  1/G_i, D_i and K_i. Nothing here is time-critical. The accumulators and the correlator must run at the
  full sample rate, or the calibration must subsample.
- Acquisition takes 3 x 1024 clocks, about 31 us at 100 MHz, plus stimulus settling.

## 11. Verification

- 84 pytest tests pass (one needs ngspice and the SKY130 PDK and is skipped without them). The refactored model equals the original source bit for bit at 31.25 MHz:
  38.77, 52.19 and 78.39 dBc.
- The integer datapath is checked against an independent exact-rational implementation for all rounding
  modes. The width table is checked with adversarial inputs.
- The closed-form spur level matches simulation within 0.001 dB.
- All experiments completed. Repeated full runs give identical CSV files.

## 12. Limitations

- Mismatch distributions are assumed. Skew is supported by section 9; gain and offset are not checked.
- Single-tone tests only. No modulated or multi-tone inputs.
- Not modelled: channel bandwidth mismatch, INL/DNL, analog harmonic distortion, drift after
  calibration, and errors in the calibration stimulus (DC level, amplitude, phase, purity).
  Bandwidth mismatch in particular looks like frequency-dependent skew and gain.
- The estimator assumes a known stimulus phase, up to the common delay discussed in section 8.
- The noise ceiling hides spur differences above about 75 dBc.
- Only odd FFT bins are tested. Tones that alias onto their own images are excluded by design.
- The adder-bit measure ignores wiring, pipeline registers, control and timing pressure.

## 13. Open decisions before RTL

1. **Output width: 12 or 10 bits.** 12 is recommended. 10 meets the specification with about 1 dB less SNDR.
2. **One chip or several?** Section 9 supports one chip. Separate ADC chips need a clock trim first.
   On one chip, the sampling-clock circuit decides the skew, so agree its budget with the analog design.
3. **Input level for the SFDR requirement**, and the FFT length used to verify it.
4. **Calibration stimulus accuracy,** and whether the stimulus is phase-locked to the sample clock.
5. **Where 1/G and the K scaling are computed:** on chip or by a host writing registers.
6. **Register ranges:** +-12.5 % gain, +-16 LSB offset and +-78 ps skew are about 8 to 12 sigma under the
   assumed statistics.
7. **Fixed or programmable FIR coefficients.** The savings assume fixed coefficients and the 150 MHz band.
