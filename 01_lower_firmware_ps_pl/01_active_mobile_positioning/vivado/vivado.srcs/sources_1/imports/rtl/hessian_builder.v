// ============================================================================
// hessian_builder.v  ——  24-bit 精简版（无 64 位乘法）
// ============================================================================
(* resource_sharing = "yes" *)
(* use_sync_reset = "yes" *)
(* use_clock_enable = "no" *)
module hessian_builder #(
    parameter WIN_LEN = 30
)(
    input  wire        clk,
    input  wire        rst_n,
    input  wire        start,
    input  wire [4:0]  node_i,

    input  wire signed [23:0] x_i, y_i,
    input  wire signed [23:0] x_im1, y_im1,

    input  wire signed [23:0] vx, vy,
    input  wire        vvx, vvy,

    input  wire signed [23:0] us0, us1, us2, us3,
    input  wire signed [23:0] ut0, ut1, ut2, ut3,
    input  wire        uv0, uv1, uv2, uv3,
    input  wire signed [23:0] bsux0, bsux1, bsux2, bsux3,
    input  wire signed [23:0] bsuy0, bsuy1, bsuy2, bsuy3,
    input  wire signed [23:0] inv_var_us_q16,

    input  wire        use_uwb,
    input  wire signed [23:0] uw0, uw1, uw2, uw3,
    input  wire        uwv0, uwv1, uwv2, uwv3,
    input  wire signed [23:0] bswx0, bswx1, bswx2, bswx3,
    input  wire signed [23:0] bswy0, bswy1, bswy2, bswy3,
    input  wire signed [23:0] inv_var_uwb_q16,

    input  wire signed [23:0] inv_dt_q16,
    input  wire signed [23:0] inv_var_v_q16,
    input  wire signed [23:0] lm_lambda_q16,

    output reg signed [23:0] H_ii_11, H_ii_12, H_ii_21, H_ii_22,
    output reg signed [23:0] H_im1_11, H_im1_12, H_im1_21, H_im1_22,
    output reg signed [23:0] Hu_11, Hu_12, Hu_21, Hu_22,
    output reg signed [23:0] g_i_x, g_i_y,
    output reg signed [23:0] g_im1_x, g_im1_y,
    output reg done
);

    //=========================================================================
    // 状态机
    //=========================================================================
    localparam S_IDLE=0, S_VEL_X=1, S_VEL_Y=2,S_VEL_X_ACC = 3,S_VEL_Y_ACC = 4,
           S_US_SEL=5, S_US_LAM=6, S_US_POS=7,
           S_US_DSQR=8, S_US_SQRT=9, S_US_INVD=10, S_US_ACC=11,
           S_UWB_SEL=12, S_UWB_DXDY=13, S_UWB_DSQR=14,
           S_UWB_SQRT=15, S_UWB_INVD=16, S_UWB_ACC=17,
           S_LM_DAMP=18, S_DONE=19,
           S_ACC_START=20, S_ACC_W=21,
           S_US_JAC_W=22, S_US_JAC=23, S_UWB_JAC=24,
           S_VEL_X_G=25, S_VEL_Y_G=26,
           S_US_POS2=27,
           S_VEL_JC_W=28, S_VEL_DX_W=29, S_VEL_RESX_W=30,
           S_VEL_H_W=31, S_VEL_GX_W=32,
           S_VEL_DY_W=33, S_VEL_RESY_W=34, S_VEL_GY_W=35,
           S_US_LAM_W=36,
           S_US_POS_W1=37, S_US_POS_W2=38, S_US_POS_W3=39, S_US_POS_W4=40,
           S_US_DSQR_W1=41, S_US_DSQR_W2=42,
           S_US_INV_W1=43, S_US_INV_W2=44,
           S_US_INV_POST_W1=45, S_US_INV_POST_W2=46, S_US_INV_POST_W3=47,
           S_US_JAC_W1=48, S_US_JAC_W2=49,
           S_US_JAC1=50, S_US_JAC2=51, S_US_JAC3=52, S_US_JAC4=53,
           S_UWB_DSQR_W1=54, S_UWB_DSQR_W2=55,
           S_UWB_INV_W1=56, S_UWB_INV_W2=57,
           S_UWB_INV_POST_W1=58, S_UWB_INV_POST_W2=59, S_UWB_INV_POST_W3=60,
           S_UWB_JAC1=61, S_UWB_JAC2=62;

    localparam UWB_GATE_MAX_RES    = 24'sd2662;  // 0.65m Q16
    localparam UWB_GATE_MAX_CHANGE = 24'sd1843;  // 0.45m Q16
    localparam  ACC_H11 = 0, 
                ACC_H12 = 1,
                ACC_H22 = 2,
                ACC_GIX = 3,
                ACC_GIY = 4,
                ACC_HM11 = 5,
                ACC_HM12 = 6,
                ACC_HM21 = 7,
                ACC_HM22 = 8,
                ACC_HU11 = 9,
                ACC_HU12 = 10,
                ACC_HU21 = 11,
                ACC_HU22 = 12,
                ACC_GMX = 13,
                ACC_GMY = 14;

    reg [5:0] st;
    reg [1:0] bs_idx;
    //=========================================================================
    // 组合信号（全部 Q16.16）
    //=========================================================================
    wire signed [23:0] vel_dx, vel_dy;
    wire signed [23:0] vel_res_x, vel_res_y;
    wire signed [23:0] vel_jc;

    wire signed [23:0] cur_us_dist  = (bs_idx==0)?us0:(bs_idx==1)?us1:(bs_idx==2)?us2:us3;
    wire signed [23:0] cur_us_time  = (bs_idx==0)?ut0:(bs_idx==1)?ut1:(bs_idx==2)?ut2:ut3;
    wire        cur_us_valid= (bs_idx==0)?uv0:(bs_idx==1)?uv1:(bs_idx==2)?uv2:uv3;
    wire signed [23:0] cur_bsux   = (bs_idx==0)?bsux0:(bs_idx==1)?bsux1:(bs_idx==2)?bsux2:bsux3;
    wire signed [23:0] cur_bsuy   = (bs_idx==0)?bsuy0:(bs_idx==1)?bsuy1:(bs_idx==2)?bsuy2:bsuy3;

    wire signed [47:0] lam_full;
    wire signed [23:0] lam_raw;
    wire signed [23:0] lam;
    wire signed [23:0] oml;

    wire signed [23:0] us_px, us_py;
    wire signed [23:0] us_dx, us_dy;
    wire signed [23:0] us_dist_sq;
    wire signed [23:0] us_inv_d;
    wire signed [23:0] us_jac_ix, us_jac_iy, us_jac_mx, us_jac_my;
    wire signed [23:0] us_res;

    wire signed [23:0] cur_uwb_dist = (bs_idx==0)?uw0:(bs_idx==1)?uw1:(bs_idx==2)?uw2:uw3;
    wire        cur_uwb_valid= (bs_idx==0)?uwv0:(bs_idx==1)?uwv1:(bs_idx==2)?uwv2:uwv3;
    wire signed [23:0] cur_bswx = (bs_idx==0)?bswx0:(bs_idx==1)?bswx1:(bs_idx==2)?bswx2:bswx3;
    wire signed [23:0] cur_bswy = (bs_idx==0)?bswy0:(bs_idx==1)?bswy1:(bs_idx==2)?bswy2:bswy3;

    wire signed [23:0] uwb_dx, uwb_dy;
    wire signed [23:0] uwb_dist_sq;
    wire signed [23:0] uwb_inv_d;
    wire signed [23:0] uwb_jac_ix, uwb_jac_iy;
    wire signed [23:0] uwb_res;

    wire        us_done  = (bs_idx == 3) && cur_us_valid;
    wire        uwb_done = (bs_idx == 3) && cur_uwb_valid;

    //=========================================================================
    // 寄存器（全部 24 位 Q16.16）
    //=========================================================================

    reg signed [23:0] dx_reg, dy_reg;
    reg signed [23:0] us_px_r, us_py_r;
    reg signed [23:0] inv_d_reg;
    reg signed [23:0] residual_reg;

    reg signed [23:0] jac_ix_reg, jac_iy_reg;
    reg signed [23:0] jac_mx_reg, jac_my_reg;
    reg signed [23:0] dx_inv_reg, dy_inv_reg;
    reg signed [23:0] jac_ix_w_reg, jac_iy_w_reg;
    reg signed [23:0] jac_mx_w_reg, jac_my_w_reg;

    reg signed [23:0] lam_reg, oml_reg;
    reg signed [23:0] vel_jc_reg;
    reg signed [47:0] h_vel_reg;
    reg [3:0] nr_cnt;
    reg signed [23:0] last_uwb_res [0:3];
    reg               have_last_uwb[0:3];

    reg sqrt_valid_in;
    reg [23:0] sqrt_in;
    reg signed [47:0] us_px_im1_full_r;
    reg signed [47:0] us_px_i_full_r;
    reg signed [47:0] us_py_im1_full_r;
    reg signed [47:0] dist_sq_full_r;
    wire signed [47:0] mul_full;
    wire signed [47:0] us_px_sum = us_px_im1_full_r + us_px_i_full_r;
    wire signed [47:0] us_py_sum = us_py_im1_full_r + mul_full;
    wire signed [47:0] dist_sq_sum = dist_sq_full_r + mul_full;
    wire sqrt_valid_out;
    wire [23:0] sqrt_out;

    //=========================================================================
    // 组合计算（全部 24×24→24，右移 16）
    //=========================================================================
    assign vel_dx  = x_i - x_im1;
    assign vel_dy  = y_i - y_im1;
    wire signed [47:0] vel_jc_full = $signed(inv_dt_q16) * $signed(inv_var_v_q16);
    assign vel_jc = vel_jc_full[47:12];

    wire signed [47:0] vel_dx_full  = $signed(dx_reg) * $signed(inv_dt_q16);
    wire signed [47:0] vel_dy_full  = $signed(dy_reg) * $signed(inv_dt_q16);
    wire [47:0] vel_res_x_full = $signed((vel_dx_full >>> 12) - $signed(vx)) * $signed(inv_var_v_q16);
    wire [47:0] vel_res_y_full = $signed((vel_dy_full >>> 12) - $signed(vy)) * $signed(inv_var_v_q16);
    assign vel_res_x = vel_res_x_full[47:12];
    assign vel_res_y = vel_res_y_full[47:12];
    
    wire signed [47:0] h_vel_prod   = $signed(vel_jc) * $signed(vel_jc);
    wire signed [47:0] g_vel_x_prod = $signed(vel_jc) * $signed(residual_reg);
    wire signed [47:0] g_vel_y_prod = $signed(vel_jc) * $signed(residual_reg);


    wire signed [23:0] inv_d_next;

    assign lam_full = $signed(cur_us_time) * $signed(inv_dt_q16);
    assign lam_raw  = $signed(lam_full[47:12]);
    assign lam =
        (lam_raw > 24'h001000) ? 24'h001000 :
        (lam_raw < 24'sd0)       ? 24'sd0 :
        lam_raw;
    assign oml = 24'h001000 - lam;

    wire signed [47:0] us_px_im1_full =
        $signed(oml_reg) *
        $signed(x_im1);
    wire signed [47:0] us_px_i_full =
        $signed(lam_reg) *
        $signed(x_i);
    wire signed [47:0] us_px_full = us_px_im1_full + us_px_i_full;
    assign us_px = $signed(us_px_full[47:12]);

    wire signed [47:0] us_py_im1_full =
        $signed(oml_reg) *
        $signed(y_im1);
    wire signed [47:0] us_py_i_full =
        $signed(lam_reg) *
        $signed(y_i);
    wire signed [47:0] us_py_full = us_py_im1_full + us_py_i_full;
    assign us_py = $signed(us_py_full[47:12]);

    assign us_dx = us_px - cur_bsux;
    assign us_dy = us_py - cur_bsuy;

    wire signed [47:0] us_dx2_full =
        $signed(dx_reg) *
        $signed(dx_reg);
    wire signed [47:0] us_dy2_full =
        $signed(dy_reg) *
        $signed(dy_reg);
    wire signed [47:0] us_dist_sq_full = us_dx2_full + us_dy2_full;
    assign us_dist_sq = $signed(us_dist_sq_full[47:12]);

    assign us_inv_d = (sqrt_out > 24'd4096)
        ? (sqrt_out[23] ? 24'd2   : sqrt_out[22] ? 24'd4   :
            sqrt_out[21] ? 24'd8   : sqrt_out[20] ? 24'd16  :
            sqrt_out[19] ? 24'd32  : sqrt_out[18] ? 24'd64  :
            sqrt_out[17] ? 24'd128 : sqrt_out[16] ? 24'd256 :
            sqrt_out[15] ? 24'd512 : sqrt_out[14] ? 24'd1024 :
            sqrt_out[13] ? 24'd2048 : 24'd4096)
            : 24'd4096;

    wire signed [47:0] us_dx_inv_full =
        $signed(dx_reg) *
        $signed(inv_d_reg);
    wire signed [23:0] us_dx_inv = $signed(us_dx_inv_full[47:12]);

    wire signed [47:0] us_dy_inv_full =
        $signed(dy_reg) *
        $signed(inv_d_reg);
    wire signed [23:0] us_dy_inv = $signed(us_dy_inv_full[47:12]);

    wire signed [47:0] us_jac_ix_w_full =
        $signed(dx_inv_reg) *
        $signed(inv_var_us_q16);

    wire signed [23:0] us_jac_ix_w = $signed(us_jac_ix_w_full[47:12]);
    wire signed [47:0] us_jac_ix_full =
        $signed(jac_ix_w_reg) *
        $signed(lam_reg);

    wire signed [47:0] us_jac_iy_w_full =
        $signed(dy_inv_reg) *
        $signed(inv_var_us_q16);
    wire signed [23:0] us_jac_iy_w = $signed(us_jac_iy_w_full[47:12]);
    wire signed [47:0] us_jac_iy_full =
        $signed(jac_iy_w_reg) *
        $signed(lam_reg);

    wire signed [47:0] us_jac_mx_w_full =
        $signed(dx_inv_reg) *
        $signed(inv_var_us_q16);
    wire signed [23:0] us_jac_mx_w = $signed(us_jac_mx_w_full[47:12]);
    wire signed [47:0] us_jac_mx_full =
        $signed(jac_mx_w_reg) *
        $signed(oml_reg);

    wire signed [47:0] us_jac_my_w_full =
        $signed(dy_inv_reg) *
        $signed(inv_var_us_q16);
    wire signed [23:0] us_jac_my_w = $signed(us_jac_my_w_full[47:12]);
    wire signed [47:0] us_jac_my_full =
        $signed(jac_my_w_reg) *
        $signed(oml_reg);

    assign us_jac_ix = $signed(us_jac_ix_full[47:12]);
    assign us_jac_iy = $signed(us_jac_iy_full[47:12]);
    assign us_jac_mx = $signed(us_jac_mx_full[47:12]);
    assign us_jac_my = $signed(us_jac_my_full[47:12]);

    wire signed [23:0] us_dist_err = $signed(sqrt_out) - cur_us_dist;
    wire signed [47:0] us_res_full =
        $signed(us_dist_err) *
        $signed(inv_var_us_q16);
    assign us_res = $signed(us_res_full[47:12]);

    assign uwb_dx = x_i - cur_bswx;
    assign uwb_dy = y_i - cur_bswy;

    wire signed [47:0] uwb_dx2_full =
        $signed(dx_reg) *
        $signed(dx_reg);
    wire signed [47:0] uwb_dy2_full =
        $signed(dy_reg) *
        $signed(dy_reg);
    wire signed [47:0] uwb_dist_sq_full = uwb_dx2_full + uwb_dy2_full;
    assign uwb_dist_sq = $signed(uwb_dist_sq_full[47:12]);

    assign uwb_inv_d = us_inv_d;

    wire signed [47:0] uwb_dx_inv_full =
        $signed(dx_reg) *
        $signed(inv_d_reg);
    wire signed [23:0] uwb_dx_inv = $signed(uwb_dx_inv_full[47:12]);

    wire signed [47:0] uwb_dy_inv_full =
        $signed(dy_reg) *
        $signed(inv_d_reg);
    wire signed [23:0] uwb_dy_inv = $signed(uwb_dy_inv_full[47:12]);

    wire signed [47:0] uwb_jac_ix_full =
        $signed(dx_inv_reg) *
        $signed(inv_var_uwb_q16);
    wire signed [47:0] uwb_jac_iy_full =
        $signed(dy_inv_reg) *
        $signed(inv_var_uwb_q16);

    assign uwb_jac_ix = $signed(uwb_jac_ix_full[47:12]);
    assign uwb_jac_iy = $signed(uwb_jac_iy_full[47:12]);

    wire signed [23:0] uwb_dist_err = $signed(sqrt_out) - cur_uwb_dist;
    wire signed [47:0] uwb_res_full =
        $signed(uwb_dist_err) *
        $signed(inv_var_uwb_q16);
    assign uwb_res = $signed(uwb_res_full[47:12]);

    wire signed [47:0] inv_d_sqrt_full =
        $signed(inv_d_reg) *
        $signed({24'h00000000,sqrt_out});
    wire signed [23:0] inv_d_corr =
        $signed(24'h002000) - $signed(inv_d_sqrt_full[47:12]);
    wire signed [47:0] inv_d_next_full =
        $signed(inv_d_reg) *
        $signed(inv_d_corr);
    assign inv_d_next = $signed(inv_d_next_full[47:12]);

    // Accumulation products (64-bit to avoid 24-bit truncation)
    wire [47:0] h11_prod = $signed(jac_ix_reg) * $signed(jac_ix_reg);
    wire [47:0] h12_prod = $signed(jac_ix_reg) * $signed(jac_iy_reg);
    wire [47:0] h22_prod = $signed(jac_iy_reg) * $signed(jac_iy_reg);
    wire [47:0] hm11_prod = $signed(jac_mx_reg) * $signed(jac_mx_reg);
    wire [47:0] hm12_prod = $signed(jac_mx_reg) * $signed(jac_my_reg);
    wire [47:0] hm21_prod = $signed(jac_my_reg) * $signed(jac_mx_reg);
    wire [47:0] hm22_prod = $signed(jac_my_reg) * $signed(jac_my_reg);
    wire [47:0] hu11_prod= $signed(jac_mx_reg) * $signed(jac_ix_reg);
    wire [47:0] hu12_prod= $signed(jac_mx_reg) * $signed(jac_iy_reg);
    wire [47:0] hu21_prod= $signed(jac_my_reg) * $signed(jac_ix_reg);
    wire [47:0] hu22_prod= $signed(jac_my_reg) * $signed(jac_iy_reg);
    wire [47:0] g_ix_prod= $signed(jac_ix_reg) * $signed(residual_reg);
    wire [47:0] g_iy_prod= $signed(jac_iy_reg) * $signed(residual_reg);
    wire [47:0] g_mx_prod= $signed(jac_mx_reg) * $signed(residual_reg);
    wire [47:0] g_my_prod= $signed(jac_my_reg) * $signed(residual_reg);

    //=========================================================================
    // 平方根模块（保持原样）
    //=========================================================================
    sqrt_newton u_sqrt (
        .clk(clk), .rst_n(rst_n),
        .valid_in(sqrt_valid_in), .x_in(sqrt_in),
        .valid_out(sqrt_valid_out), .sqrt_out(sqrt_out)
    );

    reg mul_vld;
    reg signed [23:0] mul_a;
    reg signed [23:0] mul_b;
    wire mul_vld_o;
    wire signed [23:0] mul_y;

    reg acc_us;
    reg [3:0] acc_step;

    wire [3:0] acc_last = acc_us ? (node_i == 0 ? 4'd4 : 4'd14) : 4'd4;


    q16_mul_pipe u_mul (
        .clk(clk),
        .rst_n(rst_n),
        .valid_in(mul_vld),
        .a(mul_a),
        .b(mul_b),
        .valid_out(mul_vld_o),
        .y(mul_y),
        .full_prod(mul_full)
    );

    reg acc_mul_vld;
    reg signed [23:0] acc_mul_a;
    reg signed [23:0] acc_mul_b;
    wire acc_mul_vld_o;
    wire signed [23:0] acc_mul_y;
    wire signed [47:0] acc_mul_full;

    q16_mul_pipe u_mul_acc (
        .clk(clk),
        .rst_n(rst_n),
        .valid_in(acc_mul_vld),
        .a(acc_mul_a),
        .b(acc_mul_b),
        .valid_out(acc_mul_vld_o),
        .y(acc_mul_y),
        .full_prod(acc_mul_full)
    );


    reg signed [23:0] mul_a_sel;
    reg signed [23:0] mul_b_sel;

    always @(*) begin
        case (acc_step)
            ACC_H11: begin mul_a_sel = jac_ix_reg; mul_b_sel = jac_ix_reg; end
            ACC_H12: begin mul_a_sel = jac_ix_reg; mul_b_sel = jac_iy_reg; end
            ACC_H22: begin mul_a_sel = jac_iy_reg; mul_b_sel = jac_iy_reg; end
            ACC_GIX: begin mul_a_sel = jac_ix_reg; mul_b_sel = residual_reg; end
            ACC_GIY: begin mul_a_sel = jac_iy_reg; mul_b_sel = residual_reg; end
            ACC_HM11: begin mul_a_sel = jac_mx_reg; mul_b_sel = jac_mx_reg; end
            ACC_HM12: begin mul_a_sel = jac_mx_reg; mul_b_sel = jac_my_reg; end
            ACC_HM21: begin mul_a_sel = jac_my_reg; mul_b_sel = jac_mx_reg; end
            ACC_HM22: begin mul_a_sel = jac_my_reg; mul_b_sel = jac_my_reg; end
            ACC_HU11: begin mul_a_sel = jac_mx_reg; mul_b_sel = jac_ix_reg; end
            ACC_HU12: begin mul_a_sel = jac_mx_reg; mul_b_sel = jac_iy_reg; end
            ACC_HU21: begin mul_a_sel = jac_my_reg; mul_b_sel = jac_ix_reg; end
            ACC_HU22: begin mul_a_sel = jac_my_reg; mul_b_sel = jac_iy_reg; end
            ACC_GMX: begin mul_a_sel = jac_mx_reg; mul_b_sel = residual_reg; end
            default: begin mul_a_sel = jac_my_reg; mul_b_sel = residual_reg; end
        endcase
    end

    wire [3:0] acc_step_next = acc_step + 1;

    reg signed [23:0] mul_a_next;
    reg signed [23:0] mul_b_next;

    always @(*) begin
        case (acc_step_next)
            ACC_H11: begin mul_a_next = jac_ix_reg; mul_b_next = jac_ix_reg; end
            ACC_H12: begin mul_a_next = jac_ix_reg; mul_b_next = jac_iy_reg; end
            ACC_H22: begin mul_a_next = jac_iy_reg; mul_b_next = jac_iy_reg; end
            ACC_GIX: begin mul_a_next = jac_ix_reg; mul_b_next = residual_reg; end
            ACC_GIY: begin mul_a_next = jac_iy_reg; mul_b_next = residual_reg; end
            ACC_HM11: begin mul_a_next = jac_mx_reg; mul_b_next = jac_mx_reg; end
            ACC_HM12: begin mul_a_next = jac_mx_reg; mul_b_next = jac_my_reg; end
            ACC_HM21: begin mul_a_next = jac_my_reg; mul_b_next = jac_mx_reg; end
            ACC_HM22: begin mul_a_next = jac_my_reg; mul_b_next = jac_my_reg; end
            ACC_HU11: begin mul_a_next = jac_mx_reg; mul_b_next = jac_ix_reg; end
            ACC_HU12: begin mul_a_next = jac_mx_reg; mul_b_next = jac_iy_reg; end
            ACC_HU21: begin mul_a_next = jac_my_reg; mul_b_next = jac_ix_reg; end
            ACC_HU22: begin mul_a_next = jac_my_reg; mul_b_next = jac_iy_reg; end
            ACC_GMX: begin mul_a_next = jac_mx_reg; mul_b_next = residual_reg; end
            default: begin mul_a_next = jac_my_reg; mul_b_next = residual_reg; end
        endcase
    end


    //=========================================================================
    // 时序逻辑
    //=========================================================================
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            mul_vld  <= 0;
            mul_a    <= 0;
            mul_b    <= 0;
            acc_us   <= 0;
            acc_step <= 0;
            acc_mul_vld <= 0;
            acc_mul_a   <= 0;
            acc_mul_b   <= 0;
            st <= S_IDLE;
            done <= 0;
            bs_idx <= 0;
            nr_cnt <= 0;
            vel_jc_reg <= 0;
            h_vel_reg  <= 0;
            sqrt_valid_in <= 0;
            us_px_im1_full_r <= 0;
            us_px_i_full_r <= 0;
            us_py_im1_full_r <= 0;
            dist_sq_full_r <= 0;
            H_ii_11<=0; H_ii_12<=0; H_ii_21<=0; H_ii_22<=0;
            H_im1_11<=0; H_im1_12<=0; H_im1_21<=0; H_im1_22<=0;
            Hu_11<=0; Hu_12<=0; Hu_21<=0; Hu_22<=0;
            g_i_x<=0; g_i_y<=0; g_im1_x<=0; g_im1_y<=0;
            dx_inv_reg <= 0; dy_inv_reg <= 0;
            jac_ix_w_reg <= 0; jac_iy_w_reg <= 0;
            jac_mx_w_reg <= 0; jac_my_w_reg <= 0;
            last_uwb_res[0] <= 0; last_uwb_res[1] <= 0;
            last_uwb_res[2] <= 0; last_uwb_res[3] <= 0;
            have_last_uwb[0] <= 0; have_last_uwb[1] <= 0;
            have_last_uwb[2] <= 0; have_last_uwb[3] <= 0;
        end else begin
            case (st)
                S_IDLE: begin
                    done <= 0;
                    if (start) begin
                        bs_idx <= 0;
                        if (node_i == 0) begin
                            last_uwb_res[0] <= 0; last_uwb_res[1] <= 0;
                            last_uwb_res[2] <= 0; last_uwb_res[3] <= 0;
                            have_last_uwb[0] <= 0; have_last_uwb[1] <= 0;
                            have_last_uwb[2] <= 0; have_last_uwb[3] <= 0;
                        end
                        H_ii_11<=0; H_ii_12<=0; H_ii_21<=0; H_ii_22<=0;
                        H_im1_11<=0; H_im1_12<=0; H_im1_21<=0; H_im1_22<=0;
                        Hu_11<=0; Hu_12<=0; Hu_21<=0; Hu_22<=0;
                        g_i_x<=0; g_i_y<=0; g_im1_x<=0; g_im1_y<=0;
                        st <= S_VEL_X;
                    end
                end

                S_VEL_X: begin
    dx_reg <= vel_dx;
    mul_a <= inv_dt_q16;
    mul_b <= inv_var_v_q16;
    mul_vld <= 1;
    st <= S_VEL_JC_W;
end

S_VEL_JC_W: begin
    mul_vld <= 0;
    if (mul_vld_o) begin
        vel_jc_reg <= mul_y;
        mul_a <= dx_reg;
        mul_b <= inv_dt_q16;
        mul_vld <= 1;
        st <= S_VEL_DX_W;
    end
end

S_VEL_DX_W: begin
    mul_vld <= 0;
    if (mul_vld_o) begin
        mul_a <= $signed(mul_full[47:12]) - $signed(vx);
        mul_b <= inv_var_v_q16;
        mul_vld <= 1;
        st <= S_VEL_RESX_W;
    end
end

S_VEL_RESX_W: begin
    mul_vld <= 0;
    if (mul_vld_o) begin
        residual_reg <= mul_y;
        jac_ix_reg   <= vel_jc_reg;

        mul_a <= vel_jc_reg;
        mul_b <= vel_jc_reg;
        mul_vld <= 1;
        st <= S_VEL_H_W;
    end
end

S_VEL_H_W: begin
    mul_vld <= 0;
    if (mul_vld_o) begin
        h_vel_reg <= mul_full;

        mul_a <= vel_jc_reg;
        mul_b <= residual_reg;
        mul_vld <= 1;
        st <= S_VEL_GX_W;
    end
end

S_VEL_GX_W: begin
    mul_vld <= 0;
    if (mul_vld_o) begin
        if (vvx) begin
            H_ii_11 <= H_ii_11 + $signed(h_vel_reg[47:24]);
            g_i_x   <= g_i_x   + $signed(mul_full[47:24]);
            if (node_i != 0) begin
                H_im1_11 <= H_im1_11 + $signed(h_vel_reg[47:24]);
                g_im1_x  <= g_im1_x  - $signed(mul_full[47:24]);
                Hu_11    <= Hu_11    - $signed(h_vel_reg[47:24]);
            end
        end
        st <= S_VEL_Y;
    end
end

S_VEL_Y: begin
    dy_reg <= vel_dy;
    mul_a <= vel_dy;
    mul_b <= inv_dt_q16;
    mul_vld <= 1;
    st <= S_VEL_DY_W;
end

S_VEL_DY_W: begin
    mul_vld <= 0;
    if (mul_vld_o) begin
        mul_a <= $signed(mul_full[47:12]) - $signed(vy);
        mul_b <= inv_var_v_q16;
        mul_vld <= 1;
        st <= S_VEL_RESY_W;
    end
end

S_VEL_RESY_W: begin
    mul_vld <= 0;
    if (mul_vld_o) begin
        residual_reg <= mul_y;
        jac_iy_reg   <= vel_jc_reg;

        mul_a <= vel_jc_reg;
        mul_b <= mul_y;
        mul_vld <= 1;
        st <= S_VEL_GY_W;
    end
end

S_VEL_GY_W: begin
    mul_vld <= 0;
    if (mul_vld_o) begin
        if (vvy) begin
            H_ii_22 <= H_ii_22 + $signed(h_vel_reg[47:24]);
            g_i_y   <= g_i_y   + $signed(mul_full[47:24]);
            if (node_i != 0) begin
                H_im1_22 <= H_im1_22 + $signed(h_vel_reg[47:24]);
                g_im1_y  <= g_im1_y  - $signed(mul_full[47:24]);
                Hu_22    <= Hu_22    - $signed(h_vel_reg[47:24]);
            end
        end
        st <= S_US_SEL;
    end
end

                S_US_SEL: begin
                    if (cur_us_valid) st <= S_US_LAM;
                    else if (!use_uwb && bs_idx==3) st <= S_LM_DAMP;
                    else if (use_uwb && bs_idx==3) begin bs_idx<=0; st<=S_UWB_SEL; end
                    else bs_idx <= bs_idx + 1;
                end

                S_US_LAM: begin
                    mul_a <= cur_us_time;
                    mul_b <= inv_dt_q16;
                    mul_vld <= 1;
                    st <= S_US_LAM_W;
                end

                S_US_LAM_W: begin
                    mul_vld <= 0;
                    if (mul_vld_o) begin
                        if (mul_y > 24'h001000) begin
                            lam_reg <= 24'h001000;
                            oml_reg <= 24'sd0;
                        end else if (mul_y < 24'sd0) begin
                            lam_reg <= 24'sd0;
                            oml_reg <= 24'h001000;
                        end else begin
                            lam_reg <= mul_y;
                            oml_reg <= $signed(24'h001000) - mul_y;
                        end
                        st <= S_US_POS;
                    end
                end

                S_US_POS: begin
                    mul_a <= oml_reg;
                    mul_b <= x_im1;
                    mul_vld <= 1;
                    st <= S_US_POS_W1;
                end

                S_US_POS_W1: begin
                    mul_vld <= 0;
                    if (mul_vld_o) begin
                        us_px_im1_full_r <= mul_full;
                        mul_a <= lam_reg;
                        mul_b <= x_i;
                        mul_vld <= 1;
                        st <= S_US_POS_W2;
                    end
                end

                S_US_POS_W2: begin
                    mul_vld <= 0;
                    if (mul_vld_o) begin
                        us_px_i_full_r <= mul_full;
                        mul_a <= oml_reg;
                        mul_b <= y_im1;
                        mul_vld <= 1;
                        st <= S_US_POS_W3;
                    end
                end

                S_US_POS_W3: begin
                    mul_vld <= 0;
                    if (mul_vld_o) begin
                        us_py_im1_full_r <= mul_full;
                        us_px_r <= $signed(us_px_sum[47:12]);
                        mul_a <= lam_reg;
                        mul_b <= y_i;
                        mul_vld <= 1;
                        st <= S_US_POS_W4;
                    end
                end

                S_US_POS_W4: begin
                    mul_vld <= 0;
                    if (mul_vld_o) begin
                        us_py_r <= $signed(us_py_sum[47:12]);
                        st <= S_US_POS2;
                    end
                end

                S_US_POS2: begin
                    dx_reg <= us_px_r - cur_bsux;
                    dy_reg <= us_py_r - cur_bsuy;
                    st <= S_US_DSQR;
                end

                S_US_DSQR: begin
                    mul_a <= dx_reg;
                    mul_b <= dx_reg;
                    mul_vld <= 1;
                    st <= S_US_DSQR_W1;
                end

                S_US_DSQR_W1: begin
                    mul_vld <= 0;
                    if (mul_vld_o) begin
                        dist_sq_full_r <= mul_full;
                        mul_a <= dy_reg;
                        mul_b <= dy_reg;
                        mul_vld <= 1;
                        st <= S_US_DSQR_W2;
                    end
                end

                S_US_DSQR_W2: begin
                    mul_vld <= 0;
                    if (mul_vld_o) begin
                        sqrt_in <= $signed(dist_sq_sum[47:12]);
                        sqrt_valid_in <= 1;
                        st <= S_US_SQRT;
                    end
                end

                S_US_SQRT: begin
                    sqrt_valid_in <= 0;
                    if (sqrt_valid_out) begin
                        inv_d_reg <= us_inv_d;
                        nr_cnt <= 0;
                        st <= S_US_INVD;
                    end
                end

                S_US_INVD: begin
                    mul_a <= inv_d_reg;
                    mul_b <= sqrt_out;
                    mul_vld <= 1;
                    st <= S_US_INV_W1;
                end

                S_US_INV_W1: begin
                    mul_vld <= 0;
                    if (mul_vld_o) begin
                        mul_a <= inv_d_reg;
                        mul_b <= $signed(24'h002000) - mul_y;
                        mul_vld <= 1;
                        st <= S_US_INV_W2;
                    end
                end

                S_US_INV_W2: begin
                    mul_vld <= 0;
                    if (mul_vld_o) begin
                        inv_d_reg <= mul_y;
                        if (nr_cnt < 7) begin
                            nr_cnt <= nr_cnt + 1;
                            st <= S_US_INVD;
                        end else begin
                            mul_a <= dx_reg;
                            mul_b <= mul_y;
                            mul_vld <= 1;
                            st <= S_US_INV_POST_W1;
                        end
                    end
                end

                S_US_INV_POST_W1: begin
                    mul_vld <= 0;
                    if (mul_vld_o) begin
                        dx_inv_reg <= mul_y;
                        mul_a <= dy_reg;
                        mul_b <= inv_d_reg;
                        mul_vld <= 1;
                        st <= S_US_INV_POST_W2;
                    end
                end

                S_US_INV_POST_W2: begin
                    mul_vld <= 0;
                    if (mul_vld_o) begin
                        dy_inv_reg <= mul_y;
                        mul_a <= $signed(sqrt_out) - cur_us_dist;
                        mul_b <= inv_var_us_q16;
                        mul_vld <= 1;
                        st <= S_US_INV_POST_W3;
                    end
                end

                S_US_INV_POST_W3: begin
                    mul_vld <= 0;
                    if (mul_vld_o) begin
                        residual_reg <= mul_y;
                        st <= S_US_JAC_W;
                    end
                end

                S_US_JAC_W: begin
                    mul_a <= dx_inv_reg;
                    mul_b <= inv_var_us_q16;
                    mul_vld <= 1;
                    st <= S_US_JAC_W1;
                end

                S_US_JAC_W1: begin
                    mul_vld <= 0;
                    if (mul_vld_o) begin
                        jac_ix_w_reg <= mul_y;
                        jac_mx_w_reg <= mul_y;
                        mul_a <= dy_inv_reg;
                        mul_b <= inv_var_us_q16;
                        mul_vld <= 1;
                        st <= S_US_JAC_W2;
                    end
                end

                S_US_JAC_W2: begin
                    mul_vld <= 0;
                    if (mul_vld_o) begin
                        jac_iy_w_reg <= mul_y;
                        jac_my_w_reg <= mul_y;
                        st <= S_US_JAC;
                    end
                end

                S_US_JAC: begin
                    mul_a <= jac_ix_w_reg;
                    mul_b <= lam_reg;
                    mul_vld <= 1;
                    st <= S_US_JAC1;
                end

                S_US_JAC1: begin
                    mul_vld <= 0;
                    if (mul_vld_o) begin
                        jac_ix_reg <= mul_y;
                        mul_a <= jac_iy_w_reg;
                        mul_b <= lam_reg;
                        mul_vld <= 1;
                        st <= S_US_JAC2;
                    end
                end

                S_US_JAC2: begin
                    mul_vld <= 0;
                    if (mul_vld_o) begin
                        jac_iy_reg <= mul_y;
                        mul_a <= jac_mx_w_reg;
                        mul_b <= oml_reg;
                        mul_vld <= 1;
                        st <= S_US_JAC3;
                    end
                end

                S_US_JAC3: begin
                    mul_vld <= 0;
                    if (mul_vld_o) begin
                        jac_mx_reg <= mul_y;
                        mul_a <= jac_my_w_reg;
                        mul_b <= oml_reg;
                        mul_vld <= 1;
                        st <= S_US_JAC4;
                    end
                end

                S_US_JAC4: begin
                    mul_vld <= 0;
                    if (mul_vld_o) begin
                        jac_my_reg <= mul_y;
                        acc_us <= 1;
                        acc_step <= 0;
                        st <= S_ACC_START;
                    end
                end

                S_ACC_START: begin
                    acc_mul_vld <= 1;
                    acc_mul_a   <= mul_a_sel;
                    acc_mul_b   <= mul_b_sel;
                    st          <= S_ACC_W;
                end

                S_ACC_W: begin
                    acc_mul_vld <= 0;

                    if (acc_mul_vld_o) begin
                        case (acc_step)
                            ACC_H11: H_ii_11 <= H_ii_11 + $signed(acc_mul_full[47:24]);
                            ACC_H12: begin
                                H_ii_12 <= H_ii_12 + $signed(acc_mul_full[47:24]);
                                H_ii_21 <= H_ii_21 + $signed(acc_mul_full[47:24]);
                            end
                            ACC_H22: H_ii_22 <= H_ii_22 + $signed(acc_mul_full[47:24]);
                            ACC_GIX: g_i_x <= g_i_x + $signed(acc_mul_full[47:24]);
                            ACC_GIY: g_i_y <= g_i_y + $signed(acc_mul_full[47:24]);
                            ACC_HM11: H_im1_11 <= H_im1_11 + $signed(acc_mul_full[47:24]);
                            ACC_HM12: begin
                                H_im1_12 <= H_im1_12 + $signed(acc_mul_full[47:24]);
                                H_im1_21 <= H_im1_21 + $signed(acc_mul_full[47:24]);
                            end
                            ACC_HM22: H_im1_22 <= H_im1_22 + $signed(acc_mul_full[47:24]);
                            ACC_HU11: Hu_11 <= Hu_11 + $signed(acc_mul_full[47:24]);
                            ACC_HU12: Hu_12 <= Hu_12 + $signed(acc_mul_full[47:24]);
                            ACC_HU21: Hu_21 <= Hu_21 + $signed(acc_mul_full[47:24]);
                            ACC_HU22: Hu_22 <= Hu_22 + $signed(acc_mul_full[47:24]);
                            ACC_GMX: g_im1_x <= g_im1_x + $signed(acc_mul_full[47:24]);
                            ACC_GMY: g_im1_y <= g_im1_y + $signed(acc_mul_full[47:24]);
                        endcase

                        if (acc_step == acc_last) begin
                            bs_idx <= bs_idx + 1;

                            if (acc_us)
                                st <= us_done ? (use_uwb ? S_UWB_SEL : S_LM_DAMP)
                                              : S_US_SEL;
                            else
                                st <= uwb_done ? S_LM_DAMP : S_UWB_SEL;
                        end else begin
                            acc_step <= acc_step_next;
                            acc_mul_vld <= 1;
                            acc_mul_a   <= mul_a_next;
                            acc_mul_b   <= mul_b_next;
                        end
                    end
                end


                S_UWB_SEL: begin
                    if (cur_uwb_valid) st <= S_UWB_DXDY;
                    else if (bs_idx==3) st <= S_LM_DAMP;
                    else bs_idx <= bs_idx + 1;
                end

                S_UWB_DXDY: begin
                    dx_reg <= uwb_dx;
                    dy_reg <= uwb_dy;
                    st <= S_UWB_DSQR;
                end

                 S_UWB_DSQR: begin
                    mul_a <= dx_reg;
                    mul_b <= dx_reg;
                    mul_vld <= 1;
                    st <= S_UWB_DSQR_W1;
                end

                S_UWB_DSQR_W1: begin
                    mul_vld <= 0;
                    if (mul_vld_o) begin
                        dist_sq_full_r <= mul_full;
                        mul_a <= dy_reg;
                        mul_b <= dy_reg;
                        mul_vld <= 1;
                        st <= S_UWB_DSQR_W2;
                    end
                end

                S_UWB_DSQR_W2: begin
                    mul_vld <= 0;
                    if (mul_vld_o) begin
                        sqrt_in <= $signed(dist_sq_sum[47:12]);
                        sqrt_valid_in <= 1;
                        st <= S_UWB_SQRT;
                    end
                end

                S_UWB_SQRT: begin
                    sqrt_valid_in <= 0;
                    if (sqrt_valid_out) begin
                        if (($signed(sqrt_out) - cur_uwb_dist) >  UWB_GATE_MAX_RES ||
                            ($signed(sqrt_out) - cur_uwb_dist) < -UWB_GATE_MAX_RES) begin
                            if (bs_idx == 3)
                                st <= S_LM_DAMP;
                            else begin
                                bs_idx <= bs_idx + 1;
                                st <= S_UWB_SEL;
                            end
                        end else if (have_last_uwb[bs_idx] &&
                                    (($signed(sqrt_out) - cur_uwb_dist - last_uwb_res[bs_idx]) >  UWB_GATE_MAX_CHANGE ||
                                    (last_uwb_res[bs_idx] - ($signed(sqrt_out) - cur_uwb_dist)) > UWB_GATE_MAX_CHANGE)) begin
                            if (bs_idx == 3)
                                st <= S_LM_DAMP;
                            else begin
                                bs_idx <= bs_idx + 1;
                                st <= S_UWB_SEL;
                            end
                        end else begin
                            last_uwb_res[bs_idx] <= $signed(sqrt_out) - cur_uwb_dist;
                            have_last_uwb[bs_idx] <= 1'b1;
                            inv_d_reg <= uwb_inv_d;
                            nr_cnt <= 0;
                            st <= S_UWB_INVD;
                        end
                    end
                end

                S_UWB_INVD: begin
                    mul_a <= inv_d_reg;
                    mul_b <= sqrt_out;
                    mul_vld <= 1;
                    st <= S_UWB_INV_W1;
                end

                S_UWB_INV_W1: begin
                    mul_vld <= 0;
                    if (mul_vld_o) begin
                        mul_a <= inv_d_reg;
                        mul_b <= $signed(24'h002000) - mul_y;
                        mul_vld <= 1;
                        st <= S_UWB_INV_W2;
                    end
                end

                S_UWB_INV_W2: begin
                    mul_vld <= 0;
                    if (mul_vld_o) begin
                        inv_d_reg <= mul_y;
                        if (nr_cnt < 7) begin
                            nr_cnt <= nr_cnt + 1;
                            st <= S_UWB_INVD;
                        end else begin
                            mul_a <= dx_reg;
                            mul_b <= mul_y;
                            mul_vld <= 1;
                            st <= S_UWB_INV_POST_W1;
                        end
                    end
                end

                S_UWB_INV_POST_W1: begin
                    mul_vld <= 0;
                    if (mul_vld_o) begin
                        dx_inv_reg <= mul_y;
                        mul_a <= dy_reg;
                        mul_b <= inv_d_reg;
                        mul_vld <= 1;
                        st <= S_UWB_INV_POST_W2;
                    end
                end

                S_UWB_INV_POST_W2: begin
                    mul_vld <= 0;
                    if (mul_vld_o) begin
                        dy_inv_reg <= mul_y;
                        mul_a <= $signed(sqrt_out) - cur_uwb_dist;
                        mul_b <= inv_var_uwb_q16;
                        mul_vld <= 1;
                        st <= S_UWB_INV_POST_W3;
                    end
                end

                S_UWB_INV_POST_W3: begin
                    mul_vld <= 0;
                    if (mul_vld_o) begin
                        residual_reg <= mul_y;
                        st <= S_UWB_JAC;
                    end
                end

                S_UWB_JAC: begin
                    mul_a <= dx_inv_reg;
                    mul_b <= inv_var_uwb_q16;
                    mul_vld <= 1;
                    st <= S_UWB_JAC1;
                end

                S_UWB_JAC1: begin
                    mul_vld <= 0;
                    if (mul_vld_o) begin
                        jac_ix_reg <= mul_y;
                        mul_a <= dy_inv_reg;
                        mul_b <= inv_var_uwb_q16;
                        mul_vld <= 1;
                        st <= S_UWB_JAC2;
                    end
                end

                S_UWB_JAC2: begin
                    mul_vld <= 0;
                    if (mul_vld_o) begin
                        jac_iy_reg <= mul_y;
                        acc_us <= 0;
                        acc_step <= 0;
                        st <= S_ACC_START;
                    end
                end

                S_LM_DAMP: begin
                    H_ii_11 <= H_ii_11 + lm_lambda_q16;
                    H_ii_22 <= H_ii_22 + lm_lambda_q16;
                    st <= S_DONE;
                end

                S_DONE: begin
                    done <= 1;
                    st <= S_IDLE;
                end
            endcase
        end
    end



endmodule
