# Integração do Nios II com o acelerador

A branch `feature/etapa5-integracao-nios` combina a etapa 5 com
`origin/feat/nios-integration` (`8043998`). A branch da etapa 5 mantém a
versão que passou nos testes de pontos/modelos pela UART.

O C continua fazendo filtro, extração de pontos, sorteio, ajuste do modelo,
refinamento e desenho. A avaliação de consenso pode chamar o Verilog:
os pontos são carregados uma vez por execução do RANSAC e cada tentativa
envia apenas o modelo e os índices dos três pontos sorteados.

O driver converte os valores para 48 bits com 32 bits fracionários.
Quando a conversão não é possível ou alguma decisão fica dentro da margem
de erro numérico, o C recalcula o consenso daquele modelo em software.
Os três pontos sorteados e a ordem dos demais inliers são preservados,
para manter o comportamento do refinamento original.

## Hardware

O projeto acelerado passou a usar a mesma plataforma SDRAM da versão do
colega. A SDRAM comporta os buffers RGB e de trabalho da aplicação completa.
O projeto continua sendo `quartus/RANSAC_acelerado/consensus_core.qpf`,
revisão `nios_accel`, com clock de 50 MHz e CPU Nios II/e sem FPU.

| Componente | Endereço base | Interrupção |
| --- | --- | --- |
| SDRAM | `0x00000000` | — |
| JTAG UART | `0x08001000` | 0 |
| Timer | `0x08001020` | 1 |
| Acelerador (`consensus_0`) | `0x08001100` | — |
| UART serial (`uart_serial_0`) | `0x08001200` | 2 |

Os demais periféricos da versão do colega foram mantidos. Os endereços
antigos do acelerador e da UART não poderiam ser reutilizados, pois
ficariam dentro da faixa da SDRAM. O C usa os endereços do `system.h`
gerado pelo BSP. A ligação serial permanece em AB22/RX e AC15/TX,
9600 baud, 8N1.

## Compilar e carregar no Windows

O projeto pode ser gerado pelo Quartus/Platform Designer e o programa pode
ser compilado diretamente pelas ferramentas do Nios EDS 20.1, sem WSL.
Os comandos abaixo substituem os auxiliares locais de automação.

Para gerar o hardware, execute na pasta `quartus/RANSAC_acelerado`:

```powershell
& D:/intelFPGA_lite/20.1/quartus/sopc_builder/bin/qsys-script.exe --script=nios_accel_qsys.tcl
& D:/intelFPGA_lite/20.1/quartus/sopc_builder/bin/qsys-generate.exe nios_consensus_accel.qsys --synthesis=VERILOG --output-directory=nios_consensus_accel --family="Cyclone IV E" --part=EP4CE115F29C7
& D:/intelFPGA_lite/20.1/quartus/bin64/quartus_sh.exe -t nios_accel_project.tcl
& D:/intelFPGA_lite/20.1/quartus/bin64/quartus_sh.exe --flow compile consensus_core -c nios_accel
```

Os Tcl acima definem o sistema, os pinos e as cargas externas. Eles fazem
parte da configuração do hardware e permanecem no repositório.

Para gerar o BSP e o ELF acelerado em `double`, execute na raiz do repositório.
Use um caminho sem espaços para a pasta de compilação e ajuste os caminhos
do Quartus e do Git conforme a instalação:

```powershell
$repo = (Get-Location).Path
$nios = 'D:/intelFPGA_lite/20.1/nios2eds'
$quartus = 'D:/intelFPGA_lite/20.1/quartus'
$build = Join-Path $repo 'nios_software/build/nios/manual-accel-double'
New-Item -ItemType Directory -Path $build -Force | Out-Null
Copy-Item nios_software/src,nios_software/include,nios_software/nios -Destination $build -Recurse -Force
$env:SOPC_KIT_NIOS2 = $nios
$env:QUARTUS_ROOTDIR = $quartus
$env:QUARTUS_ROOTDIR_OVERRIDE = $quartus
$env:PATH = "$nios/bin/gnu/H-x86_64-mingw32/bin;$nios/sdk2/bin;$nios/bin;C:/Program Files/Git/usr/bin;" + $env:PATH

& "$nios/sdk2/bin/nios2-bsp-create-settings.exe" --type hal --bsp-dir "$build/bsp" --settings "$build/bsp/settings.bsp" --sopc "$repo/quartus/RANSAC_acelerado/nios_consensus_accel.sopcinfo" --cpu-name cpu --script "$nios/sdk2/bin/bsp-set-defaults.tcl" --set hal.enable_small_c_library false --set hal.make.bsp_cflags_optimization -O2 --set hal.stdin jtag_uart --set hal.stdout jtag_uart --set hal.stderr jtag_uart

Push-Location $build
& "$nios/sdk2/bin/nios2-app-generate-makefile.exe" --bsp-dir bsp --app-dir . --elf-name ransac_ismce.elf --src-files src/preprocess.c src/poly.c src/ransac.c src/render.c src/lane.c src/consensus_accel.c nios/ismce_main.c --set APP_INCLUDE_DIRS "include nios" --set APP_CFLAGS_DEFINED_SYMBOLS "-DLANE_PROFILE -DBENCH_FPU=0 -DLANE_CONSENSUS_ACCEL" --set APP_CFLAGS_OPTIMIZATION -O2 --set APP_CFLAGS_USER_FLAGS "-std=gnu11 -Wall -Wextra -Werror"
& "$nios/bin/gnu/H-x86_64-mingw32/bin/make.exe" -j2 "SHELL=C:/Program Files/Git/usr/bin/sh.exe" ABS_BSP_ROOT=.
Pop-Location
```

O BSP descreve a CPU, as memórias e os periféricos para o compilador. O ELF
contém o programa do Nios II. Para a versão sem aceleração, utilize outra
pasta de compilação e retire `-DLANE_CONSENSUS_ACCEL` das definições.
Para `float`, acrescente `-DLANE_REAL_FLOAT -fsingle-precision-constant`
a `APP_CFLAGS_USER_FLAGS`. Os comandos correspondem à plataforma atual sem FPU.

No Programmer, grave `quartus/RANSAC_acelerado/output_files/nios_accel/nios_accel.sof`.
Depois carregue o ELF na SDRAM com as ferramentas nativas:

```powershell
$elf = Join-Path $build 'ransac_ismce.elf'
$srec = [IO.Path]::ChangeExtension($elf, 'srec')
& "$nios/bin/gnu/H-x86_64-mingw32/bin/nios2-elf-objcopy.exe" -O srec $elf $srec
& "$quartus/bin64/nios2-gdb-server.exe" --cable 'USB-Blaster [USB-0]' --device 1 --go --tcpport none $srec
```

O `.sof` configura os circuitos do FPGA. Após desligar a placa é preciso
recarregar o `.sof` e o ELF. Recompile o BSP e o ELF quando alterar o sistema.

A ponte serial é um programa alternativo: no comando de geração do Makefile,
use apenas `nios/uart_bridge.c` em `--src-files`, omita as definições de
profiling/aceleração e escolha `ransac_uart.elf` como nome. Carregue esse ELF
para usar `python/uart_consensus.py`. A UART continua recebendo pontos/modelos.


## Validar

O programa ISMCE recebe o RGB reduzido pela memória `IMG`, executa o
pipeline e devolve modelo, contagem, hash da máscara e ciclos pela `MBOX`.
Use `nios_software/tools/ismce_run.py`, já fornecido na branch do colega.
No Windows, `--reference-exe` informa a ferramenta host `lane_detect`,
compilada com a mesma aritmética e parâmetros do programa da placa.
O resultado esperado é `PASS`; `Consenso` mostra quantos modelos usaram
hardware e quantos foram reavaliados em software na versão acelerada.

Para exportar a máscara completa via JTAG e compará-la com a referência
Python, veja o [guia da etapa 8](../python/comparator/README.md).

A referência `double` pode ser compilada no **Developer Command Prompt
do Visual Studio 2022**, partindo da raiz do repositório:

```bat
mkdir nios_software\build\reference-double
cl /nologo /std:c11 /O2 /fp:strict /D_CRT_SECURE_NO_WARNINGS /Inios_software\include nios_software\src\preprocess.c nios_software\src\poly.c nios_software\src\ransac.c nios_software\src\render.c nios_software\src\lane.c nios_software\host\image_io.c nios_software\host\main.c /Fo:nios_software\build\reference-double\ /Fe:nios_software\build\reference-double\lane_detect.exe
```

Depois, no PowerShell, execute o teste de uma imagem:

```powershell
python nios_software/tools/ismce_run.py python/test_images/solidWhiteCurve.jpg --width 320 --height 180 --iterations 1000 --quartus-stp D:/intelFPGA_lite/20.1/quartus/bin64/quartus_stp.exe --reference-exe nios_software/build/reference-double/lane_detect.exe
```

As fontes dos testes de regressão do driver permanecem em
`nios_software/tests/test_consensus_accel.py`, `accel_test_port.c` e
`accel_host/`. Eles comparam o C original com o driver ligado a um modelo
MMIO inteiro, nas seis imagens em `double` e `float`, incluindo margem,
capacidade, conversão e falhas de comunicação.

Para executá-los, compile os cinco arquivos do núcleo (`preprocess.c`,
`poly.c`, `ransac.c`, `render.c`, `lane.c`), `src/consensus_accel.c` e
`tests/accel_test_port.c` como bibliotecas compartilhadas com MSVC C11,
`/O2 /fp:strict /LD`, incluindo `include/` e `tests/accel_host/`.
As quatro saídas esperadas ficam em `nios_software/build/accel-test/`:

| Saída | Definições |
| --- | --- |
| `double/base.dll` | nenhuma |
| `double/accel.dll` | `/DLANE_CONSENSUS_ACCEL` |
| `float/base.dll` | `/DLANE_REAL_FLOAT` |
| `float/accel.dll` | `/DLANE_REAL_FLOAT /DLANE_CONSENSUS_ACCEL` |

Depois execute `python nios_software/tests/test_consensus_accel.py`.
Esses testes complementam os testbenches Verilog em `verilog/tb`, cujos
comandos continuam no README principal.

No Linux, o build herdado do colega aceita `ACCEL=1` e o `SOPCINFO` da P2:

```bash
ACCEL=1 APP=ismce SOPCINFO="$PWD/quartus/RANSAC_acelerado/nios_consensus_accel.sopcinfo" bash nios_software/nios/build_nios.sh
```


## Limites desta entrega

A integração não transforma a ponte UART em receptor de imagens: ela
continua recebendo pontos/modelos. O teste completo usa ISMCE, como previsto
no roteiro. A comparação formal de desempenho entre P1 e P2 pertence à
etapa 6 e deve usar a mesma imagem, aritmética, seed e número de tentativas.

Os atrasos externos da SDRAM estão definidos em `quartus/RANSAC_NIOS/sdram_de2_115.sdc`,
compartilhado pelos projetos P1 e P2. A interface passou na análise de setup/hold
dos três cantos e em uma revalidação na placa. O [registro de timing](resultados/etapa6_timing_sdram)
descreve os orçamentos externos, as folgas e o comando para reproduzir a análise.

O [registro dos testes](resultados/integracao_nios_2026-12-06.txt) contém os resultados desta integração.
