// ============================================================================
// img_opt_top.v - AXI-Lite 顶层封装模块
// 支持 W_MAX = 30 的滑动窗口融合
// ============================================================================
(* use_sync_reset = "yes" *)
(* use_clock_enable = "no" *)
module img_opt_top #(parameter W_MAX = 30) (
    // ==================== AXI-Lite 全局信号 ====================
    input  wire        S_AXI_ACLK,
    input  wire        S_AXI_ARESETN,

    // ==================== 写地址通道 ====================
    input  wire [11:0] s_axi_awaddr,
    input  wire        s_axi_awvalid,
    output reg         s_axi_awready,

    // ==================== 写数据通道 ====================
    input  wire [31:0] s_axi_wdata,
    input  wire        s_axi_wvalid,
    output reg         s_axi_wready,

    // ==================== 写响应通道 ====================
    output reg  [1:0]  s_axi_bresp,
    output reg         s_axi_bvalid,
    input  wire        s_axi_bready,

    // ==================== 读地址通道 ====================
    input  wire [11:0] s_axi_araddr,
    input  wire        s_axi_arvalid,
    output reg         s_axi_arready,

    // ==================== 读数据通道 ====================
    output reg  [31:0] s_axi_rdata,
    output reg  [1:0] s_axi_rresp,
    output reg         s_axi_rvalid,
    input  wire        s_axi_rready,

    // ==================== 中断 ====================
    output wire        interrupt
);

    // ========================================================================
    // 控制 / 状态 / 配置寄存器
    // ========================================================================
    reg [31:0] reg_ctrl;
    reg [31:0] reg_status;
    reg [31:0] reg_ix, reg_iy, reg_dt;
    reg [31:0] reg_lm, reg_pe, reg_ms;
    reg [31:0] reg_vc, reg_su, reg_uw;
    reg [31:0] reg_uwb, reg_mi, reg_ss2;
    reg [31:0] reg_inv_dt;
    // ========================================================================
    // BRAM
    localparam VN = W_MAX * 2;
    localparam UN = W_MAX * 4;

    localparam TMEM_WORDS = VN + 3*UN + 16;
    localparam TVLD_WORDS = VN + 2*UN;

    reg [24*TMEM_WORDS - 1:0] pack_data;
    reg [TVLD_WORDS - 1:0]    pack_vld;

    wire [23:0] mem_rdata;
    wire        vld_rdata;
    reg [8:0]   mem_raddr;
    reg [8:0]   vld_raddr;

    wire [8:0] load_addr;

    ram_sync_dp #(.WIDTH(24), .DEPTH(512), .ADDRW(9)) u_top_data (
        .clk(S_AXI_ACLK),
        .we(top_we_r),
        .waddr(top_waddr_r),
        .wdata(top_wdata_r),
        .raddr_a(mem_raddr),
        .rdata_a(mem_rdata),
        .raddr_b(9'd0),
        .rdata_b()
    );

    ram_sync_dp #(.WIDTH(1), .DEPTH(512), .ADDRW(9)) u_top_vld (
        .clk(S_AXI_ACLK),
        .we(top_vwe_r),
        .waddr(top_vld_waddr_r),
        .wdata(top_vld_data_r),
        .raddr_a(vld_raddr),
        .rdata_a(vld_rdata),
        .raddr_b(9'd0),
        .rdata_b()
    );

    reg [31:0] bram_est_xy[0:1];

    // ========================================================================
    // 握手
    // ========================================================================
    wire wr_handshake = s_axi_awvalid && s_axi_wvalid;
    wire rd_handshake = s_axi_arvalid;

    // ========================================================================
    // 写地址解码
    // ========================================================================
    wire wr_is_ctrl = (s_axi_awaddr == 12'h000);
    wire wr_is_dt   = (s_axi_awaddr == 12'h00C);
    wire wr_is_ix   = (s_axi_awaddr == 12'h010);
    wire wr_is_iy   = (s_axi_awaddr == 12'h014);
    wire wr_is_uwb  = (s_axi_awaddr == 12'h018);
    wire wr_is_mi   = (s_axi_awaddr == 12'h01C);

    wire wr_is_vc   = (s_axi_awaddr == 12'h024);
    wire wr_is_su   = (s_axi_awaddr == 12'h028);
    wire wr_is_uw   = (s_axi_awaddr == 12'h02C);
    wire wr_is_lm   = (s_axi_awaddr == 12'h030);
    wire wr_is_ms   = (s_axi_awaddr == 12'h038);
    wire wr_is_pe   = (s_axi_awaddr == 12'h03C);
    wire wr_is_ss2  = (s_axi_awaddr == 12'h040);
    wire wr_is_inv_dt = (s_axi_awaddr == 12'h044);
    // 基站：US 0x050..0x06C，UWB 0x070..0x08C
    wire wr_is_bsu =
        (s_axi_awaddr >= 12'h050) && (s_axi_awaddr <= 12'h06C);
    wire wr_is_bsuw =
        (s_axi_awaddr >= 12'h070) && (s_axi_awaddr <= 12'h08C);

    // 速度：数据 0x100..0x1EC，valid 0x200..0x2EC
    wire wr_is_vel =
        (s_axi_awaddr >= 12'h100) && (s_axi_awaddr <= 12'h1EC);
    wire wr_is_vv =
        (s_axi_awaddr >= 12'h200) && (s_axi_awaddr <= 12'h2EC);

    // US：数据 0x300..0x4DC，valid 0x500..0x6DC，time 0x700..0x8DC
    wire wr_is_us =
        (s_axi_awaddr >= 12'h300) && (s_axi_awaddr <= 12'h4DC);
    wire wr_is_uv =
        (s_axi_awaddr >= 12'h500) && (s_axi_awaddr <= 12'h6DC);
    wire wr_is_ut =
        (s_axi_awaddr >= 12'h700) && (s_axi_awaddr <= 12'h8DC);

    // UWB：数据 0x900..0xADC，valid 0xB00..0xCDC
    wire wr_is_uwb_meas =
        (s_axi_awaddr >= 12'h900) && (s_axi_awaddr <= 12'hADC);
    wire wr_is_uwb_vv =
        (s_axi_awaddr >= 12'hB00) && (s_axi_awaddr <= 12'hCDC);

    // ========================================================================
    // BRAM 索引
    // ========================================================================
    wire [6:0] wr_idx_vel  = (s_axi_awaddr - 12'h100) >> 2;
    wire [6:0] wr_idx_vv   = (s_axi_awaddr - 12'h200) >> 2;
    wire [6:0] wr_idx_us   = (s_axi_awaddr - 12'h300) >> 2;
    wire [6:0] wr_idx_uv   = (s_axi_awaddr - 12'h500) >> 2;
    wire [6:0] wr_idx_ut   = (s_axi_awaddr - 12'h700) >> 2;
    wire [6:0] wr_idx_uwb  = (s_axi_awaddr - 12'h900) >> 2;
    wire [6:0] wr_idx_uwbv = (s_axi_awaddr - 12'hB00) >> 2;
    wire [2:0] wr_idx_bs   = (s_axi_awaddr - 12'h050) >> 2;
    wire top_data_wr =
        wr_is_vel || wr_is_us || wr_is_ut ||
        wr_is_uwb_meas || wr_is_bsu || wr_is_bsuw;

    wire top_vld_wr =
        wr_is_vv || wr_is_uv || wr_is_uwb_vv;

    reg [8:0] top_waddr;
    reg [8:0] top_vld_waddr;
    reg        top_we_r;
    reg        top_vwe_r;
    reg [8:0]  top_waddr_r;
    reg [8:0]  top_vld_waddr_r;
    reg [23:0] top_wdata_r;
    reg        top_vld_data_r;

    always @(*) begin
        if (wr_is_vel)
            top_waddr = wr_idx_vel;
        else if (wr_is_us)
            top_waddr = VN + wr_idx_us;
        else if (wr_is_ut)
            top_waddr = VN + UN + wr_idx_ut;
        else if (wr_is_uwb_meas)
            top_waddr = VN + 2*UN + wr_idx_uwb;
        else if (wr_is_bsu)
            top_waddr = VN + 3*UN + wr_idx_bs;
        else
            top_waddr = VN + 3*UN + 8 + wr_idx_bs;
    end

    always @(*) begin
        if (wr_is_vv)
            top_vld_waddr = wr_idx_vv;
        else if (wr_is_uv)
            top_vld_waddr = VN + wr_idx_uv;
        else
            top_vld_waddr = VN + UN + wr_idx_uwbv;
    end
    // ========================================================================
    // 读地址解码
    // ========================================================================
    wire rd_is_ctrl   = (s_axi_araddr == 12'h000);
    wire rd_is_status = (s_axi_araddr == 12'h004);
    wire rd_is_est_x  = (s_axi_araddr == 12'h090);
    wire rd_is_est_y  = (s_axi_araddr == 12'h094);

    reg [31:0] rdata_comb;
    always @(*) begin
        case (1'b1)
            rd_is_ctrl:   rdata_comb = reg_ctrl;
            rd_is_status: rdata_comb = reg_status;
            rd_is_est_x:  rdata_comb = bram_est_xy[0];
            rd_is_est_y:  rdata_comb = bram_est_xy[1];
            default:      rdata_comb = 32'd0;
        endcase
    end



    // ========================================================================
    // 写状态机
    // ========================================================================
    reg [1:0] ws;

    always @(posedge S_AXI_ACLK or negedge S_AXI_ARESETN) begin
        if (!S_AXI_ARESETN) begin
            ws <= 0;
            s_axi_awready <= 0;
            s_axi_wready <= 0;
            s_axi_bvalid <= 0;
            s_axi_bresp  <= 2'b00;
        end else begin
            case (ws)
                0: if (wr_handshake) begin
                    s_axi_awready <= 1;
                    s_axi_wready <= 1;
                    ws <= 1;
                end

                1: begin
                    s_axi_awready <= 0;
                    s_axi_wready <= 0;
                    s_axi_bvalid <= 1;
                    s_axi_bresp  <= 2'b00;
                    ws <= 2;
                end

                2: if (s_axi_bready) begin
                    s_axi_bvalid <= 0;
                    ws <= 0;
                end
            endcase
        end
    end

    // ========================================================================
    // 写数据更新
    // ========================================================================
    always @(posedge S_AXI_ACLK) begin
        top_we_r   <= 1'b0;
        top_vwe_r  <= 1'b0;

        if (wr_handshake) begin
            if (wr_is_ctrl)    reg_ctrl[0] <= s_axi_wdata[0];
            if (wr_is_ix)      reg_ix <= s_axi_wdata;
            if (wr_is_iy)      reg_iy <= s_axi_wdata;
            if (wr_is_dt)      reg_dt <= s_axi_wdata;
            if (wr_is_mi)      reg_mi <= s_axi_wdata;
            if (wr_is_lm)      reg_lm <= s_axi_wdata;
            if (wr_is_pe)      reg_pe <= s_axi_wdata;
            if (wr_is_ms)      reg_ms <= s_axi_wdata;
            if (wr_is_vc)      reg_vc <= s_axi_wdata;
            if (wr_is_su)      reg_su <= s_axi_wdata;
            if (wr_is_uw)      reg_uw <= s_axi_wdata;
            if (wr_is_uwb)     reg_uwb <= s_axi_wdata;
            if (wr_is_ss2)     reg_ss2 <= s_axi_wdata;

            /* 新加这一行 */
            if (wr_is_inv_dt)  reg_inv_dt <= s_axi_wdata;

            if (top_data_wr) begin
                top_we_r      <= 1'b1;
                top_waddr_r   <= top_waddr;
                top_wdata_r   <= s_axi_wdata[23:0];
            end

            if (top_vld_wr) begin
                top_vwe_r       <= 1'b1;
                top_vld_waddr_r <= top_vld_waddr;
                top_vld_data_r  <= s_axi_wdata[0];
            end
        end
    end

    // ========================================================================
    // 读状态机
    // ========================================================================
    reg [1:0] rs;

    always @(posedge S_AXI_ACLK or negedge S_AXI_ARESETN) begin
        if (!S_AXI_ARESETN) begin
            rs <= 0;
            s_axi_arready <= 0;
            s_axi_rvalid <= 0;
            s_axi_rresp  <= 2'b00;
        end else begin
            case (rs)
                0: if (rd_handshake) begin
                    s_axi_arready <= 1;
                    rs <= 1;
                end

                1: begin
                    s_axi_arready <= 0;
                    s_axi_rvalid <= 1;
                    s_axi_rdata <= rdata_comb;
                    s_axi_rresp  <= 2'b00;
                    rs <= 2;
                end

                2: if (s_axi_rready) begin
                    s_axi_rvalid <= 0;
                    rs <= 0;
                end
            endcase
        end
    end

    // ========================================================================
    // 核心配置
    // ========================================================================
    reg start_pulse;

    reg start_cmd;
    reg [2:0] load_st;
    reg [8:0] load_cnt;
    reg [8:0] vld_cnt;

    always @(posedge S_AXI_ACLK or negedge S_AXI_ARESETN) begin
        if (!S_AXI_ARESETN) begin
            start_cmd <= 0;
        end else if (wr_handshake && wr_is_ctrl && s_axi_wdata[0]) begin
            start_cmd <= 1;
        end else begin
            start_cmd <= 0;
        end
    end

    always @(posedge S_AXI_ACLK or negedge S_AXI_ARESETN) begin
        if (!S_AXI_ARESETN) begin
            load_st    <= 0;
            load_cnt   <= 0;
            vld_cnt    <= 0;
            mem_raddr  <= 0;
            vld_raddr  <= 0;
            pack_data  <= 0;
            pack_vld   <= 0;
            start_pulse <= 0;
        end else begin
            start_pulse <= 0;
            case (load_st)
                0: if (start_cmd) begin
                       load_cnt <= 0;
                       vld_cnt  <= 0;
                       load_st  <= 1;
                   end

                1: begin
                       mem_raddr <= load_cnt;
                       load_st   <= 2;
                   end

                2: begin
                       load_st <= 3;
                   end

                3: begin
                       pack_data <= (pack_data << 24) | mem_rdata;
                       if (load_cnt == TMEM_WORDS - 1) begin
                           load_st <= 4;
                       end else begin
                           load_cnt <= load_cnt + 1;
                           load_st  <= 1;
                       end
                   end

                4: begin
                       vld_raddr <= vld_cnt;
                       load_st   <= 5;
                   end

                5: begin
                       load_st <= 6;
                   end

                6: begin
                       pack_vld <= (pack_vld << 1) | vld_rdata;
                       if (vld_cnt == TVLD_WORDS - 1) begin
                           load_st <= 7;
                       end else begin
                           vld_cnt <= vld_cnt + 1;
                           load_st <= 4;
                       end
                   end

                7: begin
                       start_pulse <= 1;
                       load_st     <= 0;
                   end
            endcase
        end
    end

    wire [4:0] window_size = reg_mi[4:0];
    wire [3:0] max_iter    = reg_mi[8:5];
    wire use_uwb_en        = reg_uwb[0];

    // ========================================================================
    // 打包总线（按 W_MAX 推导位宽）
    // ========================================================================
    wire signed [24 * W_MAX * 2 - 1:0] mv_p;
    wire [W_MAX * 2 - 1:0] mvv_p;

    wire signed [24 * W_MAX * 4 - 1:0] mux_p;
    wire signed [24 * W_MAX * 4 - 1:0] mut_p;
    wire [W_MAX * 4 - 1:0] muv_p;

    wire signed [24 * W_MAX * 4 - 1:0] muw_p;
    wire [W_MAX * 4 - 1:0] muwv_p;

    wire signed [24 * 8 - 1:0] bsu_p;
    wire signed [24 * 8 - 1:0] bsuw_p;

    genvar g;
    generate
        for (g = 0; g < W_MAX*2; g = g + 1) begin
            assign mv_p[g*24+:24] =
                pack_data[(TMEM_WORDS - 1 - g)*24 +: 24];
            assign mvv_p[g] =
                pack_vld[TVLD_WORDS - 1 - g];
        end

        for (g = 0; g < W_MAX*4; g = g + 1) begin
            assign mux_p[g*24+:24] =
                pack_data[(TMEM_WORDS - 1 - (VN + g))*24 +: 24];
            assign mut_p[g*24+:24] =
                pack_data[(TMEM_WORDS - 1 - (VN + UN + g))*24 +: 24];
            assign muv_p[g] =
                pack_vld[TVLD_WORDS - 1 - (VN + g)];
            assign muw_p[g*24+:24] =
                pack_data[(TMEM_WORDS - 1 - (VN + 2*UN + g))*24 +: 24];
            assign muwv_p[g] =
                pack_vld[TVLD_WORDS - 1 - (VN + UN + g)];
        end

        for (g = 0; g < 8; g = g + 1) begin
            assign bsu_p[g*24+:24] =
                pack_data[(TMEM_WORDS - 1 - (VN + 3*UN + g))*24 +: 24];
            assign bsuw_p[g*24+:24] =
                pack_data[(TMEM_WORDS - 1 - (VN + 3*UN + 8 + g))*24 +: 24];
        end
    endgenerate

    // ========================================================================
    // img_opt_core 实例
    // ========================================================================
    wire core_busy, core_done;
    wire core_est_valid, core_solver_fail, core_converged;
    wire [7:0] core_iter, core_iter_used;
    wire signed [23:0] core_x, core_y;

    img_opt_core #(.W_MAX(W_MAX)) u_core (
        .clk(S_AXI_ACLK),
        .rst_n(S_AXI_ARESETN),
        .start(start_pulse),
        .initial_x(reg_ix[23:0]),
        .initial_y(reg_iy[23:0]),
        .dt_default(reg_dt[23:0]),
        .inv_dt(reg_inv_dt[23:0]),
        .n_total(reg_mi[23:0]),
        .lm_lambda(reg_lm[23:0]),
        .pivot_eps(reg_pe[23:0]),
        .max_step(reg_ms[23:0]),
        .stop_step2(reg_ss2[23:0]),
        .v_coeff(reg_vc[23:0]),
        .sigma_us(reg_su[23:0]),
        .sigma_uwb(reg_uw[23:0]),
        .window_size(window_size),
        .max_iter(max_iter),
        .use_uwb(use_uwb_en),
        .meas_vel_pack(mv_p),
        .meas_vel_valid_pack(mvv_p),
        .meas_us_xy_pack(mux_p),
        .meas_us_time_pack(mut_p),
        .meas_us_valid_pack(muv_p),
        .meas_uwb_xy_pack(muw_p),
        .meas_uwb_valid_pack(muwv_p),
        .bs_us_pack(bsu_p),
        .bs_uwb_pack(bsuw_p),
        .est_x(core_x),
        .est_y(core_y),
        .est_valid(core_est_valid),
        .any_solver_fail(core_solver_fail),
        .converged(core_converged),
        .iter_used(core_iter_used),
        .iter_count(core_iter),
        .busy(core_busy),
        .done(core_done)
    );

    // ========================================================================
    // 状态回写
    // ========================================================================
    always @(posedge S_AXI_ACLK or negedge S_AXI_ARESETN) begin
        if (!S_AXI_ARESETN) begin
            reg_ctrl[1] <= 0;
            reg_ctrl[2] <= 0;
            reg_status <= 32'ha1000000;
            bram_est_xy[0] <= 0;
            bram_est_xy[1] <= 0;
        end else begin
            reg_ctrl[2] <= core_busy;

            if (start_cmd || start_pulse) begin
                reg_ctrl[1] <= 0;
                reg_status <= 32'ha1000000;
            end else if (core_done) begin
                reg_ctrl[1] <= 1;
                reg_status <= {8'ha1, core_iter_used, 5'b0, core_converged,
                               core_solver_fail, core_est_valid, core_iter};
                bram_est_xy[0] <= {{8{core_x[23]}}, core_x};
                bram_est_xy[1] <= {{8{core_y[23]}}, core_y};
            end
        end
    end

    // ========================================================================
    // 中断脉冲
    // ========================================================================
    reg [3:0] int_cnt;

    always @(posedge S_AXI_ACLK or negedge S_AXI_ARESETN) begin
        if (!S_AXI_ARESETN)
            int_cnt <= 0;
        else if (core_done)
            int_cnt <= 15;
        else if (int_cnt != 0)
            int_cnt <= int_cnt - 1;
    end

    assign interrupt = (int_cnt != 0);

endmodule
