module timing_correction (
    input logic clk,
    input logic signed [13:0] center,
    input logic signed [11:0] derivative,
    input logic signed [11:0] skew_coeff,

    output logic signed [11:0] corrected_out
);

    logic signed [23:0] next_product, product;

    logic signed [13:0] center_d1, center_d2;

    logic signed [26:0] next_result;
    logic signed [13:0] result;
    logic signed [13:0] biased;
    logic signed [12:0] rounded;

    booth_multiplier MULT (
        .clk(clk),
        .a(skew_coeff),
        .b(derivative),
        .product(next_product)
    );

    always_ff @(posedge clk) begin
        center_d1 <= center;

        product <= next_product;
        center_d2 <= center_d1;
    end

    always_comb begin
        next_result = (27'(center_d2) <<< 13) - 27'(product);
    end

    always_ff @(posedge clk) begin
        result <= $signed(next_result[26:13]);
    end

    always_comb begin
        biased = result + 14'sd1;

        rounded = $signed(biased[13:1]);

        case (rounded[12:11])
            2'b01: corrected_out = 12'sh7FF;
            2'b10: corrected_out = 12'sh800;
            default: corrected_out = $signed(rounded[11:0]);
        endcase
    end

endmodule
