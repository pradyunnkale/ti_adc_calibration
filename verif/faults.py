"""Fault list. Each fault edits a COPY of rtl/ under build/; rtl/ is never touched.

(category, name, module suite expected to catch it or None, [(file, old, new), ...])
`old` must occur exactly once. correction_top must catch every fault except those marked MASKED.
"""
GO, BUF, FIR, TC, TOP = ("gain_offset.sv", "sample_buffer.sv", "fir_differentiator.sv",
                         "timing_correction.sv", "correction_top.sv")
ENC, KSA = "booth_encoder.sv", "kogge_stone_adder.sv"
MASKED = True      # harmless at top level, because valid_out has its own reset: only the module suite must catch it

LATE_DATA = "logic signed [11:0] out_pre[4];\nalways_ff @(posedge clk) corrected_out <= out_pre;\n"

FAULTS = [
    ("coefficient", "c1_16_instead_of_15", "fir_differentiator", [(FIR, "(19'(d1) << 4) - 19'(d1)", "(19'(d1) << 4)")]),
    ("coefficient", "c2_4_instead_of_6", "fir_differentiator", [(FIR, "(18'(d2) << 1)", "(18'(d2) << 2)")]),
    ("coefficient", "c3_5_instead_of_3", "fir_differentiator", [(FIR, "(17'(d3) << 2) - 17'(d3)", "(17'(d3) << 2) + 17'(d3)")]),
    ("coefficient", "c4_wrong_sign", "fir_differentiator", [(FIR, "term4 = d4", "term4 = -d4")]),
    ("coefficient", "gain_delta_used_as_full_gain", "gain_offset",
     [(GO, "25'(product) + adc_aligned + offset_aligned", "25'(product) + offset_aligned")]),
    ("coefficient", "offset_shift_overflows_16_bits", "gain_offset",
     [(GO, "25'(offset_d2) <<< 9", "25'($signed(16'(16'(offset_d2) <<< 9)))")]),
    ("coefficient", "skew_sign_inverted", "timing_correction", [(TC, "- 27'(product)", "+ 27'(product)")]),
    ("channel", "adc_lanes_0_1_and_2_3_swapped", None, [(TOP, ".adc_in(adc_in[i])", ".adc_in(adc_in[i ^ 1])")]),
    ("channel", "gain_from_wrong_channel", None, [(TOP, "gain_delta[i]", "gain_delta[i ^ 2]")]),
    ("channel", "offset_from_wrong_channel", None, [(TOP, "offset_coeff[i]", "offset_coeff[3 - i]")]),
    ("channel", "skew_from_wrong_channel", None, [(TOP, "skew_coeff[i]", "skew_coeff[i ^ 1]")]),
    ("channel", "output_lanes_reversed", None, [(TOP, "corrected_out(corrected_out[i])", "corrected_out(corrected_out[3 - i])")]),
    ("channel", "window_one_sample_early", None,
     [(TOP, ".samples(window[i:i+8])", ".samples(window[(i == 0 ? 0 : i - 1):(i == 0 ? 0 : i - 1)+8])")]),
    ("rounding", "yc_truncated", "gain_offset", [(GO, "sum + 25'sd1024", "sum")]),
    ("rounding", "yc_ties_down", "gain_offset", [(GO, "25'sd1024", "25'sd1023")]),
    ("rounding", "slope_truncated", "fir_differentiator", [(FIR, "accumulator + 19'sd64", "accumulator")]),
    ("rounding", "slope_ties_down", "fir_differentiator", [(FIR, "19'sd64", "19'sd63")]),
    ("rounding", "output_truncated", "timing_correction", [(TC, "result + 14'sd1", "result")]),
    ("rounding", "output_ties_down", "timing_correction", [(TC, "- 27'(product)", "- 27'(product) - 27'sd1")]),
    ("saturation", "output_wraps", "timing_correction",
     [(TC, "2'b01: corrected_out = 12'sh7FF", "2'b01: corrected_out = $signed(rounded[11:0])")]),
    ("saturation", "negative_limit_off_by_one", "timing_correction", [(TC, "12'sh800", "12'sh801")]),
    ("latency", "valid_one_cycle_early", "sample_buffer", [(BUF, "filled[2]", "filled[1]")]),
    ("latency", "data_and_valid_one_cycle_late", None,
     [(TOP, "valid_out     <= 1'b0", "valid_pre <= 1'b0"), (TOP, "valid_out     <= product_valid", "valid_pre <= product_valid"),
      (TOP, "logic signed [13:0] yc[4];", "logic signed [13:0] yc[4];\n" + LATE_DATA +
       "logic valid_pre;\nalways_ff @(posedge clk or negedge n_rst)\n"
       "  if (!n_rst) valid_out <= 1'b0; else valid_out <= valid_pre;\n"),
      (TOP, "corrected_out(corrected_out[i])", "corrected_out(out_pre[i])")]),
    ("latency", "data_one_cycle_late_valid_on_time", None,
     [(TOP, "logic signed [13:0] yc[4];", "logic signed [13:0] yc[4];\n" + LATE_DATA),
      (TOP, "corrected_out(corrected_out[i])", "corrected_out(out_pre[i])")]),
    ("control", "gap_does_not_flush", "sample_buffer",
     [(BUF, "else if (!valid_in) begin", "else if (!valid_in) begin end else if (1'b0) begin")]),
    ("control", "reset_is_synchronous", "sample_buffer", [(BUF, "posedge clk or negedge n_rst", "posedge clk")], MASKED),
    ("control", "output_valid_reset_is_synchronous", None, [(TOP, "posedge clk or negedge n_rst", "posedge clk")]),
    ("pipeline", "gain_uses_next_adc_word", "gain_offset", [(GO, "25'(adc_d2)", "25'(adc_d1)")]),
    ("pipeline", "centre_one_stage_short_in_timing", "timing_correction", [(TC, "27'(center_d2)", "27'(center_d1)")]),
    ("pipeline", "centre_not_registered_in_fir", "fir_differentiator",
     [(FIR, "center <= next_center;", ""), (FIR, "next_center = samples[4];", "next_center = samples[4]; center = next_center;")]),
    ("pipeline", "go_valid_one_stage_short", None, [(TOP, "go_valid      <= go_valid_d1", "go_valid      <= valid_in")]),
    ("pipeline", "tc_valid_one_stage_short", None, [(TOP, "product_valid <= tc_valid_d1", "product_valid <= fir_valid")]),
    ("multiplier", "booth_negate_without_plus_one", "timing_correction", [(ENC, "correction_bit = negate", "correction_bit = 1'b0")]),
    ("multiplier", "booth_double_ignored", "gain_offset", [(ENC, "(a_extended << 1)", "a_extended")]),
    ("multiplier", "adder_drops_group_propagate", "timing_correction", [(KSA, "(p[s][i] & g[s][i-DIST])", "g[s][i-DIST]")]),
]


# Must PASS: the unmodified copy, and a consistent extra output register once the
# bench is told about it. The second shows that latency is one setting.
CONTROLS = [
    ("control", "none (unmodified copy)", None, []),
    ("control", "extra register, TB_EXTRA_PIPELINE=1", None,
     next(f[3] for f in FAULTS if f[1] == "data_and_valid_one_cycle_late")),
]


def mutate(fault, source):
    """{file name: faulty text}; raises if a pattern no longer fits the RTL."""
    text = {p.name: p.read_text() for p in source.glob("*.sv")}
    for name, old, new in fault[3]:
        if text[name].count(old) != 1:
            raise ValueError(f"fault {fault[1]}: {old!r} occurs {text[name].count(old)} times in {name}")
        text[name] = text[name].replace(old, new)
    return text


def apply(fault, source, target):
    target.mkdir(parents=True, exist_ok=True)
    for name, body in mutate(fault, source).items():
        (target / name).write_text(body)
