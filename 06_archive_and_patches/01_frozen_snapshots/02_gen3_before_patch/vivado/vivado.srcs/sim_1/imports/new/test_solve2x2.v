`timescale 1ns / 1ps

module test_solve2x2();

    reg         clk, rst_n, valid_in;
    reg  signed [23:0] a11, a12, a21, a22, b1, b2;
    reg  signed [23:0] pivot_eps;
    wire        valid_out, ok;
    wire signed [23:0] x1, x2;

    always #10 clk = ~clk;

    solve2x2_vec #(.NR_ITER(16)) uut (
        .clk(clk), .rst_n(rst_n),
        .valid_in(valid_in),
        .a11(a11), .a12(a12), .a21(a21), .a22(a22),
        .b1(b1), .b2(b2),
        .pivot_eps(pivot_eps),
        .valid_out(valid_out), .ok(ok),
        .x1(x1), .x2(x2)
    );

    function real to_flt;
        input [23:0] v;
        to_flt = $itor($signed(v)) / 4096.0;
    endfunction

    real expected_x1, expected_x2;

    initial begin : test_seq
        integer i;
        reg signed [23:0] tv_a11 [0:6], tv_a12 [0:6], tv_a21 [0:6], tv_a22 [0:6];
        reg signed [23:0] tv_b1 [0:6], tv_b2 [0:6];
        real tv_ex1 [0:6], tv_ex2 [0:6];
        reg signed [23:0] tv_pivot [0:6];
        integer errors;

        // A=[1,0;0,1], b=[5,7] -> x=[5,7]
        tv_a11[0] = 24'd4096;     tv_a12[0] = 0;
        tv_a21[0] = 0;            tv_a22[0] = 24'd4096;
        tv_b1[0]  = 24'd20480;    tv_b2[0]  = 24'd28672;
        tv_ex1[0] = 5.0;          tv_ex2[0] = 7.0;

        // A=[2,1;1,2], b=[4,5] -> x=[1,2]
        tv_a11[1] = 24'd8192;     tv_a12[1] = 24'd4096;
        tv_a21[1] = 24'd4096;     tv_a22[1] = 24'd8192;
        tv_b1[1]  = 24'd16384;    tv_b2[1]  = 24'd20480;
        tv_ex1[1] = 1.0;          tv_ex2[1] = 2.0;

        // A=[10,0;0,10], b=[25,50] -> x=[2.5,5.0]
        tv_a11[2] = 24'd40960;    tv_a12[2] = 0;
        tv_a21[2] = 0;            tv_a22[2] = 24'd40960;
        tv_b1[2]  = 24'd102400;   tv_b2[2]  = 24'd204800;
        tv_ex1[2] = 2.5;          tv_ex2[2] = 5.0;

        // singular, should damp and solve
        tv_a11[3] = 24'd4096;     tv_a12[3] = 24'd4096;
        tv_a21[3] = 24'd4096;     tv_a22[3] = 24'd4096;
        tv_b1[3]  = 24'd8192;     tv_b2[3]  = 24'd8192;
        tv_ex1[3] = 1.0;          tv_ex2[3] = 1.0;

        // near singular
        tv_a11[4] = 24'd4096;     tv_a12[4] = 24'd4096;
        tv_a21[4] = 24'd4096;     tv_a22[4] = 24'd4096 + 24'd1;
        tv_b1[4]  = 24'd8192;     tv_b2[4]  = 24'd8192 + 24'd1;
        tv_ex1[4] = 1.0;          tv_ex2[4] = 1.0;

        // exact singular, expect ok=0
        tv_a11[5] = 24'd4096;     tv_a12[5] = 24'd4096;
        tv_a21[5] = 24'd4096;     tv_a22[5] = 24'd4096;
        tv_b1[5]  = 24'd8192;     tv_b2[5]  = 24'd8192;
        tv_ex1[5] = 0.0;          tv_ex2[5] = 0.0;

        // small det A=[0.001,0;0,1], b=[1,2] -> x=[~1000,2]
        tv_a11[6] = 24'd4;        tv_a12[6] = 0;
        tv_a21[6] = 0;            tv_a22[6] = 24'd4096;
        tv_b1[6]  = 24'd4096;     tv_b2[6]  = 24'd8192;
        tv_ex1[6] = 1024.0;        tv_ex2[6] = 2.0;

        tv_pivot[0] = 24'd10;
        tv_pivot[1] = 24'd10;
        tv_pivot[2] = 24'd10;
        tv_pivot[3] = 24'd10;
        tv_pivot[4] = 24'd1;
        tv_pivot[5] = 24'd0;
        tv_pivot[6] = 24'd1;

        clk = 0; rst_n = 0; valid_in = 0;
        a11 = 0; a12 = 0; a21 = 0; a22 = 0;
        b1 = 0; b2 = 0; pivot_eps = 24'd10;
        #30 rst_n = 1;
        #20;
        errors = 0;

        for (i = 0; i < 7; i = i + 1) begin
            @(posedge clk);
            a11 = tv_a11[i]; a12 = tv_a12[i];
            a21 = tv_a21[i]; a22 = tv_a22[i];
            b1  = tv_b1[i];  b2  = tv_b2[i];
            pivot_eps = tv_pivot[i];
            valid_in = 1;

            @(posedge clk);
            valid_in = 0;

            wait(valid_out);
            @(posedge clk);

            expected_x1 = tv_ex1[i];
            expected_x2 = tv_ex2[i];

            $display("Test %0d => x1=%0.4f (expect %0.4f) x2=%0.4f (expect %0.4f) ok=%b",
         i,
         to_flt(x1), expected_x1,
         to_flt(x2), expected_x2, ok);

        if (i == 6) begin
            if ((to_flt(x1) - expected_x1) > 5.0 ||
        (expected_x1 - to_flt(x1)) > 5.0 ||
        (to_flt(x2) - expected_x2) > 5.0 ||
        (expected_x2 - to_flt(x2)) > 5.0) begin
        $display("FAIL: test 6 small det");
        errors = errors + 1;
        end
        end 
        else begin
            if ((to_flt(x1) - expected_x1) > 0.01 ||
                (expected_x1 - to_flt(x1)) > 0.01 ||
                (to_flt(x2) - expected_x2) > 0.01 ||
                (expected_x2 - to_flt(x2)) > 0.01) begin
                $display("FAIL: test %0d tolerance", i);
                errors = errors + 1;
            end
        end
        end

        #100;
        if (errors == 0)
            $display("--- ALL TESTS PASS ---");
        else
            $display("--- TESTS FAIL: %0d ---", errors);
        $finish;
    end

endmodule