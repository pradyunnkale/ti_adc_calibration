module timing_correction (
	input logic signed [13:0] center,
	input logic signed [11:0] derivative,
	input logic signed [11:0] skew_coeff,
	output logic signed [11:0] corrected_out
);

	logic signed [23:0] product;
	logic signed [26:0] result;
	logic signed [26:0] biased;
	logic signed [12:0] rounded;

	always_comb begin
		product = skew_coeff * derivative;
		result = (27'(center) <<< 13) - 27'(product);
		biased = result + 27'sd8192;
		rounded = $signed(biased[26:14]);

		case (rounded[12:11]) 
			2'b01: corrected_out = 12'sh7FF;	
			2'b10: corrected_out = 12'sh800;	
			default: corrected_out = $signed(rounded[11:0]);
		endcase
	end

endmodule
