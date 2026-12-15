# Execute a partir de quartus/RANSAC_acelerado, conforme o README.
# Valida os dois testbenches e as seis imagens, sem precisar de placa.
catch {quit -sim}
if {![file isfile ../../verilog/rtl/consensus_lab.v]} {
    error "Execute este script a partir de quartus/RANSAC_acelerado."
}
if {![file isdirectory work]} {vlib work}
vmap work work
vlog -work work ../../verilog/rtl/consensus_lab.v ../../verilog/rtl/consensus_mm.v ../../verilog/tb/tb_consensus_lab.v ../../verilog/tb/tb_consensus_mm.v

set item5_failures {}
onbreak {set ::item5_stopped 1; resume}
foreach item5_bench {tb_consensus_lab tb_consensus_mm} {
    foreach item5_image {0 1 2 3 4 5} {
        set ::item5_stopped 0
        vsim -gIMAGE_ID=$item5_image work.$item5_bench
        run 1 ms
        set item5_errors [examine -radix decimal sim:/$item5_bench/errors]
        if {!$::item5_stopped || $item5_errors ne "0"} {
            lappend item5_failures "$item5_bench IMAGE_ID=$item5_image errors=$item5_errors stop=$::item5_stopped"
        }
        echo "ITEM5_RESULT $item5_bench IMAGE_ID=$item5_image errors=$item5_errors stop=$::item5_stopped"
        quit -sim
    }
}
onbreak {pause}
if {[llength $item5_failures] != 0} {
    error "ITEM5_FALHOU: $item5_failures"
}
echo "ITEM5_OK: 12 simulacoes concluidas, zero falhas."
