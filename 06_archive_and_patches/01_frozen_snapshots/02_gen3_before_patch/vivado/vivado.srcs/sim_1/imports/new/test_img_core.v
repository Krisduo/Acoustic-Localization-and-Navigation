`timescale 1ns / 1ps

module test_img_core;

    localparam W_MAX    = 30;
    localparam N_FRAMES = 869;//5652
    localparam V_BITS   = 24 * 60;
    localparam M_BITS   = 24 * 120;
    localparam B_BITS   = 24 * 8;

    reg clk = 0;
    reg rst_n = 0;
    reg start = 0;

    always #10 clk = ~clk;


    reg signed [23:0] initial_x, initial_y, dt_default, n_total;
    reg signed [23:0] lm_lambda, pivot_eps, max_step, stop_step2;
    reg signed [23:0] v_coeff, sigma_us, sigma_uwb;
    reg [4:0] window_size;
    reg [3:0] max_iter;
    reg use_uwb;

    reg signed [V_BITS-1:0] meas_vel;
    reg [59:0] meas_vel_v;
    reg signed [M_BITS-1:0] meas_us;
    reg signed [M_BITS-1:0] meas_us_t;
    reg signed [M_BITS-1:0] meas_uwb;
    reg [119:0] meas_us_v;
    reg [119:0] meas_uwb_v;
    reg signed [B_BITS-1:0] bs_us;
    reg signed [B_BITS-1:0] bs_uwb;

    wire signed [23:0] est_x, est_y;
    wire est_valid, busy, done;
    wire [7:0] iter_count;

    integer csv_fd, csv_row, csv_col, csv_st, csv_len, csv_ok, csv_i;
    reg [8*2048-1:0] csv_line;
    reg [255:0] csv_tok;
    reg [7:0] csv_ch;
    real csv_v;

    reg [23:0] vel_x_mem[0:N_FRAMES-1];
    reg [23:0] vel_y_mem[0:N_FRAMES-1];
    reg [1:0]  vel_v_mem[0:N_FRAMES-1];
    reg [23:0] uwb_mem[0:N_FRAMES-1][0:3];
    reg [3:0]  uwb_v_mem[0:N_FRAMES-1];
    reg [23:0] us_mem[0:N_FRAMES-1][0:3];
    reg [23:0] us_t_mem[0:N_FRAMES-1][0:3];
    reg [3:0]  us_v_mem[0:N_FRAMES-1];
    reg [23:0] gt_x_mem[0:N_FRAMES-1];
    reg [23:0] gt_y_mem[0:N_FRAMES-1];
    reg signed [23:0] inv_dt;

    img_opt_core #(.W_MAX(W_MAX)) uut (
        .clk(clk),
        .rst_n(rst_n),
        .start(start),
        .initial_x(initial_x),
        .initial_y(initial_y),
        .dt_default(dt_default),
        .inv_dt(inv_dt),
        .n_total(n_total),
        .lm_lambda(lm_lambda),
        .pivot_eps(pivot_eps),
        .max_step(max_step),
        .stop_step2(stop_step2),
        .v_coeff(v_coeff),
        .sigma_us(sigma_us),
        .sigma_uwb(sigma_uwb),
        .window_size(window_size),
        .max_iter(max_iter),
        .use_uwb(use_uwb),
        .meas_vel_pack(meas_vel),
        .meas_vel_valid_pack(meas_vel_v),
        .meas_us_xy_pack(meas_us),
        .meas_us_time_pack(meas_us_t),
        .meas_us_valid_pack(meas_us_v),
        .meas_uwb_xy_pack(meas_uwb),
        .meas_uwb_valid_pack(meas_uwb_v),
        .bs_us_pack(bs_us),
        .bs_uwb_pack(bs_uwb),
        .est_x(est_x),
        .est_y(est_y),
        .est_valid(est_valid),
        .iter_count(iter_count),
        .busy(busy),
        .done(done)
    );

    function [23:0] to_fix;
        input real v;
        begin
            to_fix = $rtoi(v * 4096.0);
        end
    endfunction

    function real to_flt;
        input [23:0] v;
        begin
            to_flt = $itor($signed(v)) / 4096.0;
        end
    endfunction

    function real sqrt_ap;
    input real x;
    real y;
    integer i;
    begin
        if (x <= 0.0)
            sqrt_ap = 0.0;
        else begin
            y = (x > 1.0) ? x : 1.0;
            for (i = 0; i < 16; i = i + 1)
                y = (y + x / y) * 0.5;
            sqrt_ap = y;
        end
    end
    endfunction

    function real csv_num;
        input [8*2048-1:0] line;
        input integer idx;
        integer i, j, f;
        reg [255:0] tok;
        real rv;
        begin
            csv_ok = 1;
            i = 0;
            j = 0;
            f = 0;
            rv = 0.0;

            while (i < csv_len && f < idx) begin
                if (line[8*(csv_len-1-i) +: 8] == 8'h2C)
                    f = f + 1;
                i = i + 1;
            end

            tok = 0;
            while (i < csv_len && j < 32 &&
                   line[8*(csv_len-1-i) +: 8] != 8'h2C &&
                   line[8*(csv_len-1-i) +: 8] != 8'h0A &&
                   line[8*(csv_len-1-i) +: 8] != 8'h0D &&
                   line[8*(csv_len-1-i) +: 8] != 8'h00) begin
                tok[8*(31-j) +: 8] = line[8*(csv_len-1-i) +: 8];
                i = i + 1;
                j = j + 1;
            end

            csv_st = $sscanf(tok, "%g", rv);
            if (csv_st <= 0)
                csv_st = $sscanf(tok, "%e", rv);

            if (csv_st <= 0) begin
                csv_ok = 0;
                rv = 0.0;
            end
            csv_num = rv;
        end
    endfunction

    function real traj_x;
        input integer k;
        begin
            if (k >= 0 && k < N_FRAMES)
                traj_x = $itor($signed(gt_x_mem[k])) / 4096.0;
            else
                traj_x = 0.0;
        end
    endfunction

    function real traj_y;
        input integer k;
        begin
            if (k >= 0 && k < N_FRAMES)
                traj_y = $itor($signed(gt_y_mem[k])) / 4096.0;
            else
                traj_y = 0.0;
        end
    endfunction

    function real dist_us;
        input integer a;
        input real px, py;
        real bx, by;
        begin
            case (a)
                0: begin bx = 0.0;   by = 0.0;  end
                1: begin bx = 0.0;   by = 9.91; end
                2: begin bx = 6.73;  by = 9.91; end
                default: begin bx = 6.73; by = 0.0; end
            endcase
            dist_us = sqrt_ap((px-bx)*(px-bx) + (py-by)*(py-by));
        end
    endfunction

    function real dist_uwb;
        input integer a;
        input real px, py;
        real bx, by;
        begin
            case (a)
                0: begin bx = -0.108565; by = -0.164946; end
                1: begin bx = -0.152834; by =  9.460620; end
                2: begin bx =  6.440140; by = 10.089806; end
                default: begin bx =  6.916139; by = 0.594736; end
            endcase
            dist_uwb = sqrt_ap((px-bx)*(px-bx) + (py-by)*(py-by));
        end
    endfunction

    task load_csv;
        integer a;
        integer a2;
        real ts, vx, vy, gx, gy, uw;
        real tof, d3, dz, dxy, tmp;
        real last_us[0:3];
        integer have_last[0:3];
        begin
            // //第一次测试
            // csv_fd = $fopen("D:/app/vivado/img_opt/img_opt.srcs/sim_1/new/fusion_uwb3_imu_50hz.csv", "r");
            
            //第二次测试
            // csv_fd = $fopen("D:/app/vivado/img_opt/img_opt.srcs/sim_1/new/fusion_live_imu_us_rtl.csv", "r");
            

            csv_fd = $fopen("D:/app/vivado/img_opt/img_opt.srcs/sim_1/new/fusion_live_imu_us_40ms.csv", "r");
            // csv_fd = $fopen("D:/app/vivado/img_opt/img_opt.srcs/sim_1/new/fusion_uwb_imu_50hz.csv", "r");
            if (csv_fd == 0) begin
                $display("FAIL: cannot open CSV");
                $finish;
            end

            csv_len = $fgets(csv_line, csv_fd);
            csv_row = 0;
            for (a2 = 0; a2 < 4; a2 = a2 + 1) begin
                last_us[a2] = 0.0;
                have_last[a2] = 0;
            end
            while (csv_row < N_FRAMES && !$feof(csv_fd)) begin
                csv_len = $fgets(csv_line, csv_fd);
                if (csv_len == 0) begin
                    csv_row = N_FRAMES;
                end else begin
                    ts = csv_num(csv_line, 0);
                    vx = csv_num(csv_line, 26);
                    vel_x_mem[csv_row] = csv_ok ? to_fix(vx) : 24'sd0;
                    vel_v_mem[csv_row][0] = csv_ok;

                    vy = csv_num(csv_line, 27);
                    vel_y_mem[csv_row] = csv_ok ? to_fix(vy) : 24'sd0;
                    vel_v_mem[csv_row][1] = csv_ok;

                    for (a = 0; a < 4; a = a + 1) begin
                        uw = csv_num(csv_line, 7 + a);
                        uwb_mem[csv_row][a] = (csv_ok && uw > 0.0) ? to_fix(uw) : 24'sd0;
                        uwb_v_mem[csv_row][a] = (csv_ok && uw > 0.0);

                        tof = csv_num(csv_line, 30 + a);
                        us_mem[csv_row][a]   = 24'sd0;
                        us_t_mem[csv_row][a] = 24'sd0;
                        us_v_mem[csv_row][a] = 1'b0;

                        if (csv_ok && tof > 0.0) begin
                            d3 = 337.0 * (tof / 1000.0);

                            case (a)
                                0: dz = 1.23 - 0.22;   // 0x0002
                                1: dz = 1.27 - 0.22;   // 0x0003
                                2: dz = 1.18 - 0.22;   // 0x0004
                                default: dz = 1.0;
                            endcase

                            tmp = d3*d3 - dz*dz;
                            if (tmp > 0.0) begin
                                dxy = sqrt_ap(tmp);
                        
                                if (!have_last[a] ||
                                    (dxy - last_us[a] <= 0.85 &&
                                    last_us[a] - dxy <= 0.85)) begin
                                    us_mem[csv_row][a]   = to_fix(dxy);
                                    us_t_mem[csv_row][a] = to_fix(ts);
                                    us_v_mem[csv_row][a] = 1'b1;
                                    last_us[a] = dxy;
                                    have_last[a] = 1;
                                end
                            end
                        end
                    end

                    gx = csv_num(csv_line, 53);
                    gy = csv_num(csv_line, 54);
                    gt_x_mem[csv_row] = csv_ok ? to_fix(gx) : 24'sd0;
                    gt_y_mem[csv_row] = csv_ok ? to_fix(gy) : 24'sd0;
                    // // 临时验证：用真实轨迹速度替换 CSV 速度
                    // if (csv_row > 0) begin
                    //     vel_x_mem[csv_row] = to_fix((to_flt(gt_x_mem[csv_row]) - to_flt(gt_x_mem[csv_row-1])) / 0.02);
                    //     vel_y_mem[csv_row] = to_fix((to_flt(gt_y_mem[csv_row]) - to_flt(gt_y_mem[csv_row-1])) / 0.02);
                    //     vel_v_mem[csv_row] = 2'b11;
                    // end else begin
                    //     vel_x_mem[csv_row] = 24'sd0;
                    //     vel_y_mem[csv_row] = 24'sd0;
                    //     vel_v_mem[csv_row] = 2'b11;
                    // end
                    csv_row = csv_row + 1;
                end
            end
            $fclose(csv_fd);
            $display("CSV loaded rows=%0d", csv_row);
            $display("DEBUG vel[4]=%0d/%0d vel_v=%0b/%0b",
                vel_x_mem[4], vel_y_mem[4],
                vel_v_mem[4][0], vel_v_mem[4][1]);
        end
    endtask

    initial begin : test_seq
        integer f, i, a, idx, timeout, errors;
        integer solver_fail_cnt;
        reg [23:0] got_x, got_y;
        reg [23:0] prev_x, prev_y;
        real dx_err, dy_err, rms;
        real max_err;
        integer large_frames[0:N_FRAMES-1];
        real large_dx[0:N_FRAMES-1];
        real large_dy[0:N_FRAMES-1];
        real large_estx[0:N_FRAMES-1];
        real large_esty[0:N_FRAMES-1];
        real large_truex[0:N_FRAMES-1];
        real large_truey[0:N_FRAMES-1];
        integer large_cnt;
        //时间统计变量
        reg [63:0] cyc_maxstep;
        reg [63:0] cyc_init2;
        reg [63:0] cyc_build;
        reg [63:0] cyc_fwd;
        reg [63:0] cyc_bwd;
        reg [63:0] cyc_upd;
        reg [63:0] cyc_conv;
        reg [63:0] cyc_done;
        reg [63:0] total_cyc;
        
        reg [63:0] frame_cyc;
        reg [63:0] total_frame_cyc;
        reg [63:0] total_iter_cnt;

        solver_fail_cnt = 0;
        errors = 0;
        large_cnt = 0;
        rms = 0.0;
        got_x = 0;
        got_y = 0;
        #30 rst_n = 1;
        #20;
        //初始化
        total_frame_cyc = 0;
        total_iter_cnt  = 0;


        load_csv;
        
        $display("DBG mem0 uwb=%0d,%0d,%0d,%0d v=%b,%b,%b,%b",
         uwb_mem[0][0], uwb_mem[0][1], uwb_mem[0][2], uwb_mem[0][3],
         uwb_v_mem[0][0], uwb_v_mem[0][1],
         uwb_v_mem[0][2], uwb_v_mem[0][3]);

        begin: uwb_init
            integer k, ref;
            integer cnt;
            real a1x, a1y, d1;
            real ajx, ajy, dj;
            real ax, ay, bb;
            real h11, h12, h22, b1, b2, detH;

            cnt = 0;
            ref = -1;
            for (k = 0; k < 4; k = k + 1) begin
                if (uwb_v_mem[0][k]) begin
                    cnt = cnt + 1;
                    if (ref < 0)
                        ref = k;
                end
            end

            prev_x = to_fix(-8.11);
            prev_y = to_fix(0.84);

            if (cnt >= 3) begin
                case (ref)
                    0: begin a1x = 0.00;  a1y = 6.72; end
                    1: begin a1x = 0.00;  a1y = 0.00; end
                    2: begin a1x = -9.92; a1y = 0.00; end
                    default: begin a1x = 0.00; a1y = 0.00; end
                endcase

                d1 = to_flt(uwb_mem[0][ref]);

                h11 = 0.0; h12 = 0.0; h22 = 0.0;
                b1  = 0.0; b2  = 0.0;

                for (k = 0; k < 4; k = k + 1) begin
                    if (uwb_v_mem[0][k] && k != ref) begin
                        case (k)
                            0: begin ajx = 0.00;  ajy = 6.72; end
                            1: begin ajx = 0.00;  ajy = 0.00; end
                            2: begin ajx = -9.92; ajy = 0.00; end
                            default: begin ajx = 0.00; ajy = 0.00; end
                        endcase

                        dj = to_flt(uwb_mem[0][k]);

                        ax = 2.0 * (ajx - a1x);
                        ay = 2.0 * (ajy - a1y);
                        bb = d1*d1 - dj*dj + ajx*ajx - a1x*a1x
                           + ajy*ajy - a1y*a1y;

                        h11 = h11 + ax*ax;
                        h12 = h12 + ax*ay;
                        h22 = h22 + ay*ay;
                        b1  = b1  + ax*bb;
                        b2  = b2  + ay*bb;
                    end
                end

                detH = h11*h22 - h12*h12;
                if (detH > 1e-12 || detH < -1e-12) begin
                    prev_x = to_fix((h22*b1 - h12*b2) / detH);
                    prev_y = to_fix((-h12*b1 + h11*b2) / detH);
                end
            end

            initial_x = prev_x;
            initial_y = prev_y;
        end

        meas_vel     = {60{24'sd0}};
        meas_vel_v   = {60{1'b0}};
        meas_us      = {120{24'sd0}};
        meas_us_t    = {120{24'sd0}};
        meas_us_v    = {120{1'b0}};
        meas_uwb     = {120{24'sd0}};
        meas_uwb_v   = {120{1'b0}};
        bs_us        = {8{24'sd0}};
        bs_uwb       = {8{24'sd0}};

        dt_default  = to_fix(0.04);
        inv_dt      = to_fix(25.0);
        n_total     = N_FRAMES;
        lm_lambda   = to_fix(0.001);
        pivot_eps   = 24'd1;
        max_step    = to_fix(0.35);
        stop_step2  = to_fix(0.00000001);
        v_coeff     = to_fix(5.0);
        sigma_us    = to_fix(100);
        sigma_uwb   = to_fix(6.67);
        window_size = 5'd30;
        max_iter    = 4'd6;
        use_uwb     = 1'b0;

        bs_us[0*24 +: 24] = to_fix(0.00);
        bs_us[1*24 +: 24] = to_fix(6.72);
        bs_us[2*24 +: 24] = to_fix(0.00);
        bs_us[3*24 +: 24] = to_fix(0.00);
        bs_us[4*24 +: 24] = to_fix(-9.92);
        bs_us[5*24 +: 24] = to_fix(0.00);
        bs_us[6*24 +: 24] = to_fix(0.00);
        bs_us[7*24 +: 24] = to_fix(0.00);

        bs_uwb[0*24 +: 24] = to_fix(0.00);
        bs_uwb[1*24 +: 24] = to_fix(6.72);
        bs_uwb[2*24 +: 24] = to_fix(0.00);
        bs_uwb[3*24 +: 24] = to_fix(0.00);
        bs_uwb[4*24 +: 24] = to_fix(-9.92);
        bs_uwb[5*24 +: 24] = to_fix(0.00);
        bs_uwb[6*24 +: 24] = to_fix(0.00);
        bs_uwb[7*24 +: 24] = to_fix(0.00);

        $display("=== fusion sliding window test: %0d frames, window=%0d ===",
                 N_FRAMES, window_size);

        // for (f = 0; f < N_FRAMES; f = f + 1) begin
        for (f = 30; f < N_FRAMES; f = f + 1) begin
            cyc_maxstep = 0;
            cyc_init2    = 0;
            cyc_build    = 0;
            cyc_fwd      = 0;
            cyc_bwd      = 0;
            cyc_upd      = 0;
            cyc_conv     = 0;
            cyc_done     = 0;
            frame_cyc = 0;

            if (f + 1 < W_MAX)
                window_size = f + 1;
            else
                window_size = W_MAX;
            // Clear previous frame valid bits.
            meas_vel_v = {60{1'b0}};
            meas_us_v  = {120{1'b0}};
            meas_uwb_v = {120{1'b0}};

            for (i = 0; i < W_MAX; i = i + 1) begin
                idx = f - window_size + 1 + i;
                if (idx < N_FRAMES) begin
                    meas_vel[(i*2 + 0)*24 +: 24] = vel_x_mem[idx];
                    meas_vel[(i*2 + 1)*24 +: 24] = vel_y_mem[idx];
                    meas_vel_v[i*2 + 0] = vel_v_mem[idx][0];
                    meas_vel_v[i*2 + 1] = vel_v_mem[idx][1];

                    for (a = 0; a < 4; a = a + 1) begin
                        meas_us[(i*4 + a)*24 +: 24] = us_mem[idx][a];
                        if (i == 0)
                            meas_us_t[(i*4 + a)*24 +: 24] = dt_default;
                        else
                            meas_us_t[(i*4 + a)*24 +: 24] =
                                us_t_mem[idx][a] -
                                (($signed(f) - $signed(window_size) + $signed(i)) * dt_default);
                        
                        meas_us_v[i*4 + a] = us_v_mem[idx][a];
                        
                        meas_uwb[(i*4 + a)*24 +: 24] = uwb_mem[idx][a];
                        meas_uwb_v[i*4 + a] = uwb_v_mem[idx][a];
                    end
                end else begin
                    meas_vel[(i*2 + 0)*24 +: 24] = 24'sd0;
                    meas_vel[(i*2 + 1)*24 +: 24] = 24'sd0;
                    meas_vel_v[i*2 + 0] = 1'b0;
                    meas_vel_v[i*2 + 1] = 1'b0;

                    for (a = 0; a < 4; a = a + 1) begin
                        meas_us[(i*4 + a)*24 +: 24] = 24'sd0;
                        meas_us_t[(i*4 + a)*24 +: 24] = 24'sd0;
                        meas_us_v[i*4 + a] = 1'b0;
                        meas_uwb[(i*4 + a)*24 +: 24] = 24'sd0;
                        meas_uwb_v[i*4 + a] = 1'b0;
                    end
                end
            end

            // /* 临时验证：关闭IMU速度边 */
            // meas_vel_v = {60{1'b0}};

            // // 临时验证：关闭超声
            // meas_us_v = {120{1'b0}};
            // // 临时验证：再关闭 UWB
            // meas_uwb_v = {120{1'b0}};

            /* UWB本来就是空的，也可以明确关闭 */
            meas_uwb_v = {120{1'b0}};

if (f == 0) begin
    $display("DBG frame0 pack uwb=%0d,%0d,%0d,%0d v=%b,%b,%b,%b",
             meas_uwb[0*24 +: 24],
             meas_uwb[1*24 +: 24],
             meas_uwb[2*24 +: 24],
             meas_uwb[3*24 +: 24],
             meas_uwb_v[0], meas_uwb_v[1],
             meas_uwb_v[2], meas_uwb_v[3]);
end

            @(posedge clk);
            start = 1'b1;
            @(posedge clk);
            start = 1'b0;

            timeout = 0;
            while (!done && timeout < 2000000) begin
                @(posedge clk);
                timeout = timeout + 1;
                frame_cyc = frame_cyc + 1;
                case (uut.st)
                    4'd12: cyc_maxstep = cyc_maxstep + 1;
                    4'd1:  cyc_init2    = cyc_init2 + 1;
                    4'd2:  cyc_build    = cyc_build + 1;
                    4'd3, 4'd8, 4'd9:   cyc_fwd = cyc_fwd + 1;
                    4'd4, 4'd10, 4'd11: cyc_bwd = cyc_bwd + 1;
                    4'd5:  cyc_upd      = cyc_upd + 1;
                    4'd6:  cyc_conv     = cyc_conv + 1;
                    4'd7:  cyc_done     = cyc_done + 1;
                endcase

                        if (f == 0 && uut.u_hb.st == 12) begin
    $display("HB f0 UWB_SEL bs=%0d valid=%0d dist=%0d",
             uut.u_hb.bs_idx,
             uut.u_hb.cur_uwb_valid,
             uut.u_hb.cur_uwb_dist);
end

if (f == 0 && uut.u_hb.st == 18) begin
    $display("HB f0 H=%0d,%0d,%0d,%0d g=%0d,%0d",
             uut.u_hb.H_ii_11,
             uut.u_hb.H_ii_12,
             uut.u_hb.H_ii_21,
             uut.u_hb.H_ii_22,
             uut.u_hb.g_i_x,
             uut.u_hb.g_i_y);
end

                if (f == 0 && i == 0 && uut.iter == 0) begin
    $display("DBG frame0 uwb=%0d,%0d,%0d,%0d v=%b,%b,%b,%b bs0=(%0d,%0d) bs1=(%0d,%0d) bs2=(%0d,%0d)",
             uut.muw[0], uut.muw[1], uut.muw[2], uut.muw[3],
             uut.muwv[0], uut.muwv[1], uut.muwv[2], uut.muwv[3],
             uut.bsuw[0], uut.bsuw[1],
             uut.bsuw[2], uut.bsuw[3],
             uut.bsuw[4], uut.bsuw[5]);
end
                // //测试
                // if (f == 1 && uut.u_hb.st == 20 && !uut.u_hb.acc_us) begin
                //     $display("RTL UWBA1 node=%0d bs=%0d residual=%0d jacx=%0d jacy=%0d",
                //         uut.i,
                //         uut.u_hb.bs_idx,
                //         uut.u_hb.residual_reg,
                //         uut.u_hb.jac_ix_reg,
                //         uut.u_hb.jac_iy_reg);
                //     $display("RTL frame1 solver A=%0d,%0d,%0d,%0d b=%0d,%0d",
                //         uut.A11_r, uut.A12_r, uut.A21_r, uut.A22_r,
                //         uut.b1_r, uut.b2_r);

                //     $display("RTL frame1 gv0=%0d,%0d gv1=%0d,%0d",
                //         uut.gv[0][0], uut.gv[0][1],
                //          uut.gv[1][0], uut.gv[1][1]);
                // end

                if (uut.sv && !uut.solver_ok) begin
                    solver_fail_cnt = solver_fail_cnt + 1;
                        if (solver_fail_cnt <= 20)
                            $display("solver_fail frame=%0d i=%0d A=%0d,%0d,%0d,%0d b=%0d,%0d sv1=%0d sv2=%0d ok=%0d",
                                f, uut.i,
                                uut.sa11, uut.sa12, uut.sa21, uut.sa22,
                                uut.sb1,  uut.sb2,
                                uut.sv1, uut.sv2,
                                uut.solver_ok);
                    end
            end

            if (timeout >= 2000000) begin
                $display("FAIL: frame %0d timeout hb_st=%0d hb_bs=%0d core_st=%0d",
                         f, uut.u_hb.st, uut.u_hb.bs_idx, uut.st);
                errors = errors + 1;
            end else begin
                @(posedge clk);
                got_x = est_x;
                got_y = est_y;
                total_frame_cyc = total_frame_cyc + frame_cyc;
                total_iter_cnt  = total_iter_cnt + uut.iter_count;


                if (f == 100) begin
                    total_cyc = cyc_maxstep + cyc_init2 + cyc_build +
                    cyc_fwd + cyc_bwd + cyc_upd +
                    cyc_conv + cyc_done;

                $display("frame %0d cycles: maxstep=%0d init2=%0d build=%0d fwd=%0d bwd=%0d upd=%0d conv=%0d done=%0d total=%0d",
                        f, cyc_maxstep, cyc_init2, cyc_build,
                        cyc_fwd, cyc_bwd, cyc_upd, cyc_conv,
                        cyc_done, total_cyc);

                $display("frame %0d ms@50MHz: total=%0.4f ms",
                    f, total_cyc / 50000.0);
                end

                dx_err = to_flt(got_x) - traj_x(f);
                dy_err = to_flt(got_y) - traj_y(f);
                rms = rms + dx_err*dx_err + dy_err*dy_err;
                max_err = (dx_err > 0.0) ? dx_err : -dx_err;
                if (dy_err > 0.0) begin
                    if (dy_err > max_err)
                        max_err = dy_err;
                end else begin
                    if (-dy_err > max_err)
                        max_err = -dy_err;
                end

                if (max_err > 0.10) begin
                    large_frames[large_cnt] = f;
                    large_dx[large_cnt]     = dx_err;
                    large_dy[large_cnt]     = dy_err;
                    large_estx[large_cnt]   = to_flt(got_x);
                    large_esty[large_cnt]   = to_flt(got_y);
                    large_truex[large_cnt]  = traj_x(f);
                    large_truey[large_cnt]  = traj_y(f);
                    large_cnt = large_cnt + 1;
                end

                $display("frame %0d: win=%0d est=(%0.4f,%0.4f) true=(%0.4f,%0.4f) err=(%0.4f,%0.4f)",
                        f,
                        window_size,
                        to_flt(got_x), to_flt(got_y),
                        traj_x(f), traj_y(f),
                        to_flt(got_x) - traj_x(f),
                        to_flt(got_y) - traj_y(f));

                prev_x = got_x;
                prev_y = got_y;
            end
        end

        rms = sqrt_ap(rms / N_FRAMES);
        // rms = sqrt_ap(rms / (N_FRAMES - 30));//这里改一下

        $display("=== RTL timing @50MHz ===");
        $display("graph_optimization total cycles : %0d", total_frame_cyc);
        $display("graph_optimization total ms      : %0.4f ms",
                total_frame_cyc / 50000.0);
        $display("average per frame               : %0.4f ms/frame",
         total_frame_cyc / N_FRAMES / 50000.0);
        $display("average per iteration           : %0.4f ms/iter",
                total_frame_cyc /
                (total_iter_cnt > 0 ? total_iter_cnt : 1) / 50000.0);


        $display("=== frames with max err > 0.10m: %0d ===", large_cnt);
        for (i = 0; i < large_cnt; i = i + 1) begin
            $display("frame %0d: est=(%0.4f,%0.4f) true=(%0.4f,%0.4f) err=(%0.4f,%0.4f)",
                    large_frames[i],
                    large_estx[i], large_esty[i],
                    large_truex[i], large_truey[i],
                    large_dx[i], large_dy[i]);
        end



        $display("RMS error = %0.4f m", rms);

        $display("solver_fail_count=%0d", solver_fail_cnt);

        if (rms > 1.00) begin
            $display("FAIL: RMS too large");
            errors = errors + 1;
        end

        if (errors == 0)
            $display("PASS: fusion sliding window test");
        else
            $display("FAIL: %0d check(s)", errors);

        #100;
        $finish;
    end

endmodule
