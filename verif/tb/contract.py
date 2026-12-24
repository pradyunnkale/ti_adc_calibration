"""What the RTL promises. Literal numbers on purpose: nothing here is read from
the Python model, so test_top checks that model, configuration and RTL agree.
"""
import os

LANES = 4
REACH = 4                      # FIR reaches 4 samples each way
TAPS = (15, -6, 3, -1)         # c_1..c_4, scaled by 16

ADC = (-512, 511)              # signed 10 bit, 0 fraction bits
GAIN_DELTA = (-2048, 2047)     # signed 12 bit, 14 fraction bits, holds C - 1
OFFSET = (-512, 511)           # signed 10 bit, 5 fraction bits
SKEW = (-2048, 2047)           # signed 12 bit, 16 fraction bits
OUTPUT = (-2048, 2047)         # signed 12 bit, 2 fraction bits
GAIN_ONE = 1 << 14             # C = GAIN_ONE + gain_delta

# Reachable internal ranges for ANY input and ANY register contents. The module
# tests stay inside them: the RTL words are sized for these, not for full scale.
YC = (-4736, 4727)             # 3 fraction bits, 14-bit port
SLOPE = (-1848, 1848)          # integer, 12-bit port

# Each rounding adds half and shifts, so ties go toward +infinity.
YC_DEN, SLOPE_DEN, OUT_DEN = 1 << 11, 1 << 7, 1 << 14

# Streaming behaviour, in clocks. A cycle is "drive, rising edge, observe".
WINDOW_WORDS = 3               # previous, current and next word
LOOKAHEAD = 1                  # word w is observed in the cycle that captures w + 1
# Raise the default when registers are added after the window.
EXTRA_PIPELINE = int(os.environ.get("TB_EXTRA_PIPELINE", "0"))

# skew_coeff reaches corrected_out through logic only. The monitor looks half a
# clock after the capturing edge and sees the skew of that cycle. A register on
# corrected_out sees the skew of the NEXT cycle. Stimulus therefore holds skew
# for one cycle after a burst; skew_change_reaches_a_valid_output shows why.
SKEW_CYCLE_OFFSET = 1 if EXTRA_PIPELINE else 0
