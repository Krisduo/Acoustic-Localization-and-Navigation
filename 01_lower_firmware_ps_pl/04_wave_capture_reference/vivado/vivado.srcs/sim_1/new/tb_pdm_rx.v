`timescale 1ns / 1ps
//////////////////////////////////////////////////////////////////////////////////
// Company: 
// Engineer: 
// 
// Create Date: 2025/08/18 16:39:20
// Design Name: 
// Module Name: tb_pdm_rx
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


`timescale 1ns / 1ps

module tb_pdm_rx();

    // 输入
    reg         sysclk;
    reg         pdm_rx;
    
    // 输出
    wire        uwb_tx_PA11;
    wire        uwb_tx_PA9;
    wire        pdm_clk;
    wire [31:0] addrb_wr;
    wire [3:0]  web;
    wire signed [31:0] wr_data;
    wire        intr;
    wire        bram_en;
    wire        bram_rst;
    
    // 时钟参数
    parameter CLK_PERIOD = 20;  // 50MHz时钟周期为20ns
    
    // 实例化被测模块
    pdm_rx uut (
        .sysclk(sysclk),
        .pdm_rx(pdm_rx),
        .uwb_tx_PA11(uwb_tx_PA11),
        .uwb_tx_PA9(uwb_tx_PA9),
        .pdm_clk(pdm_clk),
        .addrb_wr(addrb_wr),
        .web(web),
        .wr_data(wr_data),
        .intr(intr),
        .bram_en(bram_en),
        .bram_rst(bram_rst)
    );
    
    // 生成系统时钟
    initial begin
        sysclk = 0;
        forever #(CLK_PERIOD/2) sysclk = ~sysclk;
    end
    
    // 测试序列
    initial begin
        // 初始化输入
        pdm_rx = 0;
        
        // 等待复位完成
        #1000;
        
        // 生成PDM数据流 - 这里使用简单的方波模式
        // 在实际测试中，您可能需要更复杂的PDM模式
        forever begin
            // 生成一些PDM脉冲
            repeat(100) begin
                @(posedge pdm_clk);
                pdm_rx = $random % 2;  // 随机生成0或1
            end
            
            // 暂停一段时间
            #1000;
        end
    end
    
    // 监控输出
    initial begin
        $display("Time\t\tintr\taddrb_wr\tbram_en");
        $monitor("%t\t%b\t%d\t%b", $time, intr, addrb_wr, bram_en);
    end
    
    // 停止条件
    initial begin
        // 运行足够长时间以确保BRAM被填满
        #5000000;
        
        $display("Test completed");
        $finish;
    end
    
    // 记录波形文件（用于调试）
    // initial begin
    //     $dumpfile("tb_pdm_rx.vcd");
    //     $dumpvars(0, tb_pdm_rx);
    // end

endmodule
