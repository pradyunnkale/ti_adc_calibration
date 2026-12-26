module booth_encoder (
	input logic signed [11:0] multiplicand,
	input logic [2:0] booth_bits,
	output logic [12:0] partial_product,
	output logic correction_bit
);

	logic single, double, negate;
	logic signed [12:0] a_extended;
	logic [12:0] magnitude;

	always_comb begin
		single = booth_bits[1] ^ booth_bits[0];
		double = ~single & (booth_bits[2] ^ booth_bits[1]);
		negate = booth_bits[2];
		
		a_extended = {multiplicand[11], multiplicand};
		magnitude = ({13{single}} & a_extended) | ({13{double}} & (a_extended << 1));
		
		partial_product[11:0] = magnitude[11:0] ^ {12{negate}};
		partial_product[12] = ~(magnitude[12] ^ negate);

		correction_bit = negate;
	end

endmodule
