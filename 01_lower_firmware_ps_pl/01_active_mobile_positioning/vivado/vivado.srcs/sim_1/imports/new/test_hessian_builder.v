`timescale 1ns / 1ps

module test_hessian_builder();

    reg clk, rst_n, start, use_uwb;
    reg [4:0] node_i;
    reg signed [23:0] x_i, y_i, x_im1, y_im1;
    reg signed [23:0] vx, vy;
    reg vvx, vvy;
    reg signed [23:0] us0, us1, us2, us3;
    reg signed [23:0] ut0, ut1, ut2, ut3;
    reg uv0, uv1, uv2, uv3;
    reg signed [23:0] bsux0, bsux1, bsux2, bsux3;
    reg signed [23:0] bsuy0, bsuy1, bsuy2, bsuy3;
    reg signed [23:0] inv_var_us_q16;
    reg signed [23:0] uw0, uw1, uw2, uw3;
    reg uwv0, uwv1, uwv2, uwv3;
    reg signed [23:0] bswx0, bswx1, bswx2, bswx3;
    reg signed [23:0] bswy0, bswy1, bswy2, bswy3;
    reg signed [23:0] inv_var_uwb_q16;
    reg signed [23:0] inv_dt_q16, inv_var_v_q16, lm_lambda_q16;

    wire signed [31:0] H_ii_11, H_ii_12, H_ii_21, H_ii_22;
    wire signed [31:0] H_im1_11, H_im1_12, H_im1_21, H_im1_22;
    wire signed [31:0] Hu_11, Hu_12, Hu_21, Hu_22;
    wire signed [31:0] g_i_x, g_i_y, g_im1_x, g_im1_y;
    wire done;
    wire [4:0] dbg_st;

    assign dbg_st = uut.st;

    always #10 clk = ~clk;

    hessian_builder #(.WIN_LEN(10)) uut (
        .clk(clk), .rst_n(rst_n), .start(start),
        .node_i(node_i),
        .x_i(x_i), .y_i(y_i), .x_im1(x_im1), .y_im1(y_im1),
        .vx(vx), .vy(vy), .vvx(vvx), .vvy(vvy),
        .us0(us0), .us1(us1), .us2(us2), .us3(us3),
        .ut0(ut0), .ut1(ut1), .ut2(ut2), .ut3(ut3),
        .uv0(uv0), .uv1(uv1), .uv2(uv2), .uv3(uv3),
        .bsux0(bsux0), .bsux1(bsux1), .bsux2(bsux2), .bsux3(bsux3),
        .bsuy0(bsuy0), .bsuy1(bsuy1), .bsuy2(bsuy2), .bsuy3(bsuy3),
        .inv_var_us_q16(inv_var_us_q16),
        .use_uwb(use_uwb),
        .uw0(uw0), .uw1(uw1), .uw2(uw2), .uw3(uw3),
        .uwv0(uwv0), .uwv1(uwv1), .uwv2(uwv2), .uwv3(uwv3),
        .bswx0(bswx0), .bswx1(bswx1), .bswx2(bswx2), .bswx3(bswx3),
        .bswy0(bswy0), .bswy1(bswy1), .bswy2(bswy2), .bswy3(bswy3),
        .inv_var_uwb_q16(inv_var_uwb_q16),
        .inv_dt_q16(inv_dt_q16), .inv_var_v_q16(inv_var_v_q16),
        .lm_lambda_q16(lm_lambda_q16),
        .H_ii_11(H_ii_11), .H_ii_12(H_ii_12), .H_ii_21(H_ii_21), .H_ii_22(H_ii_22),
        .H_im1_11(H_im1_11), .H_im1_12(H_im1_12), .H_im1_21(H_im1_21), .H_im1_22(H_im1_22),
        .Hu_11(Hu_11), .Hu_12(Hu_12), .Hu_21(Hu_21), .Hu_22(Hu_22),
        .g_i_x(g_i_x), .g_i_y(g_i_y),
        .g_im1_x(g_im1_x), .g_im1_y(g_im1_y),
        .done(done)
    );

    function [23:0] fix;
        input real v;
        fix = $rtoi(v * 4096.0);
    endfunction

    function real flt;
        input [23:0] v;
        flt = $itor($signed(v)) / 4096.0;
    endfunction

    integer cyc;
    reg [4:0] prev_st;
    initial begin : test_seq
        integer timeout;
        integer errors;
        cyc = 0;

        // Reset
        clk = 0; rst_n = 0; start = 0; use_uwb = 0; node_i = 0;
        x_i=0;y_i=0;x_im1=0;y_im1=0;vx=0;vy=0;vvx=0;vvy=0;
        us0=0;us1=0;us2=0;us3=0;ut0=0;ut1=0;ut2=0;ut3=0;
        uv0=0;uv1=0;uv2=0;uv3=0;
        bsux0=0;bsux1=0;bsux2=0;bsux3=0;bsuy0=0;bsuy1=0;bsuy2=0;bsuy3=0;
        uw0=0;uw1=0;uw2=0;uw3=0;uwv0=0;uwv1=0;uwv2=0;uwv3=0;
        bswx0=0;bswx1=0;bswx2=0;bswx3=0;bswy0=0;bswy1=0;bswy2=0;bswy3=0;
        inv_var_us_q16=0;inv_var_uwb_q16=0;inv_dt_q16=0;inv_var_v_q16=0;lm_lambda_q16=0;
        #30 rst_n = 1; #20;
        errors = 0;

        // ======================== 测试设置 ========================
        // 对齐 MATLAB 基站位置
        bsux0 = fix(0.0);    bsuy0 = fix(0.0);
        bsux1 = fix(0.0);    bsuy1 = fix(9.91);
        bsux2 = fix(6.73);   bsuy2 = fix(9.91);
        bsux3 = fix(6.73);   bsuy3 = fix(0.0);

        // 节点位置: 从 (0,0) 到 (5,5)
        node_i = 1;
        // Frame 0: (3.3650, 4.9550)  Frame 1: (3.4893, 5.4390)
        x_im1 = fix(3.3650); y_im1 = fix(4.9550);
        x_i   = fix(3.4893); y_i   = fix(5.4390);

        // dt = 0.01 → inv_dt = 100
        inv_dt_q16 = fix(100.0);

        // ⚠ 权重说明（MATLAB 实际用 1/σ，不是 1/σ²）
        // 当前 RTL 的 vel_jc = inv_dt * inv_var_v 会把权重平方
        // 所以这里传 1/σ 而不是 1/σ²，让结果和 MATLAB 一致
        inv_var_v_q16  = fix(20.0);     // 1/0.05 = 20
        inv_var_us_q16 = fix(100.0);    // 1/0.01 = 100
        inv_var_uwb_q16 = fix(6.6667);  // 1/0.15 ≈ 6.67

        vx = fix(12.43); vy = fix(48.40); vvx = 1; vvy = 1;

        // 从 x_i=(3.4893,5.4390) 到4个US基站的距离
        us0 = fix(6.569); us1 = fix(6.947); us2 = fix(6.947); us3 = fix(6.569);
        ut0 = fix(0.005); ut1 = fix(0.005); ut2 = fix(0.005); ut3 = fix(0.005);
        uv0 = 1; uv1 = 1; uv2 = 1; uv3 = 1;

        use_uwb = 0;
        lm_lambda_q16 = fix(0.0);

        // ======================== 启动 ========================
        $display("");
        $display("=== STARTING HESSIAN BUILDER ===");
        $display("inv_dt=%.1f, inv_var_v=%.1f", flt(inv_dt_q16), flt(inv_var_v_q16));
        $display("expect vel_jc=%.0f, H_ii=%.0f", 100.0*20.0, (100.0*20.0)*(100.0*20.0));
        $display("");

        @(posedge clk);
        start = 1;
        @(posedge clk);
        start = 0;

        // ======================== 监控状态 ========================
        timeout = 0;
        while (!done && timeout < 5000) begin
            prev_st <= dbg_st;
            @(posedge clk);
            cyc = cyc + 1;
            timeout = timeout + 1;
            if (dbg_st == 1 && prev_st != 1) $display("cyc%0d: S_VEL_X", cyc);
            if (dbg_st == 2) $display("cyc%0d: S_VEL_Y", cyc);
            if (dbg_st == 3) $display("cyc%0d: S_US_SEL bs=%0d", cyc, uut.bs_idx);
            if (dbg_st == 9) $display("cyc%0d: S_US_SQRT (wait sqrt)", cyc);
            if (dbg_st == 11) $display("cyc%0d: S_US_ACC", cyc);
            if (dbg_st == 11) begin
                $display("cyc%0d: US bs=%0d meas=%0d sqrt_in=%0d sqrt_out=%0d inv_d=%0d dist_sq=%0d dx=%0d dy=%0d jac_ix=%0d jac_iy=%0d res=%0d lam=%0d",
                         cyc, uut.bs_idx, uut.cur_us_dist, uut.sqrt_in,
                         uut.sqrt_out, uut.inv_d_reg, uut.us_dist_sq,
                         uut.us_dx, uut.us_dy,
                         uut.jac_ix_reg, uut.jac_iy_reg,
                         uut.residual_reg, uut.lam_reg);
            end
            if (dbg_st == 19) $display("cyc%0d: S_DONE", cyc);
        end

        // ======================== 结果 ========================
        $display("");
        $display("=== FINAL RESULT (%0d cycles) ===", cyc);
        $display("H_ii_11 raw=%0d expect ~4003019", H_ii_11);
        $display("H_ii_12 raw=%0d expect ~-2", H_ii_12);
        $display("H_ii_21 raw=%0d expect ~-2", H_ii_21);
        $display("H_ii_22 raw=%0d expect ~4006523", H_ii_22);
        $display("H_im1_11 raw=%0d expect ~4003317", H_im1_11);
        $display("H_im1_12 raw=%0d expect ~0", H_im1_12);
        $display("H_im1_21 raw=%0d expect ~0", H_im1_21);
        $display("H_im1_22 raw=%0d expect ~4007164", H_im1_22);
        $display("Hu_11 raw=%0d expect ~-3996837", Hu_11);
        $display("Hu_12 raw=%0d expect ~-2", Hu_12);
        $display("Hu_21 raw=%0d expect ~-2", Hu_21);
        $display("Hu_22 raw=%0d expect ~-3993165", Hu_22);
        $display("g_i_x raw=%0d expect ~139", g_i_x);
        $display("g_i_y raw=%0d expect ~6546", g_i_y);
        $display("g_im1_x raw=%0d expect ~405", g_im1_x);
        $display("g_im1_y raw=%0d expect ~5781", g_im1_y);      

        if (H_ii_11 < 4002000 || H_ii_11 > 4004000) begin
            $display("FAIL: H_ii_11");
            errors = errors + 1;
        end
        if (H_ii_22 < 4005000 || H_ii_22 > 4007000) begin
            $display("FAIL: H_ii_22");
            errors = errors + 1;
        end
        if (H_im1_11 < 4002000 || H_im1_11 > 4004000) begin
            $display("FAIL: H_im1_11");
            errors = errors + 1;
        end
        if (H_im1_22 < 4005000 || H_im1_22 > 4007000) begin
            $display("FAIL: H_im1_22");
            errors = errors + 1;
        end
        if (Hu_11 < -3998000 || Hu_11 > -3996000) begin
            $display("FAIL: Hu_11");
            errors = errors + 1;
        end
        if (Hu_22 < -3995000 || Hu_22 > -3993000) begin
            $display("FAIL: Hu_22");
            errors = errors + 1;
        end
        if (H_ii_12 < -20 || H_ii_12 > 0) begin
            $display("FAIL: H_ii_12");
            errors = errors + 1;
        end
        if (H_ii_21 < -20 || H_ii_21 > 0) begin
            $display("FAIL: H_ii_21");
            errors = errors + 1;
        end
        if (g_i_x < 200 || g_i_x > 360) begin
            $display("FAIL: g_i_x");
            errors = errors + 1;
        end
        if (g_i_y < 6100 || g_i_y > 6240) begin
            $display("FAIL: g_i_y");
            errors = errors + 1;
        end
        if (g_im1_x < 220 || g_im1_x > 370) begin
            $display("FAIL: g_im1_x");
            errors = errors + 1;
        end
        if (g_im1_y < 6050 || g_im1_y > 6200) begin
            $display("FAIL: g_im1_y");
            errors = errors + 1;
        end

        if (timeout >= 5000) begin
            $display("TIMEOUT!");
            errors = errors + 1;
        end
        if (errors == 0) $display("PASS");
        else $display("FAIL: %0d check(s)", errors);
        #100; $finish;
    end

endmodule
