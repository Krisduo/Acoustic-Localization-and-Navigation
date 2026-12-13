`timescale 1ns / 1ps

module test_img_opt_top;

    localparam W_MAX    = 30;
    localparam N_FRAMES = 5652;

    reg clk = 0;
    reg rst_n = 0;
    always #10 clk = ~clk;

    reg [11:0] awaddr;
    reg        awvalid;
    reg [31:0] wdata;
    reg        wvalid;
    reg        bready;

    wire       awready;
    wire       wready;
    wire       bvalid;
    wire [1:0] bresp;

    reg [11:0] araddr;
    reg        arvalid;
    reg        rready;

    wire       arready;
    wire       rvalid;
    wire [31:0] rdata;
    wire [1:0] rresp;

    wire interrupt;

//     always @(posedge clk) begin
//     if (uut.u_core.frame_idx >= 64 &&
//         uut.u_core.frame_idx <= 77 &&
//         uut.u_core.iter == 0 &&
//         uut.u_core.u_hb.done) begin

//         $display("HB f=%0d iter=%0d i=%0d uv=%b uwbv=%b",
//                  uut.u_core.frame_idx,
//                  uut.u_core.iter,
//                  uut.u_core.i,
//                  {uut.u_core.muv[uut.u_core.i*4+3],
//                   uut.u_core.muv[uut.u_core.i*4+2],
//                   uut.u_core.muv[uut.u_core.i*4+1],
//                   uut.u_core.muv[uut.u_core.i*4+0]},
//                  {uut.u_core.muwv[uut.u_core.i*4+3],
//                   uut.u_core.muwv[uut.u_core.i*4+2],
//                   uut.u_core.muwv[uut.u_core.i*4+1],
//                   uut.u_core.muwv[uut.u_core.i*4+0]});

//         $display("  pos=(%0d,%0d) prev=(%0d,%0d) pest=(%0d,%0d)",
//                  uut.u_core.xw_x_cur,
//                  uut.u_core.xw_y_cur,
//                  uut.u_core.xw_x_prev,
//                  uut.u_core.xw_y_prev,
//                  uut.u_core.prev_est_x,
//                  uut.u_core.prev_est_y);

//         $display("  us=(%0d,%0d,%0d,%0d) uwb=(%0d,%0d,%0d,%0d)",
//                  uut.u_core.mux[uut.u_core.i*4+0],
//                  uut.u_core.mux[uut.u_core.i*4+1],
//                  uut.u_core.mux[uut.u_core.i*4+2],
//                  uut.u_core.mux[uut.u_core.i*4+3],
//                  uut.u_core.muw[uut.u_core.i*4+0],
//                  uut.u_core.muw[uut.u_core.i*4+1],
//                  uut.u_core.muw[uut.u_core.i*4+2],
//                  uut.u_core.muw[uut.u_core.i*4+3]);

//         $display("  H=(%0d,%0d,%0d,%0d) g=(%0d,%0d)",
//                  uut.u_core.hh11_i,
//                  uut.u_core.hh12_i,
//                  uut.u_core.hh21_i,
//                  uut.u_core.hh22_i,
//                  uut.u_core.hg1_i,
//                  uut.u_core.hg2_i);
//     end
// end

//      always @(posedge clk) begin
//         if (uut.u_core.frame_idx >= 480 &&
//             uut.u_core.frame_idx <= 484 &&
//             uut.u_core.u_hb.done) begin

//             $display("HB f=%0d i=%0d uv=%b uwbv=%b",
//                      uut.u_core.frame_idx,
//                      uut.u_core.i,
//                      {uut.u_core.muv[uut.u_core.i*4+3],
//                       uut.u_core.muv[uut.u_core.i*4+2],
//                       uut.u_core.muv[uut.u_core.i*4+1],
//                       uut.u_core.muv[uut.u_core.i*4+0]},
//                      {uut.u_core.muwv[uut.u_core.i*4+3],
//                       uut.u_core.muwv[uut.u_core.i*4+2],
//                       uut.u_core.muwv[uut.u_core.i*4+1],
//                       uut.u_core.muwv[uut.u_core.i*4+0]});

//             $display("  us=(%0d,%0d,%0d,%0d) uwb=(%0d,%0d,%0d,%0d)",
//                      uut.u_core.mux[uut.u_core.i*4+0],
//                      uut.u_core.mux[uut.u_core.i*4+1],
//                      uut.u_core.mux[uut.u_core.i*4+2],
//                      uut.u_core.mux[uut.u_core.i*4+3],
//                      uut.u_core.muw[uut.u_core.i*4+0],
//                      uut.u_core.muw[uut.u_core.i*4+1],
//                      uut.u_core.muw[uut.u_core.i*4+2],
//                      uut.u_core.muw[uut.u_core.i*4+3]);

//             $display("  H=(%0d,%0d,%0d,%0d) g=(%0d,%0d)",
//                      uut.u_core.hh11_i,
//                      uut.u_core.hh12_i,
//                      uut.u_core.hh21_i,
//                      uut.u_core.hh22_i,
//                      uut.u_core.hg1_i,
//                      uut.u_core.hg2_i);
//         end
//     end
    
    img_opt_top #(.W_MAX(W_MAX)) uut (
        .S_AXI_ACLK(clk),
        .S_AXI_ARESETN(rst_n),
        .s_axi_awaddr(awaddr),
        .s_axi_awvalid(awvalid),
        .s_axi_awready(awready),
        .s_axi_wdata(wdata),
        .s_axi_wvalid(wvalid),
        .s_axi_wready(wready),
        .s_axi_bresp(bresp),
        .s_axi_bvalid(bvalid),
        .s_axi_bready(bready),
        .s_axi_araddr(araddr),
        .s_axi_arvalid(arvalid),
        .s_axi_arready(arready),
        .s_axi_rdata(rdata),
        .s_axi_rresp(rresp),
        .s_axi_rvalid(rvalid),
        .s_axi_rready(rready),
        .interrupt(interrupt)
    );

    function [31:0] to_fix;
        input real v;
        begin
            to_fix = $rtoi(v * 65536.0);
        end
    endfunction

    function real to_flt;
        input [31:0] v;
        begin
            to_flt = $itor($signed(v)) / 65536.0;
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

    integer csv_fd, csv_row, csv_col, csv_st, csv_len, csv_ok, csv_i;
    reg [8*2048-1:0] csv_line;
    reg [255:0] csv_tok;
    reg [7:0] csv_ch;
    real csv_v;

    reg [31:0] vel_x_mem[0:N_FRAMES-1];
    reg [31:0] vel_y_mem[0:N_FRAMES-1];
    reg [1:0]  vel_v_mem[0:N_FRAMES-1];

    reg [31:0] uwb_mem[0:N_FRAMES-1][0:3];
    reg [3:0]  uwb_v_mem[0:N_FRAMES-1];

    reg [31:0] us_mem[0:N_FRAMES-1][0:3];
    reg [31:0] us_t_mem[0:N_FRAMES-1][0:3];
    reg [3:0]  us_v_mem[0:N_FRAMES-1];

    reg [31:0] gt_x_mem[0:N_FRAMES-1];
    reg [31:0] gt_y_mem[0:N_FRAMES-1];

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
            tok = 0;

            while (i < csv_len && f < idx) begin
                if (line[8*(csv_len-1-i) +: 8] == 8'h2C)
                    f = f + 1;
                i = i + 1;
            end

            while (i < csv_len && j < 32 &&
                   line[8*(csv_len-1-i) +: 8] != 8'h2C &&
                   line[8*(csv_len-1-i) +: 8] != 8'h0A &&
                   line[8*(csv_len-1-i) +: 8] != 8'h0D &&
                   line[8*(csv_len-1-i) +: 8] != 8'h00) begin
                tok[8*(31-j) +: 8] = line[8*(csv_len-1-i) +: 8];
                i = i + 1;
                j = j + 1;
            end

            csv_st = $sscanf(tok, "%f", rv);
            if (csv_st <= 0) begin
                csv_ok = 0;
                rv = 0.0;
            end
            csv_num = rv;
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
            csv_fd = $fopen("D:/app/vivado/img_opt/img_opt.srcs/sim_1/new/cleaned_go_uwb_us_imu_raw.csv", "r");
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
                    vel_x_mem[csv_row] = csv_ok ? to_fix(vx) : 32'sd0;
                    vel_v_mem[csv_row][0] = csv_ok;

                    vy = csv_num(csv_line, 27);
                    vel_y_mem[csv_row] = csv_ok ? to_fix(vy) : 32'sd0;
                    vel_v_mem[csv_row][1] = csv_ok;

                    for (a = 0; a < 4; a = a + 1) begin
                        uw = csv_num(csv_line, 7 + a);
                        uwb_mem[csv_row][a] = (csv_ok && uw > 0.0) ? to_fix(uw) : 32'sd0;
                        uwb_v_mem[csv_row][a] = (csv_ok && uw > 0.0);

                        tof = csv_num(csv_line, 30 + a);
                        // if ( csv_row <= 40)
                        //     $display("TOF row=%0d a=%0d tof=%0f ok=%0d",
                        //              csv_row, a, tof, csv_ok);
                        us_mem[csv_row][a]   = 32'sd0;
                        us_t_mem[csv_row][a] = 32'sd0;
                        us_v_mem[csv_row][a] = 1'b0;

                        if (csv_ok && tof > 0.0) begin
                            d3 = 337.0 * (tof / 1000.0);

                            case (a)
                                0: dz = 1.406 - 0.22;
                                1: dz = 1.425 - 0.22;
                                2: dz = 1.467 - 0.22;
                                default: dz = 1.419 - 0.22;
                            endcase

                            tmp = d3*d3 - dz*dz;
                            if (tmp > 0.0) begin
                                dxy = sqrt_ap(tmp);

                                if (!have_last[a] ||
                                    (dxy - last_us[a] <= 0.80 &&
                                     last_us[a] - dxy <= 0.80)) begin
                                    us_mem[csv_row][a]   = to_fix(dxy);
                                    us_t_mem[csv_row][a] = to_fix(ts);
                                    us_v_mem[csv_row][a] = 1'b1;
                                    last_us[a] = dxy;
                                    have_last[a] = 1;
                                end

                                if (csv_row >= 450 && csv_row <= 485 &&
                            us_v_mem[csv_row][a]) begin
                            $display("US_MEM row=%0d a=%0d dxy=%0d t=%0d",
                                     csv_row, a,
                                     us_mem[csv_row][a],
                                     us_t_mem[csv_row][a]);
                        end

                            end
                        end
                    end

                    gx = csv_num(csv_line, 53);
                    gy = csv_num(csv_line, 54);
                    gt_x_mem[csv_row] = csv_ok ? to_fix(gx) : 32'sd0;
                    gt_y_mem[csv_row] = csv_ok ? to_fix(gy) : 32'sd0;

                    csv_row = csv_row + 1;
                end
            end

            $fclose(csv_fd);
            $display("CSV loaded rows=%0d", csv_row);
        end
    endtask

    task axi_write;
        input [11:0] a;
        input [31:0] d;
        integer timeout;
        begin
            @(posedge clk);
            awaddr  <= a;
            awvalid <= 1'b1;
            wdata   <= d;
            wvalid  <= 1'b1;
            bready  <= 1'b0;

            timeout = 0;
            while (!(awready && wready)) begin
                @(posedge clk);
                timeout = timeout + 1;
                if (timeout > 1000) begin
                    $display("FAIL: AXI write timeout addr=%0h", a);
                    $finish;
                end
            end

            awvalid <= 1'b0;
            wvalid  <= 1'b0;
            bready  <= 1'b1;

            @(posedge clk);
            timeout = 0;
            while (!bvalid) begin
                @(posedge clk);
                timeout = timeout + 1;
                if (timeout > 2000) begin
                    $display("FAIL: AXI write response timeout addr=%0h", a);
                    $finish;
                end
            end
            bready <= 1'b0;
        end
    endtask

    task axi_read;
        input  [11:0] a;
        output [31:0] d;
        integer timeout;
        begin
            @(posedge clk);
            araddr  <= a;
            arvalid <= 1'b1;
            rready  <= 1'b0;

            timeout = 0;
            while (!arready) begin
                @(posedge clk);
                timeout = timeout + 1;
                if (timeout > 1000) begin
                    $display("FAIL: AXI read addr timeout addr=%0h", a);
                    $finish;
                end
            end
            arvalid <= 1'b0;

            timeout = 0;
            while (!rvalid) begin
                @(posedge clk);
                timeout = timeout + 1;
                if (timeout > 1000) begin
                    $display("FAIL: AXI read data timeout addr=%0h", a);
                    $finish;
                end
            end
            d = rdata;
            rready <= 1'b1;
            @(posedge clk);
            rready <= 1'b0;
        end
    endtask

    integer f, i, a, idx, timeout, errors, window_size;
    reg [31:0] ex, ey, prev_x, prev_y;
    reg signed [31:0] dt_default;
    real dx_err, dy_err, rms, max_err;
    integer large_frames[0:N_FRAMES-1];
    real large_dx[0:N_FRAMES-1];
    real large_dy[0:N_FRAMES-1];
    real large_estx[0:N_FRAMES-1];
    real large_esty[0:N_FRAMES-1];
    real large_truex[0:N_FRAMES-1];
    real large_truey[0:N_FRAMES-1];
    integer large_cnt;
    integer frame_cyc;
    integer total_frame_cyc;
    integer total_iter_cnt;

    initial begin
        errors = 0;
        dt_default = to_fix(0.02);
        rms = 0.0;
        total_frame_cyc = 0;
        total_iter_cnt  = 0;
        large_cnt = 0;
        ex = 0;
        ey = 0;
        


        awaddr = 0; awvalid = 0; wdata = 0; wvalid = 0; bready = 0;
        araddr = 0; arvalid = 0; rready = 0;

        #200 rst_n = 1;
        #200;

        load_csv;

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

            prev_x = to_fix(4.9738);
            prev_y = to_fix(3.4120);

            if (cnt >= 3) begin
                case (ref)
                    0: begin a1x = -0.108565; a1y = -0.164946; end
                    1: begin a1x = -0.152834; a1y =  9.460620; end
                    2: begin a1x =  6.440140; a1y = 10.089806; end
                    default: begin a1x = 6.916139; a1y = 0.594736; end
                endcase

                d1 = to_flt(uwb_mem[0][ref]);

                h11 = 0.0; h12 = 0.0; h22 = 0.0;
                b1  = 0.0; b2  = 0.0;

                for (k = 0; k < 4; k = k + 1) begin
                    if (uwb_v_mem[0][k] && k != ref) begin
                        case (k)
                            0: begin ajx = -0.108565; ajy = -0.164946; end
                            1: begin ajx = -0.152834; ajy =  9.460620; end
                            2: begin ajx =  6.440140; ajy = 10.089806; end
                            default: begin ajx = 6.916139; ajy = 0.594736; end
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
        end
        


        axi_write(12'h010, prev_x);
        axi_write(12'h014, prev_y);
        axi_write(12'h00C, to_fix(0.02));
        axi_write(12'h018, 32'd1);
        axi_write(12'h01C, 32'd30 | (6 << 5));

        axi_write(12'h024, to_fix(0.05));
        axi_write(12'h028, to_fix(0.01));
        axi_write(12'h02C, to_fix(0.15));

        axi_write(12'h030, to_fix(0.001));
        axi_write(12'h038, to_fix(0.35));
        axi_write(12'h03C, 32'd1);
        axi_write(12'h040, to_fix(0.00000001));

        axi_write(12'h050, to_fix(0.0));
        axi_write(12'h054, to_fix(0.0));
        axi_write(12'h058, to_fix(0.0));
        axi_write(12'h05C, to_fix(9.91));
        axi_write(12'h060, to_fix(6.73));
        axi_write(12'h064, to_fix(9.91));
        axi_write(12'h068, to_fix(6.73));
        axi_write(12'h06C, to_fix(0.0));

        axi_write(12'h070, to_fix(-0.108565));
        axi_write(12'h074, to_fix(-0.164946));
        axi_write(12'h078, to_fix(-0.152834));
        axi_write(12'h07C, to_fix( 9.460620));
        axi_write(12'h080, to_fix( 6.440140));
        axi_write(12'h084, to_fix(10.089806));
        axi_write(12'h088, to_fix( 6.916139));
        axi_write(12'h08C, to_fix( 0.594736));

        $display("=== img_opt_top %0d frames, window=%0d ===",
                 N_FRAMES, W_MAX);

        for (f = 0; f < N_FRAMES; f = f + 1) begin
            window_size = (f + 1 < W_MAX) ? f + 1 : W_MAX;

            for (i = 0; i < W_MAX; i = i + 1) begin
                idx = f - window_size + 1 + i;

                if (idx >= 0 && idx < N_FRAMES) begin
                    axi_write(12'h100 + (i*2 + 0)*4, vel_x_mem[idx]);
                    axi_write(12'h100 + (i*2 + 1)*4, vel_y_mem[idx]);
                    axi_write(12'h200 + (i*2 + 0)*4, {31'd0, vel_v_mem[idx][0]});
                    axi_write(12'h200 + (i*2 + 1)*4, {31'd0, vel_v_mem[idx][1]});

                    for (a = 0; a < 4; a = a + 1) begin
                        axi_write(12'h300 + (i*4 + a)*4, us_mem[idx][a]);
                        axi_write(12'h500 + (i*4 + a)*4, {31'd0, us_v_mem[idx][a]});
                        if (f == 482 && us_v_mem[idx][a]) begin
                            $display("AXI_US f=%0d idx=%0d i=%0d a=%0d dxy=%0d t_raw=%0d",
                                     f, idx, i, a,
                                     us_mem[idx][a],
                                     us_t_mem[idx][a]);
                        end
                        if (i == 0) begin
                            axi_write(12'h700 + (i*4 + a)*4, dt_default);
                        end else begin
                            axi_write(12'h700 + (i*4 + a)*4,
                                      us_t_mem[idx][a] -
                                      (($signed(f) - $signed(window_size) + $signed(i)) * dt_default));
                        end

                        axi_write(12'h900 + (i*4 + a)*4, uwb_mem[idx][a]);
                        axi_write(12'hB00 + (i*4 + a)*4, {31'd0, uwb_v_mem[idx][a]});
                    end
                end else begin
                    axi_write(12'h100 + (i*2 + 0)*4, 32'sd0);
                    axi_write(12'h100 + (i*2 + 1)*4, 32'sd0);
                    axi_write(12'h200 + (i*2 + 0)*4, 32'd0);
                    axi_write(12'h200 + (i*2 + 1)*4, 32'd0);

                    for (a = 0; a < 4; a = a + 1) begin
                        axi_write(12'h300 + (i*4 + a)*4, 32'sd0);
                        axi_write(12'h500 + (i*4 + a)*4, 32'd0);
                        axi_write(12'h700 + (i*4 + a)*4, 32'sd0);

                        axi_write(12'h900 + (i*4 + a)*4, 32'sd0);
                        axi_write(12'hB00 + (i*4 + a)*4, 32'd0);
                    end
                end
            end

            frame_cyc = 0;
            axi_write(12'h000, 32'd1);

            timeout = 0;
            while (!interrupt && timeout < 2000000) begin
                @(posedge clk);
                frame_cyc = frame_cyc + 1;
                timeout = timeout + 1;
            end

            if (timeout >= 2000000) begin
                $display("FAIL: frame %0d timeout", f);
                errors = errors + 1;
            end else begin
                total_frame_cyc = total_frame_cyc + frame_cyc;
                total_iter_cnt  = total_iter_cnt + uut.u_core.iter_count;
                axi_read(12'h090, ex);
                axi_read(12'h094, ey);

                dx_err = to_flt(ex) - to_flt(gt_x_mem[f]);
                dy_err = to_flt(ey) - to_flt(gt_y_mem[f]);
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
                    large_estx[large_cnt]   = to_flt(ex);
                    large_esty[large_cnt]   = to_flt(ey);
                    large_truex[large_cnt]  = to_flt(gt_x_mem[f]);
                    large_truey[large_cnt]  = to_flt(gt_y_mem[f]);
                    large_cnt = large_cnt + 1;
                end


                if (max_err > 0.10)
                    $display("LARGE frame %0d: win=%0d est_x=%0.4f est_y=%0.4f true_x=%0.4f true_y=%0.4f err=(%0.4f,%0.4f) max=%0.4f",
                             f, window_size,
                             to_flt(ex), to_flt(ey),
                             to_flt(gt_x_mem[f]), to_flt(gt_y_mem[f]),
                             dx_err, dy_err, max_err);

                //打印每一帧
                    $display("frame %0d: win=%0d est=(%0.4f,%0.4f) true=(%0.4f,%0.4f) err=(%0.4f,%0.4f)",
                             f, window_size,
                             to_flt(ex), to_flt(ey),
                             to_flt(gt_x_mem[f]), to_flt(gt_y_mem[f]),
                             dx_err, dy_err);

                prev_x = ex;
                prev_y = ey;
            end
        end

        rms = sqrt_ap(rms / N_FRAMES);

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
        
        if (rms > 1.00) begin
            $display("FAIL: RMS too large");
            errors = errors + 1;
        end

        if (errors == 0)
            $display("PASS: img_opt_top %0d-frame window=%0d test",
                     N_FRAMES, W_MAX);
        else
            $display("FAIL: %0d check(s)", errors);

        #100;
        $finish;
    end

endmodule
