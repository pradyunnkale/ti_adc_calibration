module timing_correction (
    input logic clk,
    input logic signed [13:0] center,
    input logic signed [11:0] derivative,
    input logic signed [11:0] skew_coeff,
    output logic signed [11:0] corrected_out
);

    logic signed [23:0] next_product, product;
    logic signed [13:0] center_delayed;
    logic signed [26:0] next_result;
    logic signed [13:0] result;
    logic signed [13:0] biased;
    logic signed [12:0] rounded;

    always_comb begin : before_delay_1
        next_product = skew_coeff * derivative;
    end

    always_ff @(posedge clk) begin
        product <= next_product;
        center_delayed <= center;
    end

    always_comb begin : after_delay_1
        next_result = (27'(center_delayed) <<< 13) - 27'(product);
    end

    always_ff @(posedge clk) begin
        result <= $signed(next_result[26:13]);
    end

    always_comb begin : after_delay_2
        biased = result + 14'sd1;
        rounded = $signed(biased[13:1]);

        case (rounded[12:11])
            2'b01: corrected_out = 12'sh7FF;
            2'b10: corrected_out = 12'sh800;
            default: corrected_out = $signed(rounded[11:0]);
        endcase
    end

endmodule
