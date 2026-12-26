// Exhaustive check of a signed multiplier against the * operator.
//
// Every (a, b) pair is applied exactly once, one new pair per clock, in a scrambled
// order so that both operands change between neighbouring cycles. That way a pipeline
// stage that mixes data from two different cycles is caught too.
//
// Run with `make multiplier`; see the Makefile for LATENCY, A_W, B_W and MULT.
`ifndef MULT
`define MULT multiplier
`endif

module multiplier_tb #(
	parameter int A_W = 12,
	parameter int B_W = 12,
	parameter int LATENCY = 1          // registers from input to output, 0 = combinational
);
	localparam int W = A_W + B_W;
	localparam longint PAIRS = 64'd1 << W;
	localparam int MAX_LATENCY = 8;    // also tried, to suggest the right LATENCY after a failure

	logic clk = 0;
	logic signed [A_W-1:0] a = '0;
	logic signed [B_W-1:0] b = '0;
	logic signed [W-1:0] product;

	// The multiplier under test. Change the port names here if yours differ.
	`MULT dut (.clk(clk), .a(a), .b(b), .product(product));

	logic seen[PAIRS];
	logic signed [A_W-1:0] a_hist[MAX_LATENCY+1];
	logic signed [B_W-1:0] b_hist[MAX_LATENCY+1];
	longint checked = 0, errors = 0, distinct = 0;
	longint misses[MAX_LATENCY+1];

	// One-to-one on W bits: odd multiply, xor-shift, odd multiply.
	function automatic logic [W-1:0] scramble(input logic [W-1:0] n);
		logic [W-1:0] x;
		x = n * W'(32'h9E3779B1);
		x ^= x >> (W / 2);
		return x * W'(32'h85EBCA6B);
	endfunction

	initial begin
		logic signed [W-1:0] want;
		logic [W-1:0] pair;
		if (LATENCY < 0 || LATENCY > MAX_LATENCY) $fatal(1, "LATENCY must be 0 to %0d", MAX_LATENCY);
		for (longint i = 0; i < PAIRS; i++) seen[W'(i)] = 0;
		foreach (misses[k]) misses[k] = 0;

		for (longint n = 0; n < PAIRS + MAX_LATENCY; n++) begin
			// inputs change just after the rising edge, as if driven by registers
			#1 clk = 1;
			#1 pair = scramble(W'(n));
			{a, b} = pair;
			if (n < PAIRS && !seen[pair]) begin
				seen[pair] = 1;
				distinct++;
			end
			for (int k = MAX_LATENCY; k > 0; k--) begin
				a_hist[k] = a_hist[k-1];
				b_hist[k] = b_hist[k-1];
			end
			a_hist[0] = a;
			b_hist[0] = b;

			// output is read at the falling edge
			#1 clk = 0;
			for (int k = 0; k <= MAX_LATENCY; k++)
				if (n >= longint'(k) && n < PAIRS + longint'(k)) begin
					want = W'(a_hist[k]) * W'(b_hist[k]);
					if (product !== want) begin
						misses[k]++;
						if (k == LATENCY && misses[k] <= 10)
							$display("MISMATCH %0d * %0d: got %0d, expected %0d", a_hist[k], b_hist[k], product, want);
					end
					if (k == LATENCY) checked++;
				end
			#1;
		end

		errors = misses[LATENCY];
		$display("%0dx%0d, LATENCY=%0d: %0d products checked, %0d distinct pairs, %0d wrong",
			A_W, B_W, LATENCY, checked, distinct, errors);
		if (checked != PAIRS || distinct != PAIRS) $fatal(1, "not exhaustive: testbench problem");
		if (errors != 0) begin
			foreach (misses[k])
				if (misses[k] == 0) $display("HINT: every product is correct at LATENCY=%0d", k);
			$fatal(1, "FAIL");
		end
		$display("PASS");
		$finish;
	end
endmodule
