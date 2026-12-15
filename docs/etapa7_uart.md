# Etapa 7 — imagens pela UART

O computador abre o JPEG/PNG, reduz a imagem e envia os pixels RGB pela
serial. O programa `nios_software/nios/uart_image.c` recebe esses pixels na
SDRAM e chama o processamento C existente. O C usa o acelerador Verilog
para avaliar o consenso e mantém a reavaliação em software quando necessária.
A placa devolve a máscara da faixa e o modelo. O Python apenas prepara a
entrada, transporta os dados e salva as saídas; não executa o RANSAC nesse fluxo.

Não é necessário alterar o hardware da etapa 6. A ponte antiga
`uart_bridge.c` / `uart_consensus.py`, usada nos testes de pontos/modelos,
permanece disponível como programa alternativo.

## 1. Preparar a placa

Use o projeto `quartus/RANSAC_acelerado/consensus_core.qpf`, revisão
`nios_accel`. No Programmer, carregue
`quartus/RANSAC_acelerado/output_files/nios_accel/nios_accel.sof`.
Esse arquivo configura o Nios II, a SDRAM, a UART e o acelerador.

A ligação já validada é UART **9600 baud, 8N1**, com sinais de **3,3 V**:

| Adaptador USB–TTL | DE2-115, conector JP5 |
| --- | --- |
| TXD | pino físico 1, GPIO[0], AB22, entrada RX da FPGA |
| RXD | pino físico 2, GPIO[1], AC15, saída TX da FPGA |
| GND | pino físico 12, terra comum |

No arranjo validado com os dois USB no mesmo computador, o terra também
é compartilhado pelo USB-Blaster. Não conecte os pinos de alimentação
3V3/5V do adaptador à placa. O USB-Blaster carrega o programa; o adaptador
USB–TTL transporta as imagens. São conexões distintas.

## 2. Compilar e carregar o programa C

O BSP fornece as definições da CPU, memórias e periféricos ao programa.
O ELF é o executável do Nios II. Siga a preparação do ambiente e a geração
do BSP de [integração do Nios II](integracao_nios.md), usando como pasta
`$build` o caminho `nios_software/build/nios/uart-image` e o `.sopcinfo`
do sistema acelerado atual. Não use o Makefile do firmware ISMCE nesta pasta.

Depois de gerar o BSP, substitua a geração do Makefile pelos comandos abaixo.
As variáveis `$nios`, `$quartus` e `$build` e o PATH são os mesmos definidos
na preparação do ambiente. Execute no PowerShell:

```powershell
Push-Location $build
& "$nios/sdk2/bin/nios2-app-generate-makefile.exe" --bsp-dir bsp --app-dir . --elf-name uart_image.elf --src-files src/preprocess.c src/poly.c src/ransac.c src/render.c src/lane.c src/consensus_accel.c nios/entry.c nios/uart_image.c --set APP_INCLUDE_DIRS "include nios" --set APP_CFLAGS_DEFINED_SYMBOLS "-DLANE_PROFILE -DBENCH_FPU=0 -DLANE_CONSENSUS_ACCEL" --set APP_CFLAGS_OPTIMIZATION -O2 --set APP_CFLAGS_USER_FLAGS "-std=gnu11 -Wall -Wextra -Werror"
& "$nios/bin/gnu/H-x86_64-mingw32/bin/make.exe" -j2 "SHELL=C:/Program Files/Git/usr/bin/sh.exe" ABS_BSP_ROOT=.
Pop-Location

$elf = Join-Path $build 'uart_image.elf'
$srec = [IO.Path]::ChangeExtension($elf, 'srec')
& "$nios/bin/gnu/H-x86_64-mingw32/bin/nios2-elf-objcopy.exe" -O srec $elf $srec
& "$quartus/bin64/nios2-gdb-server.exe" --cable 'USB-Blaster [USB-0]' --device 1 --go --tcpport none $srec
```

Confira o término de cada comando antes de continuar. O download deve
mostrar `Verified OK` e iniciar o processador. Após desligar a placa,
carregue novamente o `.sof` e o ELF. Para testar imagens, o ELF deve ser
`uart_image.elf`, não o programa ISMCE nem a ponte de pontos/modelos.

## 3. Enviar uma imagem

No computador, instale `pyserial`, `numpy` e `opencv-python` no ambiente
Python utilizado. Na raiz do repositório, com a COM correta e sem outro
terminal ocupando a serial:

```powershell
python python/uart_image.py --port COM3 --image python/test_images/solidWhiteCurve.jpg --debug
```

O padrão é **320×180**, redimensionado com `INTER_AREA`, RGB888 intercalado,
e processamento em `double`: 1.000 tentativas, threshold 1 px, mínimo de
50 inliers, seed 42 e espessura 3 px. O resultado usa o mesmo pipeline C
da etapa 6. A opção `--debug` também recebe o RGB desenhado pela própria
placa, incluindo a curva e as marcações dos inliers.

As saídas ficam em `nios_software/results/uart/solidWhiteCurve_320x180_*`:

