`timescale 1ns / 1ps

module ram_sync_dp #(
    parameter WIDTH = 32,
    parameter DEPTH = 64,
    parameter ADDRW = 6
)(
    input  wire clk,
    input  wire we,
    input  wire [ADDRW-1:0] waddr,
    input  wire [WIDTH-1:0] wdata,
    input  wire [ADDRW-1:0] raddr_a,
    output reg  [WIDTH-1:0] rdata_a,
    input  wire [ADDRW-1:0] raddr_b,
    output reg  [WIDTH-1:0] rdata_b
);

    reg [WIDTH-1:0] mem [0:DEPTH-1];
    integer init_i;

    initial begin
        for (init_i = 0; init_i < DEPTH; init_i = init_i + 1)
            mem[init_i] = {WIDTH{1'b0}};
    end

    always @(posedge clk) begin
        if (we)
            mem[waddr] <= wdata;
        rdata_a <= mem[raddr_a];
        rdata_b <= mem[raddr_b];
    end

endmodule
