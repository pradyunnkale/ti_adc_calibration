module gain_offset (
    input logic clk,
    input logic signed [9:0] adc_in,
    input logic signed [11:0] gain_delta,
    input logic signed [9:0] offset_coeff,

    output logic signed [13:0] corrected_out
);

    logic signed [23:0] next_product;
    logic signed [21:0] product;

    logic signed [9:0] adc_d1, adc_d2;
    logic signed [9:0] offset_d1, offset_d2;

    logic signed [24:0] adc_aligned;
    logic signed [24:0] offset_aligned;
    logic signed [24:0] sum;
    logic signed [24:0] rounded;

    booth_multiplier MULT (
        .clk(clk),
        .a(gain_delta),
        .b(12'(adc_in)),
        .product(next_product)
    );

    always_ff @(posedge clk) begin
        adc_d1 <= adc_in;
        offset_d1 <= offset_coeff;

        product <= 22'(next_product);
        adc_d2 <= adc_d1;
        offset_d2 <= offset_d1;
    end

    always_comb begin
        adc_aligned = 25'(adc_d2) <<< 14;
        offset_aligned = 25'(offset_d2) <<< 9;

        sum = 25'(product) + adc_aligned + offset_aligned;

        rounded = sum + 25'sd1024;

        corrected_out = $signed(rounded[24:11]);
    end

endmodule
