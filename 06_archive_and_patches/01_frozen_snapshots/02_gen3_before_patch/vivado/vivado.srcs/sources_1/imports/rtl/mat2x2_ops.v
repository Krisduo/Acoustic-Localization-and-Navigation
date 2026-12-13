`timescale 1ns / 1ps

module mul_pipe_32x32 (
    input  wire clk,
    input  wire rst_n,
    input  wire valid_in,
    input  wire signed [31:0] a,
    input  wire signed [31:0] b,
    output reg  valid_out,
    output reg  signed [31:0] y,
    output wire signed [63:0] full_prod
);

    reg signed [63:0] prod;
    reg valid_in_r;

    assign full_prod = prod;

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            prod       <= 0;
            valid_in_r <= 0;
            valid_out  <= 0;
            y          <= 0;
        end else begin
            prod       <= $signed(a) * $signed(b);
            y          <= (prod + 32'h00008000) >>> 16;
            valid_in_r <= valid_in;
            valid_out  <= valid_in_r;
        end
    end

endmodule

module solve2x2_vec #(
    parameter NR_ITER = 32
)(
    input wire clk,
    input wire rst_n,
    input wire valid_in,

    input wire signed [23:0] a11, a12, a21, a22,
    input wire signed [23:0] b1,  b2,
    input wire signed [23:0] pivot_eps,

    output reg valid_out,
    output wire ok,
    output reg signed [23:0] x1,
    output reg signed [23:0] x2
);

    localparam S_IDLE=0,
               S_DET1=1, S_DET1_W=2, S_DET2_W=3,
               S_CHECK=4, S_DAMP=5,
               S_NUM1A=6, S_NUM1A_W=7, S_NUM1B_W=8,
               S_NUM2A=9, S_NUM2A_W=10, S_NUM2B_W=11,
               S_NR_INIT=12, S_NR_START=13, S_NR1_W=14, S_NR2_W=15,
               S_X1A=16, S_X1A_W=17, S_X2A_W=18, S_X2A_W2=19,
               S_DONE=20;

    reg [4:0] st;

    reg signed [31:0] a11_r, a12_r, a21_r, a22_r;
    reg signed [31:0] b1_r,  b2_r;

    reg signed [63:0] p_tmp64;
    reg signed [63:0] det_full;
    reg signed [63:0] num1_full;
    reg signed [63:0] num2_full;

    wire signed [31:0] det_q16  = det_full[47:16];
    wire signed [31:0] num1_q16 = num1_full[47:16];
    wire signed [31:0] num2_q16 = num2_full[47:16];

    reg signed [31:0] inv_det_reg;
    reg signed [31:0] nr_prod;
    reg [4:0]         nr_cnt;
    reg [2:0]         damp_cnt;
    reg signed [31:0] x1_reg, x2_reg;
    reg signed [23:0] x1_out, x2_out;
    reg               ok_reg;

    reg mul_vld;
    reg signed [31:0] mul_a;
    reg signed [31:0] mul_b;
    wire mul_vld_o;
    wire signed [31:0] mul_y;
    wire signed [63:0] mul_full;

    mul_pipe_32x32 u_mul (
        .clk(clk),
        .rst_n(rst_n),
        .valid_in(mul_vld),
        .a(mul_a),
        .b(mul_b),
        .valid_out(mul_vld_o),
        .y(mul_y),
        .full_prod(mul_full)
    );

    wire signed [31:0] det_abs_q =
        det_q16[31] ? -det_q16 : det_q16;

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            st          <= S_IDLE;
            valid_out   <= 0;
            ok_reg      <= 1;
            mul_vld     <= 0;
            mul_a       <= 0;
            mul_b       <= 0;
            p_tmp64     <= 0;
            det_full    <= 0;
            num1_full   <= 0;
            num2_full   <= 0;
            inv_det_reg <= 0;
            nr_prod     <= 0;
            nr_cnt      <= 0;
            damp_cnt    <= 0;
            x1_reg      <= 0;
            x2_reg      <= 0;
            x1_out      <= 0;
            x2_out      <= 0;
        end else begin
            case (st)

            S_IDLE: begin
                valid_out <= 0;
                if (valid_in) begin
                    a11_r <= {{8{a11[23]}}, a11};
                    a12_r <= {{8{a12[23]}}, a12};
                    a21_r <= {{8{a21[23]}}, a21};
                    a22_r <= {{8{a22[23]}}, a22};
                    b1_r  <= {{8{b1[23]}},  b1};
                    b2_r  <= {{8{b2[23]}},  b2};
                    nr_cnt   <= 0;
                    damp_cnt <= 0;
                    st <= S_DET1;
                end
            end

            S_DET1: begin
                mul_a    <= a11_r;
                mul_b    <= a22_r;
                mul_vld  <= 1;
                st <= S_DET1_W;
            end

            S_DET1_W: begin
                mul_vld <= 0;
                if (mul_vld_o) begin
                    p_tmp64 <= mul_full;
                    mul_a   <= a12_r;
                    mul_b   <= a21_r;
                    mul_vld <= 1;
                    st <= S_DET2_W;
                end
            end

            S_DET2_W: begin
                mul_vld <= 0;
                if (mul_vld_o) begin
                    det_full <= p_tmp64 - mul_full;
                    st <= S_CHECK;
                end
            end

            S_CHECK: begin
                if (det_abs_q <= pivot_eps)
                    st <= S_DAMP;
                else
                    st <= S_NUM1A;
            end

            S_DAMP: begin
                if (damp_cnt >= 3'd4) begin
                    x1_out <= 0;
                    x2_out <= 0;
                    ok_reg <= 0;
                    st <= S_DONE;
                end else begin
                    damp_cnt <= damp_cnt + 1;
                    a11_r    <= a11_r + {{8{pivot_eps[23]}}, pivot_eps};
                    a22_r    <= a22_r + {{8{pivot_eps[23]}}, pivot_eps};
                    st <= S_DET1;
                end
            end

            S_NUM1A: begin
                mul_a   <= b1_r;
                mul_b   <= a22_r;
                mul_vld <= 1;
                st <= S_NUM1A_W;
            end

            S_NUM1A_W: begin
                mul_vld <= 0;
                if (mul_vld_o) begin
                    p_tmp64 <= mul_full;
                    mul_a   <= b2_r;
                    mul_b   <= a12_r;
                    mul_vld <= 1;
                    st <= S_NUM1B_W;
                end
            end

            S_NUM1B_W: begin
                mul_vld <= 0;
                if (mul_vld_o) begin
                    num1_full <= p_tmp64 - mul_full;
                    mul_a     <= a11_r;
                    mul_b     <= b2_r;
                    mul_vld   <= 1;
                    st <= S_NUM2A_W;
                end
            end

            S_NUM2A_W: begin
                mul_vld <= 0;
                if (mul_vld_o) begin
                    p_tmp64 <= mul_full;
                    mul_a   <= a21_r;
                    mul_b   <= b1_r;
                    mul_vld <= 1;
                    st <= S_NUM2B_W;
                end
            end

            S_NUM2B_W: begin
                mul_vld <= 0;
                if (mul_vld_o) begin
                    num2_full <= p_tmp64 - mul_full;
                    st <= S_NR_INIT;
                end
            end

            S_NR_INIT: begin
                if (det_abs_q > 32'd65536) begin
                    if (det_abs_q[31])      inv_det_reg <= 32'd2;
                    else if (det_abs_q[30]) inv_det_reg <= 32'd4;
                    else if (det_abs_q[29]) inv_det_reg <= 32'd8;
                    else if (det_abs_q[28]) inv_det_reg <= 32'd16;
                    else if (det_abs_q[27]) inv_det_reg <= 32'd32;
                    else if (det_abs_q[26]) inv_det_reg <= 32'd64;
                    else if (det_abs_q[25]) inv_det_reg <= 32'd128;
                    else if (det_abs_q[24]) inv_det_reg <= 32'd256;
                    else if (det_abs_q[23]) inv_det_reg <= 32'd512;
                    else if (det_abs_q[22]) inv_det_reg <= 32'd1024;
                    else if (det_abs_q[21]) inv_det_reg <= 32'd2048;
                    else if (det_abs_q[20]) inv_det_reg <= 32'd4096;
                    else if (det_abs_q[19]) inv_det_reg <= 32'd8192;
                    else if (det_abs_q[18]) inv_det_reg <= 32'd16384;
                    else if (det_abs_q[17]) inv_det_reg <= 32'd32768;
                    else                    inv_det_reg <= 32'd65536;
                end else begin
                    inv_det_reg <= 32'd65536;
                end
                nr_cnt <= 0;
                st <= S_NR_START;
            end

            S_NR_START: begin
                mul_a <= det_q16;
                mul_b <= inv_det_reg;
                mul_vld <= 1;
                st <= S_NR1_W;
            end

            S_NR1_W: begin
                mul_vld <= 0;
                if (mul_vld_o) begin
                    nr_prod <= mul_y;
                    mul_a   <= inv_det_reg;
                    mul_b   <= $signed(32'h00020000) - mul_y;
                    mul_vld <= 1;
                    st <= S_NR2_W;
                end
            end

            S_NR2_W: begin
                mul_vld <= 0;
                if (mul_vld_o) begin
                    inv_det_reg <= mul_y;
                    if (nr_cnt == NR_ITER - 1)
                        st <= S_X1A;
                    else begin
                        nr_cnt <= nr_cnt + 1;
                        st <= S_NR_START;
                    end
                end
            end

            S_X1A: begin
                mul_a <= num1_q16;
                mul_b <= inv_det_reg;
                mul_vld <= 1;
                st <= S_X1A_W;
            end

            S_X1A_W: begin
                mul_vld <= 0;
                if (mul_vld_o) begin
                    x1_reg <= mul_y;
                    mul_a  <= num2_q16;
                    mul_b  <= inv_det_reg;
                    mul_vld <= 1;
                    st <= S_X2A_W;
                end
            end

            S_X2A_W: begin
                mul_vld <= 0;
                if (mul_vld_o) begin
                    x2_reg <= mul_y;
                    x1_out <= $signed(($signed(x1_reg) + 32'sd8) >>> 4);
                    st <= S_X2A_W2;
                end
            end

            S_X2A_W2: begin
                x2_out <= $signed(($signed(x2_reg) + 32'sd8) >>> 4);
                ok_reg <= 1;
                st <= S_DONE;
            end

            S_DONE: begin
                valid_out <= 1;
                x1 <= x1_out;
                x2 <= x2_out;
                st <= S_IDLE;
            end

            endcase
        end
    end

    assign ok = ok_reg;

endmodule