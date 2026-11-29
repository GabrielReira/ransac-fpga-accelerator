create_clock -name board_clk -period 20.000 [get_ports {CLOCK_50}]

derive_clock_uncertainty

# Reset externo; a desativacao e sincronizada pelo sistema.
set_false_path -from [get_ports {KEY0}]

# RX e assincrono ao clock da placa.
# O componente UART possui dois estagios de sincronizacao.
set_false_path -from [get_ports {UART_RXD}]

# O receptor externo da UART nao compartilha o clock da placa.
set_false_path -to [get_ports {UART_TXD}]