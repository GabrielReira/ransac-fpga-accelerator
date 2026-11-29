module de2_115_accel_top (
    input  wire CLOCK_50,
    input  wire KEY0,

    input  wire UART_RXD,
    output wire UART_TXD
);

    nios_consensus_accel system_nios (
        .clk_clk         (CLOCK_50),
        .reset_reset_n   (KEY0),
        .uart_serial_rxd (UART_RXD),
        .uart_serial_txd (UART_TXD)
    );

endmodule