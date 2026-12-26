module kogge_stone_adder #(
    parameter int WIDTH = 24
)(
    input logic [WIDTH-1:0] a,
    input logic [WIDTH-1:0] b,
    output logic [WIDTH-1:0] sum
);

    localparam int STAGES = $clog2(WIDTH);

    logic [WIDTH-1:0] g [0:STAGES];
    logic [WIDTH-1:0] p [0:STAGES];

    assign g[0] = a & b;
    assign p[0] = a ^ b;

    generate
        for (genvar s = 0; s < STAGES; s++) begin : gen_stage

            localparam int DIST = 1 << s;

            for (genvar i = 0; i < WIDTH; i++) begin : gen_bit

                if (i >= DIST) begin : gen_combine

                    assign g[s+1][i] = g[s][i] |
                        (p[s][i] & g[s][i-DIST]);

                    assign p[s+1][i] = p[s][i] & p[s][i-DIST];

                end else begin : gen_bypass

                    assign g[s+1][i] = g[s][i];
                    assign p[s+1][i] = p[s][i];

                end
            end
        end
    endgenerate

    assign sum = p[0] ^ {g[STAGES][WIDTH-2:0], 1'b0};

endmodule
