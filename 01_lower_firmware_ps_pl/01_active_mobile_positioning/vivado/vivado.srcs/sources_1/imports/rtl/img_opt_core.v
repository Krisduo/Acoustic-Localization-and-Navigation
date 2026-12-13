// ============================================================================
// img_opt_core.v - 图优化核心算法模块（硬件重构完整版）
// ============================================================================
// 功能：Levenberg-Marquardt 图优化（滑动窗口 + 块三对角 Thomas）
//
// 硬件设计原则：
//   1. 组合逻辑：仅描述数据运算与数据通路
//   2. 时序逻辑：仅做寄存器更新与状态迁移
//   3. 状态机：调度器，不承载计算
//
// 定点格式：
//   位置 / 梯度 / Hessian / dx ：Q16.16
//   中间乘法结果            ：Q32.32
//   乘法结果回 Q16.16       ：右移 16 位
//
// 算法流程：
//   INIT → INIT2 → BUILD → SOLVE_FWD → SOLVE_BWD → UPD → CONV ↔ BUILD → DONE
// ============================================================================

module img_opt_core #(
    parameter W_MAX  = 30,
    parameter N_HIST = 64,
    parameter N_MAX  = 5652

) (
    // ==================== 时钟和复位 ====================
    input  wire        clk,
    input  wire        rst_n,
    input  wire        start,

    // ==================== 初始位置和参数 ====================
    input  wire signed [23:0] initial_x,
    input  wire signed [23:0] initial_y,
    input  wire signed [23:0] dt_default,
    input  wire signed [23:0] n_total,

    // ==================== 优化参数 ====================
    input  wire signed [23:0] lm_lambda,
    input  wire signed [23:0] pivot_eps,
    input  wire signed [23:0] max_step,
    input  wire signed [23:0] stop_step2,

    // ==================== 噪声参数 ====================
    input  wire signed [23:0] v_coeff,
    input  wire signed [23:0] sigma_us,
    input  wire signed [23:0] sigma_uwb,

    // ==================== 窗口和迭代参数 ====================
    input  wire [4:0] window_size,
    input  wire [3:0] max_iter,
    input  wire       use_uwb,
    input wire signed [23:0] inv_dt,

    // ==================== 测量数据（打包） ====================
    input  wire signed [24 * 60-1:0] meas_vel_pack,
    input  wire [59:0] meas_vel_valid_pack,

    input  wire signed [24 * 120-1:0] meas_us_xy_pack,
    input  wire signed [24 * 120-1:0] meas_us_time_pack,
    input  wire [119:0] meas_us_valid_pack,

    input  wire signed [24 * 120-1:0] meas_uwb_xy_pack,
    input  wire [119:0] meas_uwb_valid_pack,

    // ==================== 基站坐标 ====================
    input  wire signed [24 * 8-1:0] bs_us_pack,
    input  wire signed [24 * 8-1:0] bs_uwb_pack,

    // ==================== 输出 ====================
    output reg signed [23:0] est_x,
    output reg signed [23:0] est_y,
    output reg        est_valid,
    output reg        any_solver_fail,
    output reg        converged,
    output reg [7:0]  iter_used,
    output reg [7:0]  iter_count,
    output reg        busy,
    output reg        done
);

    // =========================================================================
    // 一、数据解包（纯组合逻辑）
    // =========================================================================
    wire signed [23:0] mv  [0:59];
    wire               mvv [0:59];

    wire signed [23:0] mux [0:119];
    wire signed [23:0] mut [0:119];
    wire               muv [0:119];

    wire signed [23:0] muw [0:119];
    wire               muwv[0:119];

    wire signed [23:0] bsu [0:7];
    wire signed [23:0] bsuw[0:7];

    genvar g;
    generate
        for (g = 0; g < 60; g = g + 1) begin : UNPACK_VEL
            assign mv[g]  = meas_vel_pack[g*24 +: 24];
            assign mvv[g] = meas_vel_valid_pack[g];
        end

        for (g = 0; g < 120; g = g + 1) begin : UNPACK_US_UWB
            assign mux[g] = meas_us_xy_pack[g*24 +: 24];
            assign mut[g] = meas_us_time_pack[g*24 +: 24];
            assign muv[g] = meas_us_valid_pack[g];
            assign muw[g] = meas_uwb_xy_pack[g*24 +: 24];
            assign muwv[g]= meas_uwb_valid_pack[g];
        end

        for (g = 0; g < 8; g = g + 1) begin : UNPACK_BS
            assign bsu[g]  = bs_us_pack[g*24 +: 24];
            assign bsuw[g] = bs_uwb_pack[g*24 +: 24];
        end
    endgenerate

    // =========================================================================
    // 二、固定参数（Q16.16）
    // =========================================================================
    // wire signed [23:0] inv_dt = 32'd3276800;  // 1/0.02 = 50 Q16 

    //如果 PS 以后可能改 dt，那就不要直接用寄存器算，改成“start 时锁存一次”：
    reg signed [23:0] inv_dt_r;
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n)
            inv_dt_r <= 24'd0;
        else if (start)
            inv_dt_r <= inv_dt;
    end


    wire signed [23:0] inv_vc =
        (v_coeff == 24'sd0) ? 24'd81920 : v_coeff;     // 20
    wire signed [23:0] inv_su =
        (sigma_us == 24'sd0) ? 24'd409600 : sigma_us;   // 100
    wire signed [23:0] inv_sw =
        (sigma_uwb == 24'sd0) ? 24'd27307 : sigma_uwb;  // 6.6667


    // =========================================================================
    // 三、状态定义
    // =========================================================================
    localparam
        S_INIT       = 0,
        S_INIT2      = 1,
        S_BUILD      = 2,
        S_SOLVE_FWD  = 3,
        S_SOLVE_BWD  = 4,
        S_UPD        = 5,
        S_CONV       = 6,
        S_DONE       = 7,
        S_PRE_REQ     = 8,
        S_PRE_RESULT  = 9,
        S_BWD_REQ     = 10,
        S_BWD_RESULT  = 11,
        S_MAXSTEP2    = 12;
    // =========================================================================
    // 四、控制寄存器（时序）
    // =========================================================================
    reg [3:0] st;
    reg [4:0] ph;
    reg [5:0] i;
    reg [3:0] iter;
    reg [4:0] wl;
    reg have_prev;
    reg [4:0] prev_wl;
    
    reg est_vld[0:N_HIST-1];
    reg signed [23:0] est_x_rd, est_y_rd;
    reg               est_x_we, est_y_we;
    reg [5:0]         est_x_waddr, est_y_waddr;
    reg [23:0]        est_x_wdata, est_y_wdata;
    reg [5:0]         est_raddr_a;
    wire [23:0]       est_x_rda, est_y_rda;
    ram_sync_dp #(.WIDTH(24), .DEPTH(N_HIST), .ADDRW(6)) u_est_x (
        .clk(clk),
        .we(est_x_we),
        .waddr(est_x_waddr),
        .wdata(est_x_wdata),
        .raddr_a(est_raddr_a),
        .rdata_a(est_x_rda),
        .raddr_b(6'd0),
        .rdata_b()
    );

    ram_sync_dp #(.WIDTH(24), .DEPTH(N_HIST), .ADDRW(6)) u_est_y (
        .clk(clk),
        .we(est_y_we),
        .waddr(est_y_waddr),
        .wdata(est_y_wdata),
        .raddr_a(est_raddr_a),
        .rdata_a(est_y_rda),
        .raddr_b(6'd0),
        .rdata_b()
    );

    reg [15:0] frame_idx;
    integer m;
    wire [15:0] win_start =
    (frame_idx >= wl) ? frame_idx - wl + 16'd1 : 16'd0;

    reg signed [23:0] prev_est_x;
    reg signed [23:0] prev_est_y;
    // =========================================================================
    // 五、数据存储（时序）
    // =========================================================================
    reg signed [23:0] xw_x_cur, xw_y_cur;
    reg signed [23:0] xw_x_prev, xw_y_prev;
    reg               xw_x_we, xw_y_we;
    reg [5:0]         xw_x_waddr, xw_y_waddr;
    reg [23:0]        xw_x_wdata, xw_y_wdata;
    reg signed [23:0] last_x, last_y;

    wire [23:0] xw_x_rda, xw_y_rda;
    wire [23:0] xw_x_rdb, xw_y_rdb;

    wire [5:0] xw_raddr_a = (st == S_DONE) ? m[5:0] : i[5:0];
    wire [5:0] xw_raddr_b = (st == S_DONE) ? 6'd0 :
                            (i == 0)      ? 6'd0 : (i - 6'd1);

    ram_sync_dp #(.WIDTH(24), .DEPTH(64), .ADDRW(6)) u_xw_x (
        .clk(clk),
        .we(xw_x_we),
        .waddr(xw_x_waddr),
        .wdata(xw_x_wdata),
        .raddr_a(xw_raddr_a),
        .rdata_a(xw_x_rda),
        .raddr_b(xw_raddr_b),
        .rdata_b(xw_x_rdb)
    );

    ram_sync_dp #(.WIDTH(24), .DEPTH(64), .ADDRW(6)) u_xw_y (
        .clk(clk),
        .we(xw_y_we),
        .waddr(xw_y_waddr),
        .wdata(xw_y_wdata),
        .raddr_a(xw_raddr_a),
        .rdata_a(xw_y_rda),
        .raddr_b(xw_raddr_b),
        .rdata_b(xw_y_rdb)
    );
    
    reg signed [23:0] Hii_cur[0:3];
    reg signed [23:0] Hii_prev[0:3];
    reg               Hii_we;
    reg [5:0]         Hii_waddr;
    reg [95:0]       Hii_wdata;
    wire [95:0]      Hii_rda, Hii_rdb;

    wire [5:0] Hii_raddr_a = i[5:0];
    wire [5:0] Hii_raddr_b = (i == 0) ? 6'd0 : (i - 6'd1);

    ram_sync_dp #(.WIDTH(96), .DEPTH(64), .ADDRW(6)) u_Hii (
        .clk(clk),
        .we(Hii_we),
        .waddr(Hii_waddr),
        .wdata(Hii_wdata),
        .raddr_a(Hii_raddr_a),
        .rdata_a(Hii_rda),
        .raddr_b(Hii_raddr_b),
        .rdata_b(Hii_rdb)
    );

    reg signed [23:0] Hup_cur[0:3];
    reg signed [23:0] Hup_prev[0:3];
    reg               Hup_we;
    reg [5:0]         Hup_waddr;
    reg [95:0]       Hup_wdata;
    wire [95:0]      Hup_rda, Hup_rdb;

    wire [5:0] Hup_raddr_a = i[5:0];
    wire [5:0] Hup_raddr_b = (i == 0) ? 6'd0 : (i - 6'd1);

    ram_sync_dp #(.WIDTH(96), .DEPTH(64), .ADDRW(6)) u_Hup (
        .clk(clk),
        .we(Hup_we),
        .waddr(Hup_waddr),
        .wdata(Hup_wdata),
        .raddr_a(Hup_raddr_a),
        .rdata_a(Hup_rda),
        .raddr_b(Hup_raddr_b),
        .rdata_b(Hup_rdb)
    );

    reg signed [23:0] gv_cur[0:1];
    reg signed [23:0] gv_prev[0:1];
    reg               gv_we;
    reg [5:0]         gv_waddr;
    reg [47:0]        gv_wdata;
    wire [47:0]       gv_rda, gv_rdb;

    wire [5:0] gv_raddr_a = i[5:0];
    wire [5:0] gv_raddr_b = (i == 0) ? 6'd0 : (i - 6'd1);

    ram_sync_dp #(.WIDTH(48), .DEPTH(64), .ADDRW(6)) u_gv (
        .clk(clk),
        .we(gv_we),
        .waddr(gv_waddr),
        .wdata(gv_wdata),
        .raddr_a(gv_raddr_a),
        .rdata_a(gv_rda),
        .raddr_b(gv_raddr_b),
        .rdata_b(gv_rdb)
    );

    reg signed [23:0] dx_cur[0:1];
    reg signed [23:0] dx_next[0:1];
    reg               dx_we;
    reg [5:0]         dx_waddr;
    reg [47:0]        dx_wdata;
    wire [47:0]       dx_rda, dx_rdb;

    wire [5:0] dx_raddr_a = i[5:0];
    wire [5:0] dx_raddr_b = (i == W_MAX - 1) ? i[5:0] : (i + 6'd1);

    ram_sync_dp #(.WIDTH(48), .DEPTH(64), .ADDRW(6)) u_dx (
        .clk(clk),
        .we(dx_we),
        .waddr(dx_waddr),
        .wdata(dx_wdata),
        .raddr_a(dx_raddr_a),
        .rdata_a(dx_rda),
        .raddr_b(dx_raddr_b),
        .rdata_b(dx_rdb)
    );


    reg signed [23:0] Cp_cur[0:3];
    reg signed [23:0] Cp_prev[0:3];
    reg signed [23:0] Cp_col0;
    reg signed [23:0] Cp_col2;
    reg               Cp_we;
    reg [5:0]         Cp_waddr;
    reg [95:0]       Cp_wdata;
    wire [95:0]      Cp_rda, Cp_rdb;

    wire [5:0] Cp_raddr_a = i[5:0];
    wire [5:0] Cp_raddr_b = (i == 0) ? 6'd0 : (i - 6'd1);

    ram_sync_dp #(.WIDTH(96), .DEPTH(64), .ADDRW(6)) u_Cp (
        .clk(clk),
        .we(Cp_we),
        .waddr(Cp_waddr),
        .wdata(Cp_wdata),
        .raddr_a(Cp_raddr_a),
        .rdata_a(Cp_rda),
        .raddr_b(Cp_raddr_b),
        .rdata_b(Cp_rdb)
    );

    reg signed [23:0] Dp_cur[0:1];
    reg signed [23:0] Dp_prev[0:1];
    reg               Dp_we;
    reg [5:0]         Dp_waddr;
    reg [47:0]        Dp_wdata;
    wire [47:0]       Dp_rda, Dp_rdb;

    wire [5:0] Dp_raddr_a = i[5:0];
    wire [5:0] Dp_raddr_b = (i == 0) ? 6'd0 : (i - 6'd1);

    ram_sync_dp #(.WIDTH(48), .DEPTH(64), .ADDRW(6)) u_Dp (
        .clk(clk),
        .we(Dp_we),
        .waddr(Dp_waddr),
        .wdata(Dp_wdata),
        .raddr_a(Dp_raddr_a),
        .rdata_a(Dp_rda),
        .raddr_b(Dp_raddr_b),
        .rdata_b(Dp_rdb)
    );
    reg signed [23:0] max_step2_r;
    reg signed [23:0] t1_r;
    reg signed [23:0] t4_r;
    reg signed [23:0] last_step2;
    reg signed [23:0] sx_r, sy_r;


    reg mul_vld;
    reg signed [23:0] mul_a;
    reg signed [23:0] mul_b;
    wire mul_vld_o;
    wire signed [23:0] mul_y;
    wire signed [47:0] mul_full;
    q16_mul_pipe u_qmul (
        .clk(clk),
        .rst_n(rst_n),
        .valid_in(mul_vld),
        .a(mul_a),
        .b(mul_b),
        .valid_out(mul_vld_o),
        .y(mul_y),
        .full_prod(mul_full)
    );

    //增加乘法器实例和控制信号
    reg [3:0] pre_issue;
    reg [3:0] pre_consume;
    reg [2:0] bwd_issue;
    reg [1:0] bwd_consume;

    reg signed [23:0] pre_tmp;
    reg signed [23:0] L_Cp_00_r;
    reg signed [23:0] L_Cp_01_r;
    reg signed [23:0] L_Cp_10_r;
    reg signed [23:0] L_Cp_11_r;
    reg signed [23:0] L_Dp_0_r;
    reg signed [23:0] L_Dp_1_r;

    reg signed [23:0] A11_r, A12_r, A21_r, A22_r;
    reg signed [23:0] b1_r, b2_r;

    reg signed [23:0] Cp_dx_0_r, Cp_dx_1_r;


    //增加乘法器输入选择逻辑
    reg signed [23:0] pre_a_issue;
    reg signed [23:0] pre_b_issue;
    reg signed [23:0] bwd_a_issue;
    reg signed [23:0] bwd_b_issue;

    always @(*) begin
        case (pre_issue)
            4'd0:  begin pre_a_issue = Hup_prev[0]; pre_b_issue = Cp_prev[0]; end
            4'd1:  begin pre_a_issue = Hup_prev[2]; pre_b_issue = Cp_prev[2]; end
            4'd2:  begin pre_a_issue = Hup_prev[0]; pre_b_issue = Cp_prev[1]; end
            4'd3:  begin pre_a_issue = Hup_prev[2]; pre_b_issue = Cp_prev[3]; end
            4'd4:  begin pre_a_issue = Hup_prev[1]; pre_b_issue = Cp_prev[0]; end
            4'd5:  begin pre_a_issue = Hup_prev[3]; pre_b_issue = Cp_prev[2]; end
            4'd6:  begin pre_a_issue = Hup_prev[1]; pre_b_issue = Cp_prev[1]; end
            4'd7:  begin pre_a_issue = Hup_prev[3]; pre_b_issue = Cp_prev[3]; end
            4'd8:  begin pre_a_issue = Hup_prev[0]; pre_b_issue = Dp_prev[0]; end
            4'd9:  begin pre_a_issue = Hup_prev[2]; pre_b_issue = Dp_prev[1]; end
            4'd10: begin pre_a_issue = Hup_prev[1]; pre_b_issue = Dp_prev[0]; end
            default: begin pre_a_issue = Hup_prev[3]; pre_b_issue = Dp_prev[1]; end
        endcase
    end

    always @(*) begin
        case (bwd_issue)
            2'd0: begin bwd_a_issue = Cp_cur[0]; bwd_b_issue = dx_next[0]; end
            2'd1: begin bwd_a_issue = Cp_cur[1]; bwd_b_issue = dx_next[1]; end
            2'd2: begin bwd_a_issue = Cp_cur[2]; bwd_b_issue = dx_next[0]; end
            default: begin bwd_a_issue = Cp_cur[3]; bwd_b_issue = dx_next[1]; end
        endcase
    end




        // US 绝对时间戳 -> 相对上一节点时间差。
        // i == 0 时暂时给 0.01，保持 lam=1；i > 0 时按真实时间戳做差。
        wire signed [23:0] us_t_rel0 =
            (i == 0) ? dt_default : mut[i*4 + 0];

        wire signed [23:0] us_t_rel1 =
            (i == 0) ? dt_default : mut[i*4 + 1];

        wire signed [23:0] us_t_rel2 =
            (i == 0) ? dt_default : mut[i*4 + 2];

        wire signed [23:0] us_t_rel3 =
            (i == 0) ? dt_default : mut[i*4 + 3];


    // =========================================================================
    // 六、组合逻辑：Hessian Builder 接口
    // =========================================================================
    reg  hb_start;
    wire hb_done;
    wire signed [23:0] hh11_i, hh12_i, hh21_i, hh22_i;
    wire signed [23:0] hg1_i, hg2_i;
    wire signed [23:0] hh11_im1, hh12_im1, hh21_im1, hh22_im1;
    wire signed [23:0] hg1_im1, hg2_im1;
    wire signed [23:0] hhu11, hhu12, hhu21, hhu22;

    hessian_builder #(
        .WIN_LEN(W_MAX)
    )u_hb (
        .clk(clk), .rst_n(rst_n),
        .start(hb_start),
        .node_i(i[4:0]),
        
        .x_i(xw_x_cur), .y_i(xw_y_cur),
        .x_im1(i == 0 ? prev_est_x : xw_x_prev),
        .y_im1(i == 0 ? prev_est_y : xw_y_prev),
        .vx(mv[i*2]), .vy(mv[i*2+1]),
        .vvx(mvv[i*2]), .vvy(mvv[i*2+1]),
        .us0(mux[i*4]), .us1(mux[i*4+1]), .us2(mux[i*4+2]), .us3(mux[i*4+3]),
        .ut0(us_t_rel0),
        .ut1(us_t_rel1),
        .ut2(us_t_rel2),
        .ut3(us_t_rel3),
        .uv0(muv[i*4]), .uv1(muv[i*4+1]), .uv2(muv[i*4+2]), .uv3(muv[i*4+3]),
        .uw0(muw[i*4]), .uw1(muw[i*4+1]), .uw2(muw[i*4+2]), .uw3(muw[i*4+3]),
        .uwv0(muwv[i*4]), .uwv1(muwv[i*4+1]), .uwv2(muwv[i*4+2]), .uwv3(muwv[i*4+3]),
        .bsux0(bsu[0]), .bsux1(bsu[2]), .bsux2(bsu[4]), .bsux3(bsu[6]),
        .bsuy0(bsu[1]), .bsuy1(bsu[3]), .bsuy2(bsu[5]), .bsuy3(bsu[7]),
        .bswx0(bsuw[0]), .bswx1(bsuw[2]), .bswx2(bsuw[4]), .bswx3(bsuw[6]),
        .bswy0(bsuw[1]), .bswy1(bsuw[3]), .bswy2(bsuw[5]), .bswy3(bsuw[7]),
        .inv_dt_q16(inv_dt_r), .inv_var_v_q16(inv_vc),
        .inv_var_us_q16(inv_su), .inv_var_uwb_q16(inv_sw),
        .lm_lambda_q16(lm_lambda),
        .use_uwb(use_uwb),
        .done(hb_done),
        .H_ii_11(hh11_i),
        .H_ii_12(hh12_i),
        .H_ii_21(hh21_i),
        .H_ii_22(hh22_i),
        .g_i_x(hg1_i),
        .g_i_y(hg2_i),
        .H_im1_11(hh11_im1),
        .H_im1_12(hh12_im1),
        .H_im1_21(hh21_im1),
        .H_im1_22(hh22_im1),
        .g_im1_x(hg1_im1),
        .g_im1_y(hg2_im1),
        .Hu_11(hhu11),
        .Hu_12(hhu12),
        .Hu_21(hhu21),
        .Hu_22(hhu22)
    );

    // =========================================================================
    // 七、组合逻辑：2x2 求解器接口
    // =========================================================================
    reg  signed [23:0] sa11, sa12, sa21, sa22;
    reg  signed [23:0] sb1, sb2;
    reg  signed [23:0] s_eps;
    reg                sv_start;

    wire sv;
    wire solver_ok;
    wire signed [23:0] sv1, sv2;

    solve2x2_vec u_solver (
        .clk(clk), .rst_n(rst_n),
        .valid_in(sv_start),
        .a11(sa11), .a12(sa12), .a21(sa21), .a22(sa22),
        .b1(sb1), .b2(sb2),
        .pivot_eps(s_eps),
        .valid_out(sv),
        .ok(solver_ok),
        .x1(sv1), .x2(sv2)
    );

    // =========================================================================
    // 八、组合逻辑：平方根模块接口
    // =========================================================================
    reg  signed [23:0] sq_i;
    reg                sq_vld;
    wire               sq_v;
    wire signed [23:0] sq_o;
    //增加窗口前一个节点的保存寄存器
    reg signed [23:0] prev_x0;
    reg signed [23:0] prev_y0;
    sqrt_newton u_sqrt (
        .clk(clk), .rst_n(rst_n),
        .valid_in(sq_vld),
        .x_in(sq_i),
        .valid_out(sq_v),
        .sqrt_out(sq_o)
    );

    // =========================================================================
    // 九、组合逻辑：Thomas 前向消元（核心数据通路）
    // =========================================================================
    // =========================================================================
    // 十二、时序逻辑：主状态机（仅调度 + 寄存）
    // =========================================================================
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            st <= S_INIT;
            busy <= 0;
            done <= 0;
            est_valid <= 0;
            any_solver_fail <= 0;
            converged <= 0;
            iter_used <= 0;
            iter_count <= 0;
            hb_start <= 0;
            sv_start <= 0;
            sq_vld <= 0;
            i <= 0;
            iter <= 0;
            ph <= 0;
            wl <= 0;
            last_step2 <= 0;
            have_prev <= 0;
            prev_wl <= 0;
            max_step2_r <= 0;
            t1_r <= 0;
            t4_r <= 0;
            mul_vld <= 0;
            mul_a <= 0;
            mul_b <= 0;
            pre_issue <= 0;
            pre_consume <= 0;
            bwd_issue <= 0;
            bwd_consume <= 0;
            L_Cp_00_r <= 0; L_Cp_01_r <= 0;
            L_Cp_10_r <= 0; L_Cp_11_r <= 0;
            L_Dp_0_r <= 0; L_Dp_1_r <= 0;
            A11_r <= 0; A12_r <= 0; A21_r <= 0; A22_r <= 0;
            b1_r <= 0; b2_r <= 0;
            Cp_dx_0_r <= 0; Cp_dx_1_r <= 0;
            prev_x0 <= 0;
            prev_y0 <= 0;
            frame_idx <= 0;
            est_x_we <= 0;
            est_y_we <= 0;
            est_x_waddr <= 0;
            est_y_waddr <= 0;
            est_x_wdata <= 0;
            est_y_wdata <= 0;
            est_x_rd <= 0;
            est_y_rd <= 0;
            est_raddr_a <= 0;
            prev_est_x <= 0;
            prev_est_y <= 0;
            xw_x_cur <= 0;
            xw_y_cur <= 0;
            xw_x_prev <= 0;
            xw_y_prev <= 0;
            xw_x_we <= 0;
            xw_y_we <= 0;
            xw_x_waddr <= 0;
            xw_y_waddr <= 0;
            xw_x_wdata <= 0;
            xw_y_wdata <= 0;
            last_x <= 0;
            last_y <= 0;
            Hii_cur[0] <= 0; Hii_cur[1] <= 0;
            Hii_cur[2] <= 0; Hii_cur[3] <= 0;
            Hii_prev[0] <= 0; Hii_prev[1] <= 0;
            Hii_prev[2] <= 0; Hii_prev[3] <= 0;
            Hii_we <= 0;
            Hii_waddr <= 0;
            Hii_wdata <= 0;
            Hup_cur[0] <= 0; Hup_cur[1] <= 0;
            Hup_cur[2] <= 0; Hup_cur[3] <= 0;
            Hup_prev[0] <= 0; Hup_prev[1] <= 0;
            Hup_prev[2] <= 0; Hup_prev[3] <= 0;
            Hup_we <= 0;
            Hup_waddr <= 0;
            Hup_wdata <= 0;
            gv_cur[0] <= 0; gv_cur[1] <= 0;
            gv_prev[0] <= 0; gv_prev[1] <= 0;
            gv_we <= 0;
            gv_waddr <= 0;
            gv_wdata <= 0;
            dx_cur[0] <= 0; dx_cur[1] <= 0;
            dx_next[0] <= 0; dx_next[1] <= 0;
            dx_we <= 0;
            dx_waddr <= 0;
            dx_wdata <= 0;
            Cp_cur[0] <= 0; Cp_cur[1] <= 0;
            Cp_cur[2] <= 0; Cp_cur[3] <= 0;
            Cp_prev[0] <= 0; Cp_prev[1] <= 0;
            Cp_prev[2] <= 0; Cp_prev[3] <= 0;
            Cp_we <= 0;
            Cp_waddr <= 0;
            Cp_wdata <= 0;

            Dp_cur[0] <= 0; Dp_cur[1] <= 0;
            Dp_prev[0] <= 0; Dp_prev[1] <= 0;
            Dp_we <= 0;
            Dp_waddr <= 0;
            Dp_wdata <= 0;
            Cp_col0 <= 0;
            Cp_col2 <= 0;
            for (m = 0; m < N_HIST; m = m + 1)
                est_vld[m] <= 1'b0;
            end else begin
            // ---------- 默认清单拍脉冲 ----------
            dx_we <= 0;

            dx_cur[0] <= dx_rda[23:0];
            dx_cur[1] <= dx_rda[47:24];

            dx_next[0] <= dx_rdb[23:0];
            dx_next[1] <= dx_rdb[47:24];
            gv_we <= 0;

            gv_cur[0] <= gv_rda[23:0];
            gv_cur[1] <= gv_rda[47:24];

            gv_prev[0] <= gv_rdb[23:0];
            gv_prev[1] <= gv_rdb[47:24];

            Hii_we <= 0;

            Hii_cur[0] <= Hii_rda[23:0];
            Hii_cur[1] <= Hii_rda[47:24];
            Hii_cur[2] <= Hii_rda[71:48];
            Hii_cur[3] <= Hii_rda[95:72];

            Hii_prev[0] <= Hii_rdb[23:0];
            Hii_prev[1] <= Hii_rdb[47:24];
            Hii_prev[2] <= Hii_rdb[71:48];
            Hii_prev[3] <= Hii_rdb[95:72];
            hb_start <= 0;
            sv_start <= 0;
            sq_vld <= 0;
            est_x_we <= 0;
            est_y_we <= 0;
            xw_x_we <= 0;
            xw_y_we <= 0;
            xw_x_cur <= xw_x_rda;
            xw_y_cur <= xw_y_rda;
            xw_x_prev <= xw_x_rdb;
            xw_y_prev <= xw_y_rdb;

            Hup_we <= 0;

            Hup_cur[0] <= Hup_rda[23:0];
            Hup_cur[1] <= Hup_rda[47:24];
            Hup_cur[2] <= Hup_rda[71:48];
            Hup_cur[3] <= Hup_rda[95:72];

            Hup_prev[0] <= Hup_rdb[23:0];
            Hup_prev[1] <= Hup_rdb[47:24];
            Hup_prev[2] <= Hup_rdb[71:48];
            Hup_prev[3] <= Hup_rdb[95:72];
            Cp_we <= 0;

            Cp_cur[0] <= Cp_rda[23:0];
            Cp_cur[1] <= Cp_rda[47:24];
            Cp_cur[2] <= Cp_rda[71:48];
            Cp_cur[3] <= Cp_rda[95:72];

            Cp_prev[0] <= Cp_rdb[23:0];
            Cp_prev[1] <= Cp_rdb[47:24];
            Cp_prev[2] <= Cp_rdb[71:48];
            Cp_prev[3] <= Cp_rdb[95:72];

            Dp_we <= 0;

            Dp_cur[0] <= Dp_rda[23:0];
            Dp_cur[1] <= Dp_rda[47:24];

            Dp_prev[0] <= Dp_rdb[23:0];
            Dp_prev[1] <= Dp_rdb[47:24];
            if (busy && sv && !solver_ok)
                any_solver_fail <= 1;
            case (st)
                // ==================== INIT ====================
                S_INIT: begin
                    done <= 0;
                    if (start) begin
                        est_valid <= 0;
                        any_solver_fail <= 0;
                        converged <= 0;
                        iter_used <= 0;
                        iter_count <= 0;
                        wl <= (window_size > W_MAX) ? W_MAX : window_size;
                        busy <= 1;
                        i <= 0;
                        iter <= 0;
                        last_step2 <= 0;
                        ph <= 0;
                        mul_a <= max_step;
                        mul_b <= max_step;
                        mul_vld <= 1;
                        st <= S_MAXSTEP2;
                    end
                end

                S_MAXSTEP2: begin
                    mul_vld <= 0;
                    if (mul_vld_o) begin
                        max_step2_r <= mul_y;

                        if (wl != prev_wl) begin
                            have_prev <= 0;
                        end

                        st <= S_INIT2;
                    end
                end

            
                // ==================== INIT2 ====================
                S_INIT2: begin
                    if (ph == 0) begin
                        if (win_start > 16'd0) begin
                            est_raddr_a <= (win_start - 16'd1) & (N_HIST - 1);
                            ph <= 1;
                        end else begin
                            prev_est_x <= initial_x;
                            prev_est_y <= initial_y;
                            ph <= 3;
                        end
                    end
                    else if (ph == 1) begin
                        ph <= 2;
                    end
                    else if (ph == 2) begin
                        prev_est_x <= est_x_rda;
                        prev_est_y <= est_y_rda;
                        ph <= 3;
                    end
                    else if (ph == 3) begin
                        if (i < wl) begin
                            if (est_vld[(win_start + i) & (N_HIST - 1)] &&  ((win_start + i) != frame_idx)) begin
                                est_raddr_a <= (win_start + i) & (N_HIST - 1);
                                ph <= 4;
                            end
                            else if (i == 0) begin
                                xw_x_we <= 1;
                                xw_y_we <= 1;
                                xw_x_waddr <= i[5:0];
                                xw_y_waddr <= i[5:0];
                                xw_x_wdata <= initial_x;
                                xw_y_wdata <= initial_y;
                                xw_x_cur <= initial_x;
                                xw_y_cur <= initial_y;
                                i <= i + 1;
                            end
                            else begin
                                ph <= 7;
                            end
                        end
                        else begin
                            i <= 0;
                            ph <= 0;
                            st <= S_BUILD;
                        end
                    end
                    else if (ph == 4) begin
                        ph <= 5;
                    end
                    else if (ph == 5) begin
                        est_x_rd <= est_x_rda;
                        est_y_rd <= est_y_rda;
                        ph <= 6;
                    end
                    else if (ph == 6) begin
                        xw_x_we <= 1;
                        xw_y_we <= 1;
                        xw_x_waddr <= i[5:0];
                        xw_y_waddr <= i[5:0];
                        xw_x_wdata <= est_x_rd;
                        xw_y_wdata <= est_y_rd;
                        xw_x_cur <= est_x_rd;
                        xw_y_cur <= est_y_rd;
                        i <= i + 1;
                        ph <= 3;
                    end
                    else begin
                        case (ph)
                            7: begin
                                ph <= 8;
                            end

                            8: begin
                                xw_x_prev <= xw_x_rdb;
                                xw_y_prev <= xw_y_rdb;
                                ph <= 10;
                            end
                            10: begin
                                mul_a <= mv[i*2 + 0];
                                mul_b <= dt_default;
                                mul_vld <= 1;
                                ph <= 11;
                            end
                            11: begin
                                mul_a <= mv[i*2 + 1];
                                mul_b <= dt_default;
                                mul_vld <= 1;
                                ph <= 12;
                            end
                            12: begin
                                mul_vld <= 0;
                                if (mul_vld_o) begin
                                    pre_tmp <= mul_y;
                                    ph <= 13;
                                end
                            end
                            13: if (mul_vld_o) begin
                                xw_x_we <= 1;
                                xw_y_we <= 1;
                                xw_x_waddr <= i[5:0];
                                xw_y_waddr <= i[5:0];
                                xw_x_wdata <= xw_x_prev + pre_tmp;
                                xw_y_wdata <= xw_y_prev + mul_y;
                                xw_x_cur <= xw_x_prev + pre_tmp;
                                xw_y_cur <= xw_y_prev + mul_y;
                                i <= i + 1;
                                ph <= 3;
                            end
                        endcase
                    end
                end
                // ==================== BUILD ====================
                // ==================== BUILD ====================
                S_BUILD: begin
                    case (ph)
                        0: begin
                            Hii_we <= 1;
                            Hii_waddr <= i[5:0];
                            Hii_wdata <= 96'd0;
                            gv_we <= 1;
                            gv_waddr <= i[5:0];
                            gv_wdata <= 48'd0;
                            if (i > 0) begin
                                Hup_we <= 1;
                                Hup_waddr <= (i - 6'd1);
                                Hup_wdata <= 96'd0;
                            end
                            ph <= 1;
                        end
                        1: begin
                            ph <= 2;
                        end
                        2: begin
                            hb_start <= 1;
                            ph <= 3;
                        end
                        3: begin
                            hb_start <= 0;
                            ph <= 4;
                        end
                        4: if (hb_done) begin
                            gv_we <= 1;
                            gv_waddr <= i[5:0];
                            gv_wdata <= {gv_cur[1] + hg2_i,
                                         gv_cur[0] + hg1_i};

                            if (i > 0) begin
                                Hup_we <= 1;
                                Hup_waddr <= (i - 6'd1);
                                Hup_wdata <= {
                                    Hup_prev[3] + hhu22,
                                    Hup_prev[2] + hhu21,
                                    Hup_prev[1] + hhu12,
                                    Hup_prev[0] + hhu11
                                };
                            end

                            Hii_we <= 1;
                            Hii_waddr <= i[5:0];
                            Hii_wdata <= {
                                Hii_cur[3] + hh22_i,
                                Hii_cur[2] + hh21_i,
                                Hii_cur[1] + hh12_i,
                                Hii_cur[0] + hh11_i
                            };
                            ph <= 5;
                        end
                        5: begin
                            if (i > 0) begin
                                gv_we <= 1;
                                gv_waddr <= (i - 6'd1);
                                gv_wdata <= {gv_prev[1] + hg2_im1,
                                             gv_prev[0] + hg1_im1};

                                Hii_we <= 1;
                                Hii_waddr <= (i - 6'd1);
                                Hii_wdata <= {
                                    Hii_prev[3] + hh22_im1,
                                    Hii_prev[2] + hh21_im1,
                                    Hii_prev[1] + hh12_im1,
                                    Hii_prev[0] + hh11_im1
                                };
                            end
                            ph <= 6;
                        end
                        6: begin
                            if (i + 1 == wl) begin
                                i <= 0;
                                s_eps <= pivot_eps;
                                pre_issue   <= 0;
                                pre_consume <= 0;
                                ph <= 0;
                                st <= S_PRE_REQ;
                            end else begin
                                i <= i + 1;
                                ph <= 0;
                            end
                        end
                    endcase
                end

                S_PRE_REQ: begin
                    if (i == 0) begin
                        if (ph == 0) begin
                            ph <= 1;
                        end else if (ph == 1) begin
                            ph <= 2;
                        end else begin
                            A11_r <= Hii_cur[0];
                            A12_r <= Hii_cur[1];
                            A21_r <= Hii_cur[2];
                            A22_r <= Hii_cur[3];
                            b1_r  <= -gv_cur[0];
                            b2_r  <= -gv_cur[1];
                            ph <= 0;
                            st <= S_SOLVE_FWD;
                        end
                    end
                    else if (ph == 0) begin
                        ph <= 1;
                    end
                    else if (ph == 1) begin
                        ph <= 2;
                    end
                    else if (ph == 2) begin
                        ph <= 3;
                    end
                    else if (ph == 3) begin
                        if (mul_vld_o) begin
                            case (pre_consume)
                                4'd0, 4'd2, 4'd4, 4'd6, 4'd8, 4'd10:
                                    pre_tmp <= mul_y;
                                4'd1:  L_Cp_00_r <= pre_tmp + mul_y;
                                4'd3:  L_Cp_01_r <= pre_tmp + mul_y;
                                4'd5:  L_Cp_10_r <= pre_tmp + mul_y;
                                4'd7:  L_Cp_11_r <= pre_tmp + mul_y;
                                4'd9:  L_Dp_0_r <= pre_tmp + mul_y;
                                default: begin
                                    L_Dp_1_r <= pre_tmp + mul_y;

                                    A11_r <= Hii_cur[0] - L_Cp_00_r;
                                    A12_r <= Hii_cur[1] - L_Cp_01_r;
                                    A21_r <= Hii_cur[2] - L_Cp_10_r;
                                    A22_r <= Hii_cur[3] - L_Cp_11_r;
                                    b1_r  <= -gv_cur[0] - L_Dp_0_r;
                                    b2_r  <= -gv_cur[1] - (pre_tmp + mul_y);

                                    mul_vld <= 0;
                                    ph <= 0;
                                    st <= S_SOLVE_FWD;
                                end
                            endcase

                            if (pre_consume != 4'd11)
                                pre_consume <= pre_consume + 1'b1;
                        end

                        if (pre_issue < 4'd12) begin
                            mul_a   <= pre_a_issue;
                            mul_b   <= pre_b_issue;
                            mul_vld <= 1;
                            pre_issue <= pre_issue + 1'b1;
                        end
                    end
                end

                // ==================== SOLVE_FWD ====================
                S_SOLVE_FWD: begin
                    case (ph)
                        0: begin
                            sa11 <= A11_r;
                            sa12 <= A12_r;
                            sa21 <= A21_r;
                            sa22 <= A22_r;
                            sb1  <= b1_r;
                            sb2  <= b2_r;
                            sv_start <= 1;
                            ph <= 1;
                        end
                        1: begin
                            sv_start <= 0;
                            ph <= 2;
                        end
                        2: if (sv) begin
                            Dp_we <= 1;
                            Dp_waddr <= i[5:0];
                            Dp_wdata <= {sv2, sv1};

                            if (i != wl-1) begin
                                sa11 <= A11_r;
                                sa12 <= A12_r;
                                sa21 <= A21_r;
                                sa22 <= A22_r;
                                sb1 <= Hup_cur[0];
                                sb2 <= Hup_cur[2];
                                sv_start <= 1;
                                ph <= 3;
                            end else begin
                                dx_we <= 1;
                                dx_waddr <= i[5:0];
                                dx_wdata <= {sv2, sv1};

                                if (i == 0) begin
                                    i <= 0;
                                    ph <= 24;
                                    st <= S_UPD;
                                end else begin
                                    i <= i - 1;
                                    bwd_issue   <= 0;
                                    bwd_consume <= 0;
                                    ph <= 0;
                                    st <= S_BWD_REQ;
                                end
                            end
                        end
                        3: begin
                            sv_start <= 0;
                            ph <= 4;
                        end
                        4: if (sv) begin
                            Cp_col0 <= sv1;
                            Cp_col2 <= sv2;
                            sb1 <= Hup_cur[1];
                            sb2 <= Hup_cur[3];
                            sv_start <= 1;
                            ph <= 5;
                        end
                        5: begin
                            sv_start <= 0;
                            ph <= 6;
                        end
                        6: if (sv) begin
                            Cp_cur[1] <= sv1;
                            Cp_cur[3] <= sv2;
                            Cp_we <= 1;
                            Cp_waddr <= i[5:0];
                            Cp_wdata <= {sv2, Cp_col2, sv1, Cp_col0};
                            i <= i + 1;
                            ph <= 0;
                            pre_issue   <= 0;
                            pre_consume <= 0;
                            st <= S_PRE_REQ;
                        end
                    endcase
                end

                 // ==================== SOLVE_BWD ====================
                S_SOLVE_BWD: begin
                    bwd_issue   <= 0;
                    bwd_consume <= 0;
                    ph <= 0;
                    st <= S_BWD_REQ;
                end

                S_BWD_REQ: begin
                    if (ph == 0) begin
                        ph <= 1;
                    end
                    else if (ph == 1) begin
                        ph <= 2;
                    end
                    else if (ph == 2) begin
                        ph <= 3;
                    end
                    else begin
                        // 原来的 i > 0 逻辑
                        if (mul_vld_o) begin
                            case (bwd_consume)
                                2'd0, 2'd2:
                                    pre_tmp <= mul_y;
                                2'd1:
                                    Cp_dx_0_r <= pre_tmp + mul_y;
                                default: begin
                                    Cp_dx_1_r <= pre_tmp + mul_y;

                                    dx_we <= 1;
                                    dx_waddr <= i[5:0];
                                    dx_wdata <= {Dp_cur[1] - (pre_tmp + mul_y),
                                                 Dp_cur[0] - Cp_dx_0_r};
                                    bwd_issue   <= 0;
                                    bwd_consume <= 0;
                                    ph <= 0;

                                    if (i == 0) begin
                                        st <= S_UPD;
                                        ph <= 24;
                                    end else begin
                                        i <= i - 1;
                                        ph <= 0;
                                    end
                                end
                            endcase

                            if (bwd_consume != 2'd3)
                                bwd_consume <= bwd_consume + 1'b1;
                        end

                        if (bwd_issue < 3'd4) begin
                            mul_a   <= bwd_a_issue;
                            mul_b   <= bwd_b_issue;
                            mul_vld <= 1;
                            bwd_issue <= bwd_issue + 1'b1;
                        end else if (bwd_consume != 2'd3) begin
                            mul_vld <= 0;
                        end
                    end
                end

                // ==================== UPD ====================
                S_UPD: begin
                    if (i < wl) begin
                        case (ph)
                            0: begin
                                sx_r <= (dx_cur[0] >  max_step) ?  max_step :
                                        (dx_cur[0] < -max_step) ? -max_step :
                                                                   dx_cur[0];

                                sy_r <= (dx_cur[1] >  max_step) ?  max_step :
                                        (dx_cur[1] < -max_step) ? -max_step :
                                                                   dx_cur[1];
                                ph <= 1;
                            end
                            1: begin
                                mul_a <= sx_r;
                                mul_b <= sx_r;
                                mul_vld <= 1;
                                ph <= 2;
                            end
                            2: begin
                                mul_a <= sy_r;
                                mul_b <= sy_r;
                                mul_vld <= 1;
                                ph <= 3;
                            end
                            3: begin
                                mul_vld <= 0;
                                if (mul_vld_o) begin
                                    pre_tmp <= mul_y;
                                    ph <= 4;
                                end
                            end
                            4: if (mul_vld_o) begin
                                if ((pre_tmp + mul_y) > max_step2_r) begin
                                    sq_i <= pre_tmp + mul_y;
                                    sq_vld <= 1;
                                    ph <= 5;
                                end else begin
                                    xw_x_we <= 1;
                                    xw_y_we <= 1;
                                    xw_x_waddr <= i[5:0];
                                    xw_y_waddr <= i[5:0];
                                    xw_x_wdata <= xw_x_cur + sx_r;
                                    xw_y_wdata <= xw_y_cur + sy_r;
                                    xw_x_cur <= xw_x_cur + sx_r;
                                    xw_y_cur <= xw_y_cur + sy_r;
                                    if ((pre_tmp + mul_y) > last_step2)
                                        last_step2 <= pre_tmp + mul_y;
                                    i <= i + 1;
                                    ph <= 23;
                                end
                            end
                            5: begin
                                sq_vld <= 0;
                                ph <= 6;
                            end
                            6: if (sq_v) begin
                                if (sq_o[23])      t4_r <= 24'sd1;
                                else if (sq_o[22]) t4_r <= 24'sd2;
                                else if (sq_o[21]) t4_r <= 24'sd4;
                                else if (sq_o[20]) t4_r <= 24'sd8;
                                else if (sq_o[19]) t4_r <= 24'sd16;
                                else if (sq_o[18]) t4_r <= 24'sd32;
                                else if (sq_o[17]) t4_r <= 24'sd64;
                                else if (sq_o[16]) t4_r <= 24'sd128;
                                else if (sq_o[15]) t4_r <= 24'sd256;
                                else if (sq_o[14]) t4_r <= 24'sd512;
                                else if (sq_o[13]) t4_r <= 24'sd1024;
                                else if (sq_o[12]) t4_r <= 24'sd2048;
                                else if (sq_o[11]) t4_r <= 24'sd4096;
                                else if (sq_o[10]) t4_r <= 24'sd8192;
                                else if (sq_o[9])  t4_r <= 24'sd16384;
                                else if (sq_o[8])  t4_r <= 24'sd32768;
                                else               t4_r <= 24'sd65536;
                                ph <= 7;
                            end
                            7: begin
                                mul_a <= sq_o;
                                mul_b <= t4_r;
                                mul_vld <= 1;
                                ph <= 8;
                            end
                            8: begin
                                mul_vld <= 0;
                                ph <= 9;
                            end
                            9: if (mul_vld_o) begin
                                mul_a <= t4_r;
                                mul_b <= $signed(24'h002000) - mul_y;
                                mul_vld <= 1;
                                ph <= 10;
                            end
                            10: begin
                                mul_vld <= 0;
                                ph <= 11;
                            end
                            11: if (mul_vld_o) begin
                                t4_r <= mul_y;
                                mul_a <= sq_o;
                                mul_b <= mul_y;
                                mul_vld <= 1;
                                ph <= 12;
                            end
                            12: begin
                                mul_vld <= 0;
                                ph <= 13;
                            end
                            13: if (mul_vld_o) begin
                                mul_a <= t4_r;
                                mul_b <= $signed(24'h002000) - mul_y;
                                mul_vld <= 1;
                                ph <= 14;
                            end
                            14: begin
                                mul_vld <= 0;
                                ph <= 15;
                            end
                            15: if (mul_vld_o) begin
                                t4_r <= mul_y;
                                ph <= 16;
                            end
                            16: begin
                                mul_a <= max_step;
                                mul_b <= t4_r;
                                mul_vld <= 1;
                                ph <= 17;
                            end
                            17: begin
                                mul_vld <= 0;
                                ph <= 18;
                            end
                            18: if (mul_vld_o) begin
                                t1_r <= mul_y;
                                ph <= 19;
                            end
                            19: begin
                                mul_a <= t1_r;
                                mul_b <= sx_r;
                                mul_vld <= 1;
                                ph <= 20;
                            end
                            20: begin
                                mul_a <= t1_r;
                                mul_b <= sy_r;
                                mul_vld <= 1;
                                ph <= 21;
                            end
                            21: begin
                                mul_vld <= 0;
                                if (mul_vld_o) begin
                                    pre_tmp <= mul_y;
                                    ph <= 22;
                                end
                            end
                            22: if (mul_vld_o) begin
                                xw_x_we <= 1;
                                xw_y_we <= 1;
                                xw_x_waddr <= i[5:0];
                                xw_y_waddr <= i[5:0];
                                xw_x_wdata <= xw_x_cur + pre_tmp;
                                xw_y_wdata <= xw_y_cur + mul_y;
                                xw_x_cur <= xw_x_cur + pre_tmp;
                                xw_y_cur <= xw_y_cur + mul_y;
                                last_step2 <= max_step2_r;
                                i <= i + 1;
                                ph <= 23;
                            end
                            23: begin
                                ph <= 24;
                            end
                            24: begin
                                ph <= 25;
                            end
                            25: begin
                                ph <= 26;
                            end
                            26: begin
                                ph <= 0;
                            end
                        endcase
                    end else begin
                        i <= 0;
                        ph <= 0;
                        st <= S_CONV;
                    end
                end

                // ==================== CONV ====================
                S_CONV: begin
                    iter <= iter + 1;
                    converged <= (last_step2 < stop_step2) && (iter + 1 < max_iter);
                    if (last_step2 < stop_step2 || iter + 1 >= max_iter) begin
                        st <= S_DONE;
                    end else begin
                        i <= 0;
                        ph <= 0;
                        last_step2 <= 0;
                        st <= S_BUILD;
                    end
                end

            
                // ==================== DONE ====================
                S_DONE: begin
                    if (ph == 0) begin
                        m   <= 0;
                        ph  <= 1;
                    end
                    else if (ph == 1) begin
                        if (m < wl) begin
                            ph <= 2;
                        end else begin
                            est_x <= last_x;
                            est_y <= last_y;
                            frame_idx <= frame_idx + 1'b1;
                            prev_wl <= wl;
                            est_valid <= !any_solver_fail && converged;
                            done <= 1;
                            busy <= 0;
                            iter_used <= iter;
                            iter_count <= iter;
                            st <= S_INIT;
                            have_prev <= 1;
                        end
                    end
                    else if (ph == 2) begin
                        ph <= 3;
                    end
                    else begin
                        est_x_we <= 1;
                        est_y_we <= 1;
                        est_x_waddr <= (win_start + m) & (N_HIST - 1);
                        est_y_waddr <= (win_start + m) & (N_HIST - 1);
                        est_x_wdata <= xw_x_cur;
                        est_y_wdata <= xw_y_cur;
                        est_vld[(win_start + m) & (N_HIST - 1)] <= 1'b1;

                        if (m == 0) begin
                            prev_x0 <= xw_x_cur;
                            prev_y0 <= xw_y_cur;
                        end

                        if (m == wl - 1) begin
                            last_x <= xw_x_cur;
                            last_y <= xw_y_cur;
                        end

                        m  <= m + 1;
                        ph <= 1;
                    end
                end
            endcase
        end
    end

endmodule
