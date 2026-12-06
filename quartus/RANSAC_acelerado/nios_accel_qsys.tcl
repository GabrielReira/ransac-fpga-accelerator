# P2: a mesma plataforma SDRAM da P1, com consenso e UART serial.
set system_name nios_consensus_accel
source [file join [file dirname [info script]] ../RANSAC_NIOS/ransac_nios_qsys.tcl]

add_instance consensus_0 ransac_consensus 1.0
add_connection clk_0.clk consensus_0.clock
add_connection clk_0.clk_reset consensus_0.reset
add_connection cpu.debug_reset_request consensus_0.reset
connect_master cpu.data_master consensus_0.avalon_slave_0 0x08001100

add_instance uart_serial_0 altera_avalon_uart
set_instance_parameter_value uart_serial_0 baud 9600
set_instance_parameter_value uart_serial_0 fixedBaud true
set_instance_parameter_value uart_serial_0 dataBits 8
set_instance_parameter_value uart_serial_0 stopBits 1
set_instance_parameter_value uart_serial_0 parity NONE
set_instance_parameter_value uart_serial_0 useCtsRts false
add_connection clk_0.clk uart_serial_0.clk
add_connection clk_0.clk_reset uart_serial_0.reset
add_connection cpu.debug_reset_request uart_serial_0.reset
connect_master cpu.data_master uart_serial_0.s1 0x08001200
add_connection cpu.irq uart_serial_0.irq
set_connection_parameter_value cpu.irq/uart_serial_0.irq irqNumber 2
add_interface uart_serial conduit end
set_interface_property uart_serial EXPORT_OF uart_serial_0.external_connection

save_system nios_consensus_accel.qsys
