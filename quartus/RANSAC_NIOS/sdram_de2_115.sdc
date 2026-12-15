# SDRAM SDR, CAS=3, DE2-115: dois dispositivos x16, barramento x32.
# ISSI IS42/45S16320B, AC Electrical Characteristics, pagina 17:
# https://www.issi.com/WW/pdf/42S16320B-86400B.pdf
# tAC(max)=5.4 ns; tOH(min)=2.7 ns; setup=1.5 ns; hold=0.8 ns.
# Setup/hold incluem +0.1 ns para transicao de clock ate 1.2 ns (nota 2).
# Orcamentos de projeto para a placa, NAO medidas de trilhas:
# clock e dados: 0..1 ns por trajeto. Reavaliar em outra placa.
# Cargas externas sao definidas por OUTPUT_PIN_LOAD no projeto Quartus.

create_generated_clock -name sdram_clk_pin \
    -source [get_pins {sys_pll|auto_generated|pll1|clk[1]}] \
    -divide_by 1 [get_ports {DRAM_CLK}]

set sdram_dq [get_ports {DRAM_DQ[*]}]
set sdram_outputs [get_ports {DRAM_ADDR[*] DRAM_BA[*] DRAM_CAS_N DRAM_CKE DRAM_CS_N DRAM_DQ[*] DRAM_DQM[*] DRAM_RAS_N DRAM_WE_N}]

# Referencia no pino FPGA do clock encaminhado: inclui a latencia real da saida.
# Leitura: clock_PCB + tAC/tOH + dados_PCB.
set_input_delay -clock sdram_clk_pin -max 7.4 $sdram_dq
set_input_delay -clock sdram_clk_pin -min 2.7 $sdram_dq
# O controlador SDR/CAS=3 valida za_data no ciclo seguinte ao primeiro
# flanco do sistema apos a mudanca externa. O RTL desloca rd_strobe por
# tres ciclos e registra rd_valid[2] em za_valid. A captura util tem janela
# de 23 ns (20+3), e nao 3 ns. Restricao apenas nos 32 registros de DQ.
# Setup=2 desloca tambem o hold para a janela correta de 3 ns; nao se
# aplica a compensacao hold=1, que relaxaria a verificacao indevidamente.
set sdram_read_registers [get_registers {*sdram*|za_data[*]}]
if {[get_collection_size $sdram_read_registers] != 32} {
    error "Revisar a excecao de leitura SDRAM: esperado za_data de 32 bits."
}
set_multicycle_path -setup -end 2 -from $sdram_dq -to $sdram_read_registers
# Escrita: setup + dados_PCB(max) - clock_PCB(min);
#          -hold + dados_PCB(min) - clock_PCB(max).
set_output_delay -clock sdram_clk_pin -max 2.6 $sdram_outputs
set_output_delay -clock sdram_clk_pin -min -1.9 $sdram_outputs
