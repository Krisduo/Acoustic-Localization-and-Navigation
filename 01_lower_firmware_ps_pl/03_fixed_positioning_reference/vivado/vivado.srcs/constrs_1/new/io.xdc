#时钟约束
create_clock -period 20.000 [get_ports sys_clk]
set_property IOSTANDARD LVCMOS33 [get_ports sys_clk]
set_property PACKAGE_PIN H16 [get_ports sys_clk]

#引脚约束
set_property PACKAGE_PIN M18 [get_ports pdm_rx]
set_property IOSTANDARD LVCMOS33 [get_ports pdm_rx]
set_property PACKAGE_PIN M15 [get_ports pdm_clk]
set_property IOSTANDARD LVCMOS33 [get_ports pdm_clk]

set_property IOSTANDARD LVCMOS33 [get_ports {uwb_start_PA9[0]}]
set_property PACKAGE_PIN T11 [get_ports {uwb_start_PA9[0]}]

set_property IOSTANDARD LVCMOS33 [get_ports {uwb_start_PA8[0]}]
set_property PACKAGE_PIN P14 [get_ports {uwb_start_PA8[0]}]

set_property PACKAGE_PIN R14 [get_ports rx_start_signal]
set_property IOSTANDARD LVCMOS33 [get_ports rx_start_signal]

set_property PACKAGE_PIN T10 [get_ports tx_start_signal]
set_property IOSTANDARD LVCMOS33 [get_ports tx_start_signal]

set_property PACKAGE_PIN U13 [get_ports UART_0_rxd]
set_property IOSTANDARD LVCMOS33 [get_ports UART_0_rxd]
set_property PACKAGE_PIN V13 [get_ports UART_0_txd]
set_property IOSTANDARD LVCMOS33 [get_ports UART_0_txd]

set_property PACKAGE_PIN E17 [get_ports UART_1_rxd]
set_property IOSTANDARD LVCMOS33 [get_ports UART_1_rxd]
set_property PACKAGE_PIN B19 [get_ports UART_1_txd]
set_property IOSTANDARD LVCMOS33 [get_ports UART_1_txd]

set_property PACKAGE_PIN N16 [get_ports out_a]
set_property IOSTANDARD LVCMOS33 [get_ports out_a]

set_property PACKAGE_PIN M20 [get_ports out_b]
set_property IOSTANDARD LVCMOS33 [get_ports out_b]

set_property PACKAGE_PIN B20 [get_ports {micro_ctl[0]}]
set_property PACKAGE_PIN E18 [get_ports {micro_ctl[1]}]
set_property PACKAGE_PIN C20 [get_ports {micro_ctl[2]}]
set_property PACKAGE_PIN A20 [get_ports {micro_ctl[3]}]
set_property PACKAGE_PIN D20 [get_ports {micro_ctl[4]}]
set_property IOSTANDARD LVCMOS33 [get_ports {micro_ctl[4]}]
set_property IOSTANDARD LVCMOS33 [get_ports {micro_ctl[3]}]
set_property IOSTANDARD LVCMOS33 [get_ports {micro_ctl[2]}]
set_property IOSTANDARD LVCMOS33 [get_ports {micro_ctl[1]}]
set_property IOSTANDARD LVCMOS33 [get_ports {micro_ctl[0]}]

#bit compress
set_property BITSTREAM.GENERAL.COMPRESS true [current_design]

