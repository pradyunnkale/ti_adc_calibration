module sample_buffer (
	input logic clk,
	input logic n_rst,
	input logic valid_in,
	input logic signed [13:0] corrected_in[4],
	output logic signed [13:0] window[12],
	output logic window_valid
);

	logic [2:0] filled;

	always_ff @(posedge clk) begin
			window[0:3] <= window[4:7];
			window[4:7] <= window[8:11];
			window[8:11] <= corrected_in;
	end

	always_ff @(posedge clk or negedge n_rst) begin
		if (!n_rst) begin
			filled <= 3'b000;
		end else if (!valid_in) begin
			filled <= 3'b000;
		end else begin
			filled <= {filled[1:0], 1'b1};
		end
	end

	assign window_valid = filled[2];

endmodule
