`timescale 1ns / 1ps
//////////////////////////////////////////////////////////////////////////////////
// Company: 
// Engineer: 
// 
// Create Date: 2025/08/31 13:39:20
// Design Name: 
// Module Name: pdm_tx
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


module pdm_tx(
    input               sysclk,
    input               tx_start_signal,

    output  reg         out_a,
    output  reg         out_b,
    output  reg [4:0]   micro_ctl
);
    
    // 状态定义
    localparam IDLE = 1'b0;
    localparam SEND = 1'b1;
    
    reg state;
    reg [11:0] counter;     // 25kHz方波发射周期计数器
    reg [4:0] wave_count;   // 发送方波数量
    
    // 同步器和边沿检测
    reg trigger_sync1, trigger_sync2;
    reg trigger_prev;
    reg trigger_rise;

    // 复位逻辑
    reg [11:0] rstn_cnt = 0;
    wire rstn;
    assign rstn = rstn_cnt[11];

    // 复位计数器
    always @(posedge sysclk) begin
        if(rstn_cnt[11] == 1'b0)
            rstn_cnt <= rstn_cnt + 1'b1;
    end 
    
    // 同步和上升沿检测
    always @(posedge sysclk) begin
        if(!rstn) begin
            trigger_sync1 <= 1'b0;
            trigger_sync2 <= 1'b0;
            trigger_prev <= 1'b0;
            trigger_rise <= 1'b0;
        end
        else begin
            // 两级同步器
            trigger_sync1 <= tx_start_signal;
            trigger_sync2 <= trigger_sync1;
            // 边沿检测
            trigger_prev <= trigger_sync2;
            trigger_rise <= trigger_sync2 && !trigger_prev;
        end
    end

    // 主状态机
    always @(posedge sysclk) begin
        if(!rstn) begin
            state <= IDLE;
            out_a <= 1'b0;
            out_b <= 1'b0;
            micro_ctl <= 5'b00000;
            counter <= 12'b0;
            wave_count <= 5'b0;
        end
        else begin
            case(state)
                IDLE: begin
                    // 等待触发信号
                    if(trigger_rise) begin
                        state <= SEND;
                        micro_ctl <= 5'b11111;
                        out_a <= 1'b1;  // 开始第一个高电平
                        out_b <= 1'b0;
                        counter <= 12'b0;
                        wave_count <= 5'b0;
                    end
                    else begin
                        // 保持空闲状态
                        out_a <= 1'b0;
                        out_b <= 1'b0;
                        //micro_ctl <= 5'b00000;
                    end
                end
                
                SEND: begin
                    if(counter == 12'd999) begin
                        counter <= 12'b0;

                        if(wave_count < 5'd25) begin
                            // 计数完整波形
                            if(out_a) begin 
                                wave_count <= wave_count + 1'b1;
                                end

                            // 只在没完成前才翻转
                            if(wave_count < 5'd25) begin
                                out_a <= ~out_a;
                                out_b <= ~out_b;
                                end
                        end

                        // 完成 4 个完整波形后，直接归零
                        if(wave_count == 5'd25) begin
                             out_a <= 1'b0;
                             out_b <= 1'b0;
                             state <= IDLE;
                             end
                    end
                    else begin
                        counter <= counter + 1'b1;
                    end
                end
            endcase
        end
    end
endmodule
