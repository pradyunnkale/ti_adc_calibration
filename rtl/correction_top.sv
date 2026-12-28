module correction_top (
    input logic clk,
    input logic n_rst,
    input logic valid_in,
    input logic signed [9:0] adc_in[4],
    input logic signed [11:0] gain_delta[4],
    input logic signed [9:0] offset_coeff[4],
    input logic signed [11:0] skew_coeff[4],

    output logic signed [11:0] corrected_out[4],
    output logic valid_out
);

    logic signed [13:0] yc[4];
    logic signed [13:0] window[12];

    logic go_valid_d1, go_valid;
    logic window_valid, fir_valid_d1, fir_valid;
    logic tc_valid_d1, product_valid;

    always_ff @(posedge clk or negedge n_rst) begin
        if (!n_rst) begin
            go_valid_d1 <= 1'b0;
            go_valid <= 1'b0;
            fir_valid_d1 <= 1'b0;
            fir_valid <= 1'b0;
            tc_valid_d1 <= 1'b0;
            product_valid <= 1'b0;
            valid_out <= 1'b0;
        end else begin
            go_valid_d1 <= valid_in;
            go_valid <= go_valid_d1;
            fir_valid_d1 <= window_valid;
            fir_valid <= fir_valid_d1;
            tc_valid_d1 <= fir_valid;
            product_valid <= tc_valid_d1;
            valid_out <= product_valid;
        end
    end

    sample_buffer BUFFER (
        .clk(clk),
        .n_rst(n_rst),
        .valid_in(go_valid),
        .corrected_in(yc),
        .window(window),
        .window_valid(window_valid)
    );

    generate
        for (genvar i = 0; i < 4; i++) begin : gen_lane

            logic signed [13:0] center;
            logic signed [11:0] derivative;

            gain_offset GO (
                .clk(clk),
                .adc_in(adc_in[i]),
                .gain_delta(gain_delta[i]),
                .offset_coeff(offset_coeff[i]),
                .corrected_out(yc[i])
            );

            fir_differentiator FIR (
                .clk(clk),
                .samples(window[i:i+8]),
                .derivative(derivative),
                .center(center)
            );

            timing_correction TC (
                .clk(clk),
                .center(center),
                .derivative(derivative),
                .skew_coeff(skew_coeff[i]),
                .corrected_out(corrected_out[i])
            );

        end
    endgenerate

endmodule
