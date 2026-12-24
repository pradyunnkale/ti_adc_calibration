module gain_offset (
	input logic clk,
	input logic signed [9:0] adc_in,
	input logic signed [11:0] gain_delta,
	input logic signed [9:0] offset_coeff,

	output logic signed [13:0] corrected_out
);

	logic signed [21:0] next_product, product;
	logic signed [24:0] adc_aligned;
	logic signed [24:0] offset_aligned;
	logic signed [24:0] sum;
	logic signed [24:0] rounded;

	logic signed [9:0] adc_delayed;
	logic signed [9:0] offset_delayed;

	always_comb begin : before_delay
		next_product = 22'(gain_delta) * 22'(adc_in);
	end

	always_ff @(posedge clk) begin
		product <= next_product;
		adc_delayed <= adc_in;
		offset_delayed <= offset_coeff;
	end

	always_comb begin : after_delay
		adc_aligned = 25'(adc_delayed) <<< 14;
		offset_aligned = 25'(offset_delayed) <<< 9;

		sum = 25'(product) + adc_aligned + offset_aligned;

		rounded = sum + 25'sd1024;

		corrected_out = $signed(rounded[24:11]);
	end

endmodule
