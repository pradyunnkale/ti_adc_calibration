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

# Streaming behaviour, in clocks. Every input, registers included, changes just
# after a rising edge, as if driven by flip-flops. Row r of a trace is on the pins
# from edge r until edge r + 1, which captures it.
WINDOW_WORDS = 3               # previous, current and next word
LOOKAHEAD = 1                  # word w needs word w + 1 to be captured
# Registers from input to output of each module. Update these when a stage is added or removed.
GAIN_OFFSET_DELAY = 2          # Dadda tree, product
FIR_DELAY = 2                  # terms, slope and centre
TIMING_DELAY = 3               # Dadda tree, product, result
EXTRA_PIPELINE = int(os.environ.get("TB_EXTRA_PIPELINE", "0"))     # fault-injection control only
PIPELINE = GAIN_OFFSET_DELAY + FIR_DELAY + TIMING_DELAY + EXTRA_PIPELINE
OUTPUT_DELAY = 1 + LOOKAHEAD + PIPELINE            # word in row r is output in row r + this

# Foreground calibration: gain, offset and skew are static while data is being
# processed. They change only after the last output of a burst has been taken.
