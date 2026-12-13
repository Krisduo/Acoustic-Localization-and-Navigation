`timescale 1ns / 1ps
//////////////////////////////////////////////////////////////////////////////////
// Company: 
// Engineer: 
// 
// Create Date: 2025/08/13 16:52:39
// Design Name: 
// Module Name: pdm_rx
// Project Name: 
// Target Devices: 
// Tool Versions: 
// Description: 
// 
// Dependencies: 
// 
// Revision:
// Revision 0.01 - File Created
// Additional Comments:
// 
//////////////////////////////////////////////////////////////////////////////////


module pdm_rx(  
    input   wire    sysclk,
    input   wire    pdm_rx,
    input   wire    rx_start_signal,
    output  reg     pdm_clk,

    // === BRAM_PORTB ===
    output  wire                bram_clk,     
    output  reg         [31:0]  addrb_wr,
    output  reg         [3:0]   web,
    output  reg signed  [31:0]  wr_data,
    output  reg                 intr,
    output  reg                 bram_en,
    output  wire                bram_rst

); 
    
    localparam CLK_DIV  = 5;       // 1MHz时钟分频系数 (50MHz/(1MHz*2))  25--1MHz  12--2.083MHz   8--3.125MHZ  6--4.167MHz 5 -- 5MHZ
    //localparam BRAM_DEPTH   = 131072;   // 存储数量32576*4 。0.2s
    localparam BRAM_DEPTH   = 62500;    // 0.1s: 15625 samples * 4 bytes
    localparam DELAY_50MS = 5000000;    // 50ms延时计数值 (50MHz * 0.05s = 2,500,000)
    localparam PULSE_WIDTH = 100;       // 脉冲宽度 (100个时钟周期 = 2us @50MHz)
    
    

    //PDM数据接收
    reg signed [1:0] data_capture;
    reg cic_en;
    reg capture_en;
    reg [2:0] pdm_sync; // 三级同步器

    //PCM数据转换
    wire signed [23:0] data_pcm;
    wire data_pcm_valid;

    //cic滤波
    wire cic_s_tready;
    wire    cic_m_tvalid;
    wire    signed    [23:0]    cic_m_data;

    //补偿滤波
    wire    comp_s_tready;
    wire    comp_m_tvalid;
    wire    signed    [39:0]    comp_m_data;

    //带通滤波
    wire    bp_s_tready;
    wire    bp_m_tvalid;
    wire    signed    [47:0]    bp_m_data;

    //bram配置
    reg     wr_bram_done;
    
    // 50ms延时控制信号（上电延时）
    reg [22:0] delay_cnt;        // 延时计数器，22位可以计数到4,194,303
    reg delay_done;              // 延时完成标志，上电后50ms置位

    // rx_start_signal边沿检测
    reg [2:0] rx_sync;       // rx_start_signal同步器
    wire rx_posedge;         // rx_start_signal上升沿检测
    
    wire rstn;      //内部复位信号
    
    // 状态机定义 - 使用传统Verilog语法
    localparam [2:0] IDLE = 3'b000,           // 空闲状态
                     WAIT_START = 3'b001,     // 等待启动信号
                     RECEIVING = 3'b010,      // 接收数据状态
                     DATA_DONE = 3'b011,      // 数据完成状态
                     SEND_COMPLETE = 3'b100;   // 发送完成脉冲状态
    
    reg [2:0] current_state, next_state;

    assign bram_clk = sysclk;
    assign bram_rst = ~rstn;
     
    //同步计数器实现复位
    reg [11:0] rstn_cnt = 0;//上电后延迟复位  
    
    reg [31:0]cnt;
    always@(posedge sysclk or negedge rstn)begin
        if(!rstn)begin
            cnt <= 0;
        end 
        else begin
            if(rx_posedge)begin
                cnt <= 0;
            end
            else begin
                cnt <= cnt + 1;
            end
        end
    end
    

    assign rstn = rstn_cnt[11];//延迟复位设计，用计数器的高bit控制复位
    always @(posedge sysclk )begin
        if(rstn_cnt[11] == 1'b0)
            rstn_cnt <= rstn_cnt + 1'b1;
        else 
            rstn_cnt <= rstn_cnt;
    end

    // ====================== PDM时钟生成 ======================
    reg [7:0] clk_div_cnt;
    always @(posedge sysclk or negedge rstn) begin
        if(!rstn) begin
            clk_div_cnt <= 0;
            pdm_clk <= 0;
        end 
        else begin
            if(clk_div_cnt == CLK_DIV-1) begin
                clk_div_cnt <= 0;
                pdm_clk <= ~pdm_clk;
            end 
            else begin
                clk_div_cnt <= clk_div_cnt + 1;
                pdm_clk <= pdm_clk;
            end
        end
     end 

   // PDM同步器处理亚稳态
    always @(posedge sysclk or negedge rstn) begin
        if(!rstn) 
            pdm_sync <= 3'b000;
        else 
            pdm_sync <= {pdm_sync[1:0], pdm_rx};
    end 

    // ================= rx_start_signal同步器和边沿检测 =================
    always @(posedge sysclk or negedge rstn) begin
        if(!rstn) 
            rx_sync <= 3'b000;
        else 
            rx_sync <= {rx_sync[1:0], rx_start_signal};
    end 
    
    assign rx_posedge = (rx_sync[2:1] == 2'b01); // 检测上升沿

    // ================= 上电后50ms延时控制 =================
    always @(posedge sysclk or negedge rstn) begin
        if (!rstn) begin
            delay_cnt <= 23'b0;
            delay_done <= 1'b0;
        end
        else if (!delay_done && delay_cnt < DELAY_50MS - 1) begin
            delay_cnt <= delay_cnt + 1'b1;
        end
        else if (!delay_done && delay_cnt >= DELAY_50MS - 1) begin
            delay_done <= 1'b1;
            delay_cnt <= delay_cnt;
        end
        else begin
            delay_cnt <= delay_cnt;
            delay_done <= delay_done;
        end
    end

    // ================= 状态机控制 =================
    // 状态机时序逻辑
    always @(posedge sysclk or negedge rstn) begin
        if (!rstn) begin
            current_state <= IDLE;
        end
        else begin
            current_state <= next_state;
        end
    end
    
    // 状态机组合逻辑
    always @(*) begin
        case (current_state)
            IDLE: begin
                if (delay_done)
                    next_state = WAIT_START;
                else
                    next_state = IDLE;
            end
            
            WAIT_START: begin
                if (rx_posedge)
                    next_state = RECEIVING;
                else
                    next_state = WAIT_START;
            end
            
            RECEIVING: begin
                if (wr_bram_done)
                    next_state = DATA_DONE;
                else
                    next_state = RECEIVING;
            end
            
            DATA_DONE: begin
                next_state = SEND_COMPLETE;
            end
            
            SEND_COMPLETE: begin
                    next_state = WAIT_START;  
            end
            
            default: next_state = IDLE;
        endcase
    end

    // ================= CIC稳定控制 =================
    reg [15:0] cic_stable_cnt;
    reg cic_stable;
    reg [15:0] data_drop_cnt;
    reg data_valid_flag;
    
    // CIC稳定延迟
    always @(posedge sysclk or negedge rstn) begin
        if (!rstn) begin
            cic_stable_cnt <= 0;
            cic_stable <= 0;
        end
        else if (current_state == RECEIVING && !cic_stable && cic_stable_cnt < 16'd2000) begin
            cic_stable_cnt <= cic_stable_cnt + 1;
        end
        else if (current_state == RECEIVING) begin
            cic_stable <= 1;
        end
        else if (current_state == WAIT_START) begin
            // 重新开始接收时重置稳定状态
            cic_stable_cnt <= 0;
            cic_stable <= 0;
        end
    end
    
    // 数据丢弃计数
    always @(posedge sysclk or negedge rstn) begin
        if (!rstn) begin
            data_drop_cnt <= 0;
            data_valid_flag <= 0;
        end
        else if (current_state == RECEIVING && cic_m_tvalid && cic_stable && !data_valid_flag) begin
            if (data_drop_cnt < 16'd200) begin
                data_drop_cnt <= data_drop_cnt + 1;
            end
            else begin
                data_valid_flag <= 1;
            end
        end
        else if (current_state == WAIT_START) begin
            // 重新开始接收时重置数据有效标志
            data_drop_cnt <= 0;
            data_valid_flag <= 0;
        end
    end

    // ================= PDM数据接收 =================
    always @(posedge sysclk or negedge rstn) begin
        if (!rstn) begin
            data_capture <= 0;
            capture_en <= 0;
            cic_en <= 0;
        end
        else begin
            if (current_state == RECEIVING && cic_stable) begin
                capture_en <= (clk_div_cnt == CLK_DIV-1) && pdm_clk;
                if (capture_en) begin
                    data_capture <= (pdm_sync[2] == 1'b1) ? 2'sd1 : -2'sd1;
                    cic_en <= 1'b1; 
                end
                else begin
                    data_capture <= data_capture;
                    cic_en <= 1'b0;
                end
            end
            else begin
                cic_en <= 1'b0;
            end
        end
    end
    
    // 数据有效信号
    assign data_pcm_valid = bp_m_tvalid && data_valid_flag && cic_stable && (current_state == RECEIVING);
    assign data_pcm = bp_m_data[42:19]; //取24位数据

    // ================= BRAM数据写入 =================
    always @(posedge sysclk or negedge rstn) begin
        if (!rstn) begin
            wr_bram_done <= 1'b0;
        end 
        else if (current_state == RECEIVING && addrb_wr >= BRAM_DEPTH - 4) begin
            wr_bram_done <= 1'b1;
        end
        else if (current_state == WAIT_START) begin
            // 重新开始接收时重置写入完成标志
            wr_bram_done <= 1'b0;
        end
    end

    always @(posedge sysclk or negedge rstn) begin
        if (!rstn) begin
            web <= 'b0;
            addrb_wr <= 'b0;
            wr_data <= 'b0;
            bram_en <= 'b0;
        end
        else if (current_state == RECEIVING && data_pcm_valid && addrb_wr < BRAM_DEPTH && !wr_bram_done) begin
            bram_en <= 1'b1;
            web <= 4'b1111;
            wr_data <= {data_pcm, 8'b0};
            addrb_wr <= addrb_wr + 32'd4;
        end
        else if (current_state == RECEIVING && !data_pcm_valid && addrb_wr < BRAM_DEPTH && !wr_bram_done) begin
            bram_en <= 1'b0;
            web <= web;
            wr_data <= 'b0;
            addrb_wr <= addrb_wr;
        end
        else if (current_state == WAIT_START) begin
            // 重新开始接收时重置BRAM地址
            bram_en <= 1'b0;
            web <= 4'b0000;
            wr_data <= 'b0;
            addrb_wr <= 'b0;
        end
        else begin
            bram_en <= 1'b0;
            web <= 4'b0000;
            wr_data <= 'b0;
            addrb_wr <= addrb_wr;
        end
    end
    
    // 中断信号控制
    always @(posedge sysclk or negedge rstn) begin
        if (!rstn) begin
            intr <= 1'b0;
        end
        else if (current_state == SEND_COMPLETE) begin
            intr <= 1'b1; 
        end
        else begin
            intr <= 1'b0;
        end
    end

    //cic滤波
    cic_compiler_0 cic_compiler_inst0 (
        .aclk(sysclk),                              
        .s_axis_data_tdata(data_capture),    
        .s_axis_data_tvalid(cic_en),  
        .s_axis_data_tready(cic_s_tready),  
        .m_axis_data_tdata(cic_m_data),    
        .m_axis_data_tvalid(cic_m_tvalid)  
    );

    //补偿滤波
    fir_compiler_comp_0 fir_compiler_comp_inst0 (
        .aclk(sysclk),                              
        .s_axis_data_tdata(cic_m_data),    
        .s_axis_data_tvalid(cic_m_tvalid),  
        .s_axis_data_tready(comp_s_tready),  
        .m_axis_data_tdata(comp_m_data),    
        .m_axis_data_tvalid(comp_m_tvalid) 
    );

    //带通滤波
    fir_compiler_bandpass_0 fir_compiler_bandpass_inst0(
        .aclk(sysclk),                              
        .s_axis_data_tdata(comp_m_data[39:16]),    
        .s_axis_data_tvalid(comp_m_tvalid),  
        .s_axis_data_tready(bp_s_tready),  
        .m_axis_data_tdata(bp_m_data),    
        .m_axis_data_tvalid(bp_m_tvalid)
    );
    
endmodule
