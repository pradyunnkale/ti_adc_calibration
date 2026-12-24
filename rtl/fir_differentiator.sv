module fir_differentiator (
	input logic signed [13:0] samples[9],
	output logic signed [11:0] derivative,
	output logic signed [13:0] center
);

	logic signed [14:0] d1, d2, d3, d4;

	logic signed [18:0] term1;
	logic signed [17:0] term2;
	logic signed [16:0] term3;
	logic signed [14:0] term4;

	logic signed [18:0] accumulator;
	logic signed [18:0] rounded;

	always_comb begin
		d1 = samples[5] - samples[3];
		d2 = samples[6] - samples[2];
		d3 = samples[7] - samples[1];
		d4 = samples[8] - samples[0];

		term1 = (d1 << 4) - d1;
		term2 = (d2 << 3) - (d2 << 1);
		term3 = (d3 << 2) - d3;
		term4 = d4;

		accumulator = (term1 - 19'(term2)) + (19'(term3) - 19'(term4));

		rounded = (accumulator + 19'sd64);

		derivative = $signed(rounded[18:7]);
		center = samples[4];
	end

endmodule