- `_mask.bin`: um byte 0/1 por pixel, em ordem de linhas;
- `_mask.png`: a mesma máscara, visualizada em preto e branco;
- `_model.json`: modelo, contagens, hashes e ciclos de processamento;
- `_debug.png`: RGB de debug, quando solicitado.

Use `--output caminho/prefixo` para mudar o destino. As saídas e arquivos
de compilação são locais, ignorados pelo Git. `--width` e `--height`
aceitam até 960×540; imagens com mais de 4.096 pontos extraídos são
rejeitadas pelo pipeline existente. A validação desta etapa usa 320×180.

**Aguarde:** só o envio dos 172.800 bytes RGB leva pelo menos 180 s a
9600 baud. Há ainda as confirmações dos blocos, o processamento e a volta
das saídas. O debug acrescenta aproximadamente outros 180 s de dados.
O tempo registrado em `processing_seconds` considera apenas o pipeline
na CPU de 50 MHz; não inclui a comunicação serial nem os hashes.

## Protocolo

Cada pedido começa com `A5 5A`; cada resposta, com `5A A5`. Em seguida:
comando `u8`, sequência `u16`, tamanho do payload `u16`, payload e CRC `u16`.
Inteiros são little-endian. O CRC16-CCITT-FALSE cobre cabeçalho e payload
(polinômio `0x1021`, inicial `0xFFFF`, sem reflexão/xor final).
A resposta usa `comando | 0x80`, repete a sequência e começa o payload
com um status: zero indica sucesso. Cada bloco espera sua confirmação.

| Comando | Pedido | Dados da resposta bem-sucedida, após o status |
| --- | --- | --- |
| 1, HELLO | vazio | `RIMG`, versão u8=1, largura/altura máximas u16, bloco u16=240, bytes por double u8=8 |
| 2, BEGIN_IMAGE | largura u16, altura u16, hash RGB u32 | total de bytes RGB u32 |
| 3, IMAGE_DATA | offset u32, até 240 bytes RGB | total recebido u32 |
| 4, PROCESS | vazio | encontrado u8; sete u32: pontos, inliers, modelos HW, modelos SW, hash RGB, hash máscara, hash debug; seis doubles: a, b, c, MSE, y mínimo, y máximo; ciclos u64 |
| 5, READ_OUTPUT | tipo u8 (0 máscara, 1 debug), offset u32, quantidade u16 até 240 | bytes solicitados |

Os comandos 6 e 7 acrescentam configuracao e perfil ao mesmo protocolo.
Eles exigem recompilar o firmware atualizado:

- 6, CONFIGURE: pedido `<IdIII` (iteracoes, threshold double, minimo de
  inliers, seed e espessura); resposta `<BI` (modo compilado 0/1 e clock)
  seguida dos 24 bytes de parametros confirmados. Invalida o resultado anterior.
- 7, READ_PROFILE: pedido vazio; resposta `<BI8Q` com modo, clock e oito
  contadores u64: total, preprocessamento, amostragem, modelo, consenso,
  refinamento, erro/selecao e renderizacao. Requer um resultado valido.

A selecao sem/com aceleracao e feita carregando o ELF correspondente;
CONFIGURE altera os parametros do algoritmo. A [demonstracao Python](demonstracao.md)
faz a carga e a configuracao automaticamente. Os comandos 1 a 5 mantem
seus formatos. O cliente atualizado configura o firmware antes de enviar a imagem.

A máscara trafega com oito pixels por byte, primeiro pixel no bit menos
significativo; o último byte recebe zeros no preenchimento. O cliente
descompacta para 0/1 antes de salvar. Os hashes são FNV-1a de 32 bits sobre
RGB, máscara descompactada e RGB de debug, respectivamente.

Status: 1 CRC, 2 comando, 3 tamanho, 4 estado, 5 limites, 6 erro C
(seguido do LaneStatus u32), 7 hash RGB, 8 identificação do acelerador.
O firmware descarta cabeçalhos com payload acima de 256 bytes e pacotes
parciais após dois segundos sem bytes. Não há retransmissão automática;
em caso de falha, confira a ligação e execute o cliente novamente. Um
novo BEGIN_IMAGE reinicia o recebimento sem precisar recarregar o ELF.

Os testes do cliente podem ser executados com:

```powershell
python nios_software/tests/test_uart_image.py
```

A integridade da transferência não substitui a comparação com o algoritmo
Python de referência, prevista para a etapa 8.

## LEDs durante o processamento

Os oito LEDs verdes controlados pelo Nios II (LEDG0 a LEDG7) ficam
acesos durante o processamento e apagados quando o programa aguarda
ou termina a execucao. Eles tambem apagam se o processamento retornar
um erro; o erro e informado no terminal. A recepcao e o envio dos dados
ficam fora dessa indicacao. As escritas nos LEDs ficam fora da medicao
de desempenho.

O LEDG8 continua indicando que o clock esta estabilizado, pois e ligado
diretamente a PLL no Verilog. Nao e um indicador de processamento.
