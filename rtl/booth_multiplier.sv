module booth_multiplier (
	input logic clk,
	input logic signed [11:0] a,
	input logic signed [11:0] b,
	output logic signed [23:0] product
);

	logic [6:0] col[24];
	logic [23:0] row0, row1;
	logic [23:0] sum;

	booth_matrix MATRIX (
		.a(a),
		.b(b),
		.col(col)
	);

	dadda_tree TREE (
		.clk(clk),
		.col(col),
		.row0(row0),
		.row1(row1)
	);
	
	kogge_stone_adder #(
		.WIDTH(24)
	) CPA (
		.a(row0),
		.b(row1),
		.sum(sum)
	);

	assign product = $signed(sum);

endmodule
