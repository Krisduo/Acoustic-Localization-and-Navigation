`timescale 1ns/1ps

// State injection isolates the status contract; it does not validate solver numerics.
module test_exp_pl_status;
    reg clk = 0;
    always #5 clk = ~clk;

    reg core_rst_n = 0;
    reg core_start = 0;
    reg [4:0] window_size = 1;
    reg [3:0] max_iter = 4;
    reg signed [23:0] stop_step2 = 16;
    wire signed [23:0] est_x, est_y;
    wire est_valid, any_solver_fail, converged, busy, done;
    wire [7:0] iter_count, iter_used;

    img_opt_core dut_core (
        .clk(clk), .rst_n(core_rst_n), .start(core_start),
        .initial_x(-24'sd4096), .initial_y(24'sd8192),
        .dt_default(24'sd4096), .inv_dt(24'sd4096), .n_total(24'sd1),
        .lm_lambda(24'sd65536), .pivot_eps(24'sd1),
        .max_step(24'sd4096), .stop_step2(stop_step2),
        .v_coeff(24'sd4096), .sigma_us(24'sd4096), .sigma_uwb(24'sd4096),
        .window_size(window_size), .max_iter(max_iter), .use_uwb(1'b0),
        .meas_vel_pack(1440'd0), .meas_vel_valid_pack(60'd0),
        .meas_us_xy_pack(2880'd0), .meas_us_time_pack(2880'd0),
        .meas_us_valid_pack(120'd0), .meas_uwb_xy_pack(2880'd0),
        .meas_uwb_valid_pack(120'd0), .bs_us_pack(192'd0), .bs_uwb_pack(192'd0),
        .est_x(est_x), .est_y(est_y), .est_valid(est_valid),
        .any_solver_fail(any_solver_fail), .converged(converged),
        .iter_used(iter_used), .iter_count(iter_count), .busy(busy), .done(done)
    );

    reg top_rst_n = 0;
    reg [11:0] awaddr = 0, araddr = 0;
    reg [31:0] wdata = 0;
    reg awvalid = 0, wvalid = 0, bready = 0, arvalid = 0, rready = 0;
    wire awready, wready, bvalid, arready, rvalid, interrupt;
    wire [1:0] bresp, rresp;
    wire [31:0] rdata;

    img_opt_top dut_top (
        .S_AXI_ACLK(clk), .S_AXI_ARESETN(top_rst_n),
        .s_axi_awaddr(awaddr), .s_axi_awvalid(awvalid), .s_axi_awready(awready),
        .s_axi_wdata(wdata), .s_axi_wvalid(wvalid), .s_axi_wready(wready),
        .s_axi_bresp(bresp), .s_axi_bvalid(bvalid), .s_axi_bready(bready),
        .s_axi_araddr(araddr), .s_axi_arvalid(arvalid), .s_axi_arready(arready),
        .s_axi_rdata(rdata), .s_axi_rresp(rresp), .s_axi_rvalid(rvalid),
        .s_axi_rready(rready), .interrupt(interrupt)
    );

    reg [8*64-1:0] test_case;
    reg abi_done = 0, abi_fail = 0, abi_converged = 0, abi_valid = 0;
    reg [7:0] abi_used = 0, abi_iter = 0;
    reg [23:0] abi_x = 0, abi_y = 0;

    task tick;
        begin
            @(posedge clk);
            #1;
        end
    endtask

    task require(input condition, input string message);
        begin
            if (condition !== 1'b1)
                $fatal(1, "%s: %s at %0t", test_case, message, $time);
        end
    endtask

    task check_core(input string label_text, input fail_value, input conv_value,
                    input valid_value, input [7:0] used_value, input [7:0] legacy_value);
        begin
            if ({any_solver_fail, converged, est_valid, iter_used, iter_count} !==
                {fail_value, conv_value, valid_value, used_value, legacy_value})
                $fatal(1, "%s: %s: fail/conv/valid/used/legacy=%b/%b/%b/%0d/%0d, expected %b/%b/%b/%0d/%0d",
                       test_case, label_text, any_solver_fail, converged, est_valid,
                       iter_used, iter_count, fail_value, conv_value, valid_value,
                       used_value, legacy_value);
        end
    endtask

    task reset_core;
        begin
            @(negedge clk);
            core_rst_n = 0;
            core_start = 0;
            repeat (3) tick;
            check_core("reset", 0, 0, 0, 0, 0);
            require(busy === 0 && done === 0 && dut_core.iter === 0,
                    "reset must clear busy, done and internal iteration");
            @(negedge clk);
            core_rst_n = 1;
            tick;
            check_core("idle after reset", 0, 0, 0, 0, 0);
        end
    endtask

    task begin_core(input [4:0] nodes, input [3:0] limit_value);
        begin
            @(negedge clk);
            window_size = nodes;
            max_iter = limit_value;
            core_start = 1;
            tick;
            require(busy === 1 && done === 0 && dut_core.iter === 0,
                    "accepted start must begin a fresh solve");
            check_core("accepted start", 0, 0, 0, 0, 0);
            @(negedge clk);
            core_start = 0;
        end
    endtask

    task wait_core_done;
        integer cycles;
        begin : waiting
            for (cycles = 0; cycles < 10000; cycles = cycles + 1) begin
                tick;
                if (done === 1) begin
                    require(busy === 0, "done must release busy");
                    disable waiting;
                end
            end
            $fatal(1, "%s: core timeout, state=%0d phase=%0d", test_case,
                   dut_core.st, dut_core.ph);
        end
    endtask

    task retain_core(input fail_value, input conv_value, input valid_value,
                     input [7:0] iterations);
        integer n;
        begin
            for (n = 0; n < 8; n = n + 1) begin
                tick;
                require(busy === 0, "completed solve must remain idle");
                check_core("idle retention", fail_value, conv_value, valid_value,
                           iterations, iterations);
            end
        end
    endtask

    task enable_core_injection;
        begin
            @(negedge clk);
            // Keep real arithmetic from launching on synthetic scheduler states.
            force dut_core.hb_start = 1'b0;
            force dut_core.sv_start = 1'b0;
            force dut_core.sv = 1'b0;
            force dut_core.solver_ok = 1'b1;
            force dut_core.sv1 = 24'd0;
            force dut_core.sv2 = 24'd0;
            dut_core.st = dut_core.S_SOLVE_FWD;
            dut_core.ph = 31;
        end
    endtask

    task release_core_injection;
        begin
            @(negedge clk);
            release dut_core.hb_start;
            release dut_core.sv_start;
            release dut_core.sv;
            release dut_core.solver_ok;
            release dut_core.sv1;
            release dut_core.sv2;
        end
    endtask

    task inject_response(input integer slot, input ok_value, input sticky_value);
        begin
            @(negedge clk);
            // Seven responses cover all three forward-solver wait phases for wl=3.
            dut_core.st = dut_core.S_SOLVE_FWD;
            dut_core.i = slot / 3;
            dut_core.ph = (slot % 3) * 2 + 2;
            force dut_core.sv = 1'b1;
            if (ok_value)
                force dut_core.solver_ok = 1'b1;
            else
                force dut_core.solver_ok = 1'b0;
            tick;
            check_core("solver response", sticky_value, 0, 0, 0, 0);
            require(busy === 1, "solver response must not finish the solve");
            @(negedge clk);
            force dut_core.sv = 1'b0;
            dut_core.st = dut_core.S_SOLVE_FWD;
            dut_core.ph = 31;
        end
    endtask

    task conv_step(input signed [23:0] step_value, input integer iteration_before,
                   input exit_value, input conv_value);
        begin
            @(negedge clk);
            dut_core.st = dut_core.S_CONV;
            dut_core.ph = 0;
            dut_core.last_step2 = step_value;
            tick;
            require(dut_core.iter == iteration_before + 1, "S_CONV must increment iter once");
            require(converged === conv_value, "convergence classification at S_CONV");
            require(est_valid === 0 && iter_used === 0,
                    "estimate validity and iter_used must wait for S_DONE");
            if (exit_value)
                require(dut_core.st == dut_core.S_DONE, "original exit condition must exit");
            else
                require(dut_core.st == dut_core.S_BUILD, "original exit condition must continue");
        end
    endtask

    task natural_smoke;
        integer cycles, responses;
        begin
            reset_core;
            stop_step2 = 1;
            begin_core(1, 4);
            responses = 0;
            begin : natural_wait
                for (cycles = 0; cycles < 10000; cycles = cycles + 1) begin
                    tick;
                    if (dut_core.sv === 1) begin
                        responses = responses + 1;
                        require(dut_core.solver_ok === 1, "natural zero-residual solver failed");
                    end
                    if (done === 1)
                        disable natural_wait;
                end
                $fatal(1, "natural smoke timeout: state=%0d phase=%0d", dut_core.st, dut_core.ph);
            end
            require(responses == 1, "natural smoke must exercise the real solver exactly once");
            require(busy === 0, "natural completion busy");
            check_core("natural zero-residual completion", 0, 1, 1, 1, 1);
            require(est_x === -24'sd4096 && est_y === 24'sd8192,
                    "zero-residual smoke should retain the initial coordinate");
            retain_core(0, 1, 1, 1);
        end
    endtask

    task core_fault_run(input integer failed_slot, input integer failed_round);
        integer round_index, slot;
        reg sticky;
        begin
            reset_core;
            begin_core(3, 4);
            enable_core_injection;
            sticky = 0;
            for (round_index = 0; round_index < 2; round_index = round_index + 1) begin
                for (slot = 0; slot < 7; slot = slot + 1) begin
                    if (round_index == failed_round && slot == failed_slot)
                        sticky = 1;
                    inject_response(slot, !(round_index == failed_round && slot == failed_slot), sticky);
                end
                if (round_index == 0)
                    conv_step(16, 0, 0, 0);
                else
                    conv_step(15, 1, 1, 1);
                require(any_solver_fail === sticky, "failure must survive iteration boundary");
            end
            wait_core_done;
            check_core("failed but converged completion", 1, 1, 0, 2, 2);
            retain_core(1, 1, 0, 2);
            // No reset: only an accepted start may isolate the next solve.
            begin_core(3, 4);
            enable_core_injection;
            for (slot = 0; slot < 7; slot = slot + 1)
                inject_response(slot, 1, 0);
            conv_step(15, 0, 1, 1);
            wait_core_done;
            check_core("success after failed solve", 0, 1, 1, 1, 1);
            retain_core(0, 1, 1, 1);
            release_core_injection;
        end
    endtask

    task core_convergence;
        integer variant, cap_index, cap, iteration;
        begin
            reset_core;
            begin_core(1, 4);
            enable_core_injection;
            conv_step(16, 0, 0, 0);
            conv_step(17, 1, 0, 0);
            conv_step(15, 2, 1, 1);
            wait_core_done;
            check_core("strict threshold, early convergence", 0, 1, 1, 3, 3);
            retain_core(0, 1, 1, 3);
            for (variant = 0; variant < 2; variant = variant + 1) begin
                for (cap_index = 0; cap_index < 3; cap_index = cap_index + 1) begin
                    cap = cap_index == 0 ? 1 : cap_index == 1 ? 3 : 15;
                    begin_core(1, cap);
                    enable_core_injection;
                    for (iteration = 0; iteration < cap; iteration = iteration + 1) begin
                        if (iteration == cap - 1)
                            conv_step(variant == 0 ? 16 : 15, iteration, 1, 0);
                        else
                            conv_step(17, iteration, 0, 0);
                    end
                    wait_core_done;
                    check_core("maxiter wins even below threshold", 0, 0, 0, cap, cap);
                    retain_core(0, 0, 0, cap);
                end
            end
            release_core_injection;
        end
    endtask

    task core_isolation;
        begin
            reset_core;
            @(negedge clk);
            force dut_core.sv = 1'b1;
            force dut_core.solver_ok = 1'b0;
            repeat (3) tick;
            check_core("idle failure ignored", 0, 0, 0, 0, 0);
            begin_core(1, 4);
            force dut_core.sv = 1'b0;
            enable_core_injection;
            force dut_core.solver_ok = 1'b0;
            repeat (3) tick;
            check_core("busy failure without sv ignored", 0, 0, 0, 0, 0);
            @(negedge clk);
            force dut_core.sv = 1'b1;
            tick;
            check_core("busy valid failure", 1, 0, 0, 0, 0);
            @(negedge clk);
            core_start = 1;
            tick;
            check_core("unaccepted busy start cannot clear failure", 1, 0, 0, 0, 0);
            @(negedge clk);
            core_start = 0;
            reset_core;
            release_core_injection;
            begin_core(1, 4);
            enable_core_injection;
            conv_step(15, 0, 1, 1);
            wait_core_done;
            check_core("reset isolates failed solve", 0, 1, 1, 1, 1);
            retain_core(0, 1, 1, 1);
            @(negedge clk);
            force dut_core.sv = 1'b1;
            force dut_core.solver_ok = 1'b0;
            repeat (3) tick;
            check_core("idle failure cannot corrupt retained result", 0, 1, 1, 1, 1);
            begin_core(1, 1);
            force dut_core.sv = 1'b0;
            enable_core_injection;
            force dut_core.sv = 1'b1;
            force dut_core.solver_ok = 1'b0;
            tick;
            check_core("new failure", 1, 0, 0, 0, 0);
            @(negedge clk);
            force dut_core.sv = 1'b0;
            conv_step(16, 0, 1, 0);
            wait_core_done;
            check_core("failed and exhausted", 1, 0, 0, 1, 1);
            reset_core;
            release_core_injection;
        end
    endtask

    task reset_top;
        begin
            @(negedge clk);
            top_rst_n = 0;
            awvalid = 0;
            wvalid = 0;
            bready = 0;
            arvalid = 0;
            rready = 0;
            repeat (3) tick;
            @(negedge clk);
            top_rst_n = 1;
            tick;
        end
    endtask

    task axi_write(input [11:0] address, input [31:0] value);
        integer cycles;
        begin
            @(negedge clk);
            awaddr = address;
            wdata = value;
            awvalid = 1;
            wvalid = 1;
            bready = 0;
            begin : address_wait
                for (cycles = 0; cycles < 32; cycles = cycles + 1) begin
                    @(posedge clk);
                    if (awready === 1 && wready === 1) begin
                        #1;
                        disable address_wait;
                    end
                end
                $fatal(1, "%s: AXI write address timeout %h", test_case, address);
            end
            @(negedge clk);
            awvalid = 0;
            wvalid = 0;
            bready = 1;
            begin : response_wait
                for (cycles = 0; cycles < 32; cycles = cycles + 1) begin
                    @(posedge clk);
                    if (bvalid === 1) begin
                        require(bresp === 2'b00, "AXI write response");
                        #1;
                        disable response_wait;
                    end
                end
                $fatal(1, "%s: AXI write response timeout %h", test_case, address);
            end
            @(negedge clk);
            bready = 0;
        end
    endtask

    task axi_read(input [11:0] address, output [31:0] value);
        integer cycles;
        begin
            @(negedge clk);
            araddr = address;
            arvalid = 1;
            rready = 0;
            begin : address_wait
                for (cycles = 0; cycles < 32; cycles = cycles + 1) begin
                    @(posedge clk);
                    if (arready === 1) begin
                        #1;
                        disable address_wait;
                    end
                end
                $fatal(1, "%s: AXI read address timeout %h", test_case, address);
            end
            @(negedge clk);
            arvalid = 0;
            rready = 1;
            begin : response_wait
                for (cycles = 0; cycles < 32; cycles = cycles + 1) begin
                    @(posedge clk);
                    if (rvalid === 1) begin
                        require(rresp === 2'b00, "AXI read response");
                        value = rdata;
                        #1;
                        disable response_wait;
                    end
                end
                $fatal(1, "%s: AXI read response timeout %h", test_case, address);
            end
            @(negedge clk);
            rready = 0;
        end
    endtask

    task read_expect(input [11:0] address, input [31:0] expected_value);
        reg [31:0] value;
        begin
            axi_read(address, value);
            if (value !== expected_value)
                $fatal(1, "%s: AXI[%03h]=%08h expected=%08h", test_case,
                       address, value, expected_value);
        end
    endtask

    task check_done_bit(input expected_value);
        reg [31:0] value;
        begin
            axi_read(12'h000, value);
            require(value[1] === expected_value, "legacy CTRL.DONE must remain bit 1");
        end
    endtask

    task check_loading;
        begin
            require(dut_top.load_st != 0 && dut_top.start_pulse === 0 &&
                    dut_top.u_core.busy === 0, "start must clear status before core start");
            read_expect(12'h004, 32'hA1000000);
            check_done_bit(0);
            require(dut_top.load_st != 0 && dut_top.start_pulse === 0,
                    "clear checks must occur during loader, not after core start");
        end
    endtask

    task abi_completion(input fail_value, input conv_value, input valid_value,
                        input [7:0] used_value, input [7:0] legacy_value,
                        input [23:0] x_value, input [23:0] y_value);
        begin
            @(negedge clk);
            abi_fail = fail_value;
            abi_converged = conv_value;
            abi_valid = valid_value;
            abi_used = used_value;
            abi_iter = legacy_value;
            abi_x = x_value;
            abi_y = y_value;
            abi_done = 1;
            tick;
            @(negedge clk);
            abi_done = 0;
        end
    endtask

    task top_abi;
        begin
            reset_top;
            read_expect(12'h004, 32'hA1000000);
            check_done_bit(0);
            read_expect(12'h090, 0);
            read_expect(12'h094, 0);
            // Distinct 8-bit counters expose truncation or swapped ABI fields.
            force dut_top.u_core.done = abi_done;
            force dut_top.u_core.busy = 1'b0;
            force dut_top.u_core.any_solver_fail = abi_fail;
            force dut_top.u_core.converged = abi_converged;
            force dut_top.u_core.est_valid = abi_valid;
            force dut_top.u_core.iter_used = abi_used;
            force dut_top.u_core.iter_count = abi_iter;
            force dut_top.u_core.est_x = abi_x;
            force dut_top.u_core.est_y = abi_y;
            abi_completion(1, 0, 0, 8'hC3, 8'h5A, 24'h800000, 24'h7FFFFF);
            read_expect(12'h004, 32'hA1C3025A);
            check_done_bit(1);
            read_expect(12'h090, 32'hFF800000);
            read_expect(12'h094, 32'h007FFFFF);
            repeat (8) tick;
            read_expect(12'h004, 32'hA1C3025A);
            abi_completion(0, 1, 1, 8'h12, 8'hEF, 24'hFFFFFF, 24'h000000);
            read_expect(12'h004, 32'hA11205EF);
            check_done_bit(1);
            read_expect(12'h090, 32'hFFFFFFFF);
            read_expect(12'h094, 32'h00000000);
            axi_write(12'h000, 1);
            check_loading;
            require(dut_top.u_core.est_valid === 1 && dut_top.u_core.iter_used === 8'h12,
                    "loader check must retain stale core outputs while top clears");
            release dut_top.u_core.done;
            release dut_top.u_core.busy;
            release dut_top.u_core.any_solver_fail;
            release dut_top.u_core.converged;
            release dut_top.u_core.est_valid;
            release dut_top.u_core.iter_used;
            release dut_top.u_core.iter_count;
            release dut_top.u_core.est_x;
            release dut_top.u_core.est_y;
            reset_top;
            read_expect(12'h004, 32'hA1000000);
            check_done_bit(0);
            read_expect(12'h090, 0);
            read_expect(12'h094, 0);
            require(dut_top.load_st === 0, "reset cancels loader");
        end
    endtask

    task configure_top;
        begin
            // Production RAM zero initialization supplies disabled measurements.
            axi_write(12'h00C, 4096);
            axi_write(12'h010, 32'hFFFFF000);
            axi_write(12'h014, 8192);
            axi_write(12'h018, 0);
            axi_write(12'h01C, (4 << 5) | 1);
            axi_write(12'h024, 4096);
            axi_write(12'h028, 4096);
            axi_write(12'h02C, 4096);
            axi_write(12'h030, 65536);
            axi_write(12'h038, 4096);
            axi_write(12'h03C, 1);
            axi_write(12'h040, 1);
            axi_write(12'h044, 4096);
        end
    endtask

    task wait_top_started;
        integer cycles;
        begin : waiting
            for (cycles = 0; cycles < 10000; cycles = cycles + 1) begin
                tick;
                if (dut_top.u_core.busy === 1) begin
                    require({dut_top.u_core.any_solver_fail, dut_top.u_core.converged,
                             dut_top.u_core.est_valid, dut_top.u_core.iter_used,
                             dut_top.u_core.iter_count} === 19'd0,
                            "loader-delayed accepted start must clear core status");
                    disable waiting;
                end
            end
            $fatal(1, "%s: loader/core start timeout", test_case);
        end
    endtask

    task fail_next_top_response;
        integer cycles;
        begin : waiting
            for (cycles = 0; cycles < 10000; cycles = cycles + 1) begin
                @(negedge clk);
                if (dut_top.u_core.sv === 1) begin
                    // Alter only the real response's ok bit, not its timing or data.
                    force dut_top.u_core.solver_ok = 1'b0;
                    tick;
                    require(dut_top.u_core.any_solver_fail === 1,
                            "top core must latch injected solver failure");
                    @(negedge clk);
                    release dut_top.u_core.solver_ok;
                    disable waiting;
                end
            end
            $fatal(1, "%s: real solver response timeout", test_case);
        end
    endtask

    task wait_top_done;
        integer cycles;
        begin : waiting
            for (cycles = 0; cycles < 10000; cycles = cycles + 1) begin
                tick;
                if (dut_top.reg_ctrl[1] === 1)
                    disable waiting;
            end
            $fatal(1, "%s: top done timeout, core state=%0d phase=%0d", test_case,
                   dut_top.u_core.st, dut_top.u_core.ph);
        end
    endtask

    task top_restart;
        begin
            reset_top;
            configure_top;
            axi_write(12'h000, 1);
            check_loading;
            wait_top_started;
            fail_next_top_response;
            wait_top_done;
            read_expect(12'h004, 32'hA1010601);
            check_done_bit(1);
            read_expect(12'h090, 32'hFFFFF000);
            read_expect(12'h094, 32'h00002000);
            repeat (8) tick;
            read_expect(12'h004, 32'hA1010601);
            axi_write(12'h000, 1);
            check_loading;
            require(dut_top.u_core.any_solver_fail === 1 &&
                    dut_top.u_core.iter_used === 1,
                    "top must clear before stale failed core is restarted");
            wait_top_started;
            wait_top_done;
            read_expect(12'h004, 32'hA1010501);
            check_done_bit(1);
            read_expect(12'h090, 32'hFFFFF000);
            read_expect(12'h094, 32'h00002000);
            repeat (8) tick;
            read_expect(12'h004, 32'hA1010501);
            require(dut_top.u_core.est_valid === 1 && dut_top.u_core.any_solver_fail === 0,
                    "successful second run must not inherit first failure");
            reset_top;
            read_expect(12'h004, 32'hA1000000);
            check_done_bit(0);
            require({dut_top.u_core.any_solver_fail, dut_top.u_core.converged,
                     dut_top.u_core.est_valid, dut_top.u_core.iter_used,
                     dut_top.u_core.iter_count} === 19'd0,
                    "reset must clear a retained successful core result");
        end
    endtask

    initial begin
        // A separate watchdog catches hangs outside the bounded handshake loops.
        #2000000;
        $fatal(1, "%s: global simulation timeout", test_case);
    end

    initial begin
        if (!$value$plusargs("CASE=%s", test_case))
            $fatal(1, "Specify +CASE=<case>; use run_exp_pl_tests.py for all cases");
        case (test_case)
            "natural_smoke": natural_smoke;
            "core_fault_first": core_fault_run(0, 0);
            "core_fault_middle": core_fault_run(3, 0);
            "core_fault_column": begin core_fault_run(1, 0); core_fault_run(2, 0); end
            "core_fault_final": begin core_fault_run(6, 0); core_fault_run(6, 1); end
            "core_convergence": core_convergence;
            "core_isolation": core_isolation;
            "top_abi": top_abi;
            "top_restart": top_restart;
            default: $fatal(1, "Unknown test case: %s", test_case);
        endcase
        $display("PASS %0s", test_case);
        $finish;
    end
endmodule
