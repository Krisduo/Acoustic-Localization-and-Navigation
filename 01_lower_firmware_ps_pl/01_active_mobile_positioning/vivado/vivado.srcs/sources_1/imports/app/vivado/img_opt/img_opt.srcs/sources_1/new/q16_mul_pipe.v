`timescale 1ns / 1ps

module q16_mul_pipe (
    input  wire clk,
    input  wire rst_n,
    input  wire valid_in,
    input  wire signed [23:0] a,
    input  wire signed [23:0] b,
    output reg  valid_out,
    output reg  signed [23:0] y,
    output wire signed [47:0] full_prod
);

    reg signed [47:0] prod;
    reg valid_in_r;

    assign full_prod = prod;

    always @(posedge clk or negedge rst_n) begin
    if (!rst_n) begin
        prod       <= 0;
        valid_in_r <= 0;
        valid_out  <= 0;
        y          <= 0;
    end else begin
        prod       <= $signed(a) * $signed(b);
        y <= (prod + 24'h800) >>> 12;
        valid_in_r <= valid_in;
        valid_out  <= valid_in_r;
    end
end

endmodule

