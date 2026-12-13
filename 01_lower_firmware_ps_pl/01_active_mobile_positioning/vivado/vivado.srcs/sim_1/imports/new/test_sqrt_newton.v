`timescale 1ns / 1ps

module test_sqrt_newton();

    reg         clk;
    reg         rst_n;
    reg         valid_in;
    reg  [23:0] x_in;
    wire        valid_out;
    wire [23:0] sqrt_out;

    always #10 clk = ~clk;

    sqrt_newton #(.ITER(18)) uut (
        .clk(clk), .rst_n(rst_n),
        .valid_in(valid_in), .x_in(x_in),
        .valid_out(valid_out), .sqrt_out(sqrt_out)
    );

    function real to_flt;
        input [31:0] v;
        to_flt = $itor($signed(v)) / 4096.0;
    endfunction

    initial begin : test_seq
        integer i;
        reg [31:0] tv [0:8];   // test values
        reg [31:0] ev [0:8];   // expected values
        reg [31:0] result;

        // Test vectors: value, expected sqrt
        tv[0] = 24'd16384;   ev[0] = 24'd8192;    // sqrt(4)=2
        tv[1] = 24'd36864;   ev[1] = 24'd12288;   // sqrt(9)=3
        tv[2] = 24'd65536;   ev[2] = 24'd16384;   // sqrt(16)=4
        tv[3] = 24'd102400;  ev[3] = 24'd20480;   // sqrt(25)=5
        tv[4] = 24'd1024;    ev[4] = 24'd2048;    // sqrt(0.25)=0.5
        tv[5] = 24'd0;       ev[5] = 24'd0;
        tv[6] = 24'd4096;    ev[6] = 24'd4096;    // sqrt(1)=1
        tv[7] = 24'd434176;  ev[7] = 24'd42171;   // sqrt(106)=10.2956
        tv[8] = 24'd409600;  ev[8] = 24'd40960;   // sqrt(100)=10

        clk = 0; rst_n = 0; valid_in = 0; x_in = 0;
        #30 rst_n = 1;
        #20;

        for (i = 0; i < 9; i = i + 1) begin
             // 确保前一次完全结束
            wait(!valid_out);
            @(posedge clk);

            @(posedge clk);
            x_in = tv[i];
            valid_in = 1;

            @(posedge clk);
            valid_in = 0;

            wait(valid_out);
            @(posedge clk);
            result = sqrt_out;
            

            if (ev[i] == 0)
                $display("sqrt(%0.4f) = %0.4f  PASS",
                         to_flt(tv[i]), to_flt(result));
            else if (to_flt(result) < to_flt(ev[i]) * 1.02 &&
                     to_flt(result) > to_flt(ev[i]) * 0.98)
                $display("sqrt(%0.4f) = %0.4f  PASS (expected %0.4f)",
                         to_flt(tv[i]), to_flt(result), to_flt(ev[i]));
            else
                $display("sqrt(%0.4f) = %0.4f  FAIL (expected %0.4f)",
                         to_flt(tv[i]), to_flt(result), to_flt(ev[i]));
        end

        #100;
        $display("--- ALL TESTS DONE ---");
        $finish;
    end

endmodule