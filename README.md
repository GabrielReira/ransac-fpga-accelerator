# RANSAC FPGA ACCELERATOR - FPGA DE2-115 (Nios II + Verilog)

Projeto hardware/software desenvolvido para a disciplina de **Laboratório Integrado IV-A**, com aceleração em FPGA do algoritmo **RANSAC (Random Sample Consensus)** aplicado à detecção de faixas em imagens.

## Sobre o projeto

O objetivo é acelerar em hardware dedicado (Verilog) a etapa mais custosa do algoritmo RANSAC, mantendo o restante da aplicação rodando em software (processador soft-core **Nios II**), e comprovar o ganho de desempenho obtido.

**Aplicação escolhida:** detecção de uma faixa pintada de pista por imagem. A implementação atual filtra tinta branca/amarela, restringe os pixels a uma região de interesse (ROI) trapezoidal e extrai um ponto no centro de cada corrida horizontal de tinta. O RANSAC descarta outliers e ajusta a curva quadrática `x = a*y² + b*y + c` aos pontos consistentes com a faixa (inliers).

**Etapa prevista para aceleração:** avaliação de consenso — para cada modelo candidato, calcular o resíduo horizontal de todos os pontos em relação à curva e contar quantos estão dentro do threshold. Na versão C, o threshold é configurado em pixels e seu quadrado é calculado uma vez, antes das tentativas, para comparar `dx² < threshold²`. Essa etapa tem complexidade $O(k \cdot N)$ e permite paralelizar o cálculo de cada ponto. O profiling ainda deve confirmar seu custo na plataforma alvo.

## Metodologia / Roadmap

Estrutura definida para realização do projeto:

- [x] **1. Aplicação em Python** — implementação de referência do RANSAC para validar o algoritmo
- [x] **2. Profiling em Python** — identificar os gargalos computacionais
- [x] **3. Python para C** — entrada RGB, buffers estáticos e aplicação para o Nios II
- [x] **4. Validação do C no Nios II** — execução na placa via _In-System Memory Content Editor_ (Quartus), com imagens reduzidas e buffers de processamento na SDRAM
- [x] **5. Acelerador em Verilog** — implementação do gargalo identificado, integrado ao sistema via Platform Designer (Nios II + módulo acelerador)
- [x] **6. Revalidação + medição de desempenho** — repete a validação do passo 4 na versão acelerada e mede o ganho obtido
- [x] **7. Comunicação UART** — envio de imagens pelo Python, processamento no Nios II com o acelerador e retorno dos resultados pela serial. [Instruções de uso](docs/etapa7_uart.md) e [resultados dos testes](docs/resultados/etapa7_uart).
- [x] **8. Algoritmo comparador (Python)** — comparação das máscaras e curvas da referência Python com os resultados recebidos da FPGA nas seis imagens. [Instruções de uso](docs/etapa8_comparador.md) e [resultados dos testes](docs/resultados/etapa8_comparacao). Para executar na placa e comparar o desempenho sem e com aceleração, use `python python/demonstracao.py`, conforme o [guia da demonstração](docs/demonstracao.md).

Situação dos itens **5 e 6**: acelerador de consenso em Verilog integrado à aplicação C no Nios II, com interface Avalon-MM e SDRAM. O C recalcula em software os modelos com decisões incertas. O hardware foi compilado para 50 MHz e os testbenches passaram nos seis conjuntos de vetores de imagem.

As versões sem e com aceleração foram validadas na DE2-115 com seis imagens reduzidas para 320×180, em `double`, com 1.000 tentativas e três execuções por versão. Os 36 testes passaram. Os registros estão em [validação da integração](docs/resultados/integracao_nios_2026-12-06.txt) e [desempenho da etapa 6](docs/resultados/etapa6_desempenho).

As restrições externas da SDRAM foram verificadas nos três cantos de timing, conforme os orçamentos descritos no [registro de timing da SDRAM](docs/resultados/etapa6_timing_sdram). O teste na placa também passou após a recompilação.

Veja [como compilar e validar a integração](docs/integracao_nios.md).

## Estrutura do repositório

```
.
├── python/                # Implementação de referência, profiling e algoritmo comparador
│   ├── ransac.py
│   ├── profiling/
│   └── comparator/
├── nios_software/         # Aplicação C para o Nios II, sem bibliotecas externas
│   ├── include/           # Point, Poly, Image, BinaryMask e APIs
│   ├── src/               # Filtro/ROI, ajuste, RANSAC e rasterização
│   ├── nios/              # main, configuração e buffers estáticos da placa
│   ├── host/              # Teste no computador: RGB e saída binária/PPM/JSON
│   ├── tools/             # Preparação de RGB e conversão do debug no computador
│   └── tests/             # Testes do núcleo e integração com a referência Python
├── verilog/               # Módulo acelerador (RTL) e testbench
│   ├── rtl/
│   └── tb/
├── quartus/               # Projetos Quartus / Platform Designer
│   ├── RANSAC_NIOS/       # P1 — versão somente-software
│   └── RANSAC_acelerado/  # P2 — versão híbrida hardware/software
├── docs/                  # Relatório, imagens de teste, resultados e gráficos
└── README.md
```

## Executar a implementação em C

O Nios II recebe **RGB já decodificado** e produz uma matriz `0/1` e um buffer RGB de debug. Todo o processamento em C está em `nios_software/`, usando apenas a biblioteca C e a matemática padrão do toolchain/BSP. Não é necessário instalar bibliotecas de imagem.

Para compilar o núcleo e verificar as fontes da aplicação embarcada no computador:

```bash
make -C nios_software
```

Para testar a mesma implementação no computador, prepare o RGB a partir de um JPEG e execute a ferramenta host:

```bash
make -C nios_software host
mkdir -p nios_software/results
python3 nios_software/tools/prepare_rgb.py python/test_images/solidWhiteCurve.jpg nios_software/results/solidWhiteCurve.rgb
nios_software/build/lane_detect nios_software/results/solidWhiteCurve.rgb 960 540 nios_software/results/solidWhiteCurve --min-inliers 50 --seed 42 --thickness 3
```

O teste host grava a matriz (`_mask.bin`, um byte `0/1` por pixel), a imagem de debug (`_debug.ppm`, sem compressão) e os metadados (`_model.json`). A espessura é configurável; o modelo continua sendo uma única parábola entre a menor e a maior altura dos inliers. Os scripts Python são ferramentas do computador, usando o OpenCV já empregado pela referência, e não são executados no Nios II.

## Compilar o projeto no Quartus

A plataforma somente-software da branch `feat/nios-integration` usa Nios II,
SDRAM e ferramentas de validação pelo In-System Memory Content Editor.
Os comandos de geração e compilação estão em
[quartus/RANSAC_NIOS/README.md](quartus/RANSAC_NIOS/README.md).
A versão acelerada está descrita abaixo.

## Item 5: Acelerador em Verilog

O projeto está em `quartus/RANSAC_acelerado/consensus_core.qpf`, com a revisão `nios_accel` e o módulo principal `de2_115_accel_top`.

Para compilar no Quartus Prime Lite 20.1.1:

1. Abra o projeto e selecione a revisão `nios_accel`.
2. No Platform Designer, abra `nios_consensus_accel.qsys` e execute **Generate HDL**, selecionando Verilog para síntese.
3. Volte ao Quartus e execute **Processing → Start Compilation**.

Os comandos de geração do sistema, compilação do BSP/programa C e carga
na placa estão em [docs/integracao_nios.md](docs/integracao_nios.md).

O resultado é gerado em `quartus/RANSAC_acelerado/output_files/nios_accel/nios_accel.sof`. Repita a geração do HDL após modificar o Verilog.

Para executar os testbenches, partindo da raiz do repositório no Transcript do ModelSim:

```tcl
catch {quit -sim}
cd quartus/RANSAC_acelerado
do ../../verilog/tb/run_tests.do
```

Resultado esperado: 12 simulações concluídas, sem falhas.

A ponte de teste utiliza `nios_software/nios/uart_bridge.c` e `python/uart_consensus.py` para enviar pontos e modelos pela UART.
A configuração é 9600 baud, 8N1, com RX em AB22 e TX em AC15, utilizando adaptador USB–TTL com níveis lógicos de 3,3 V e GND comum.
A ponte foi validada na placa com os seis conjuntos de vetores, sem divergências. Veja o [registro dos resultados](docs/resultados/etapa5_uart_2026-12-06.txt).

Veja [nios_software/README.md](nios_software/README.md) para a organização dos módulos, parâmetros, testes e uso dos buffers no Nios II.

## Licença

MIT
