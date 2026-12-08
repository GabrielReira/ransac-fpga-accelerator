# Etapa 8 — comparação de máscaras

O comparador executa o RANSAC Python sobre os mesmos bytes RGB888 enviados
à DE2-115 e compara sua máscara com a máscara lida da placa. A referência
usa o filtro de cor, a ROI, a extração de pontos e o ajuste existentes em
`ransac.py`. O desenho da máscara segue o C, com espessura horizontal e
uma linha por altura entre o primeiro e o último inlier.

## Capturar da placa

Recompile e carregue o `ransac_ismce.elf` desta branch. O `.sof` da
plataforma com `IMG` e `MBOX` pode ser reutilizado. Use as instruções de
[compilação e carga do Nios II](../../docs/integracao_nios.md).

O parâmetro `--mask-out` baixa a máscara pelo JTAG em blocos de até 824
bytes pela `MBOX` v3 e confere o hash FNV-1a publicado pelo Nios. O RGB
permanece na memória `IMG`. A opção de captura funciona com P1 e P2,
desde que o ELF correspondente inclua esse comando. O modo com somente
métricas continua disponível ao omitir `--mask-out`.

Exemplo com as ferramentas de computador e Quartus disponíveis no PATH,
a partir da raiz do clone:

```bash
python3 nios_software/tools/ismce_run.py python/test_images/solidWhiteCurve.jpg --width 320 --height 180 --work nios_software/build/etapa8 --mask-out nios_software/build/etapa8/fpga_mask.bin &&
python3 python/comparator/compare_masks.py nios_software/build/etapa8/frame.rgb nios_software/build/etapa8/fpga_mask.bin --width 320 --height 180 --out nios_software/build/etapa8/solidWhiteCurve
```

No Windows, passe `--quartus-stp` e `--reference-exe` ao comando de
captura quando necessário, conforme o guia de integração. Se mudar
iterações, limiar, seed, inliers mínimos ou espessura na captura, repita
os mesmos valores no comparador. O ISMCE transmite o limiar arredondado
a milésimos de pixel. O modo JTAG independe do transporte completo de
imagens via UART previsto na etapa 7.

## Interpretar o relatório

| Métrica | O que mede |
| --- | --- |
| IoU exata | Pixels em comum divididos pelos pixels marcados em pelo menos uma das máscaras. |
| F1 tolerante | Média harmônica de precisão e revocação. Para cada pixel marcado, procura um pixel da outra máscara na mesma linha, dentro da tolerância horizontal. |
| Desvio horizontal médio | Diferença absoluta entre os centros das marcações nas linhas em que ambas as máscaras têm faixa. |

O critério inicial de `PASS` é F1 tolerante de pelo menos **0,95** a
**±2 px**. Os parâmetros `--min-f1` e `--tolerance` ajustam o critério.
A tolerância acomoda diferenças de arredondamento e amostragem entre
Python e C. O relatório inclui a IoU exata para mostrar qualquer efeito
dessas diferenças. Duas máscaras vazias são consideradas concordantes e
o programa informa explicitamente que os dois resultados ficaram vazios.
Uma máscara vazia e outra com faixa dão F1 zero.

Com `--out`, saem duas máscaras PNG, um relatório JSON e uma sobreposição
na imagem. Verde indica pixels em comum, magenta indica só Python e
ciano indica só a máscara recebida. O código de saída é `0` se passar,
`1` se ficar abaixo do critério e `2` se a entrada for inválida.

## Ensaiar no computador

O comparador também aceita a máscara binária produzida pela CLI C do
computador. Isso testa o formato e a comparação antes de usar a placa.
Use `prepare_rgb.py` e `lane_detect` para gerar `frame.rgb` e
`*_mask.bin`, conforme o [README do C](../../nios_software/README.md).
Examine as máscaras com as mesmas dimensões do RGB.

Uma execução local nas seis imagens, a 320×180, usou C em `double`,
1.000 iterações, seed 42 e os critérios padrão.

| Imagem | IoU exata | F1 a ±2 px | Resultado |
| --- | ---: | ---: | --- |
| solidWhiteCurve | 1,000 | 1,000 | PASS |
| solidWhiteRight | 1,000 | 1,000 | PASS |
| solidYellowCurve | 0,946 | 0,992 | PASS |
| solidYellowCurve2 | 0,981 | 1,000 | PASS |
| solidYellowLeft | 0,354 | 0,840 | FAIL |
| whiteCarLaneSwitch | 0,848 | 0,987 | PASS |

Na `solidYellowLeft`, Python e C fizeram 68 inliers cada, mas 232 pixels
diferiram entre as duas máscaras. Essa execução estabelece uma referência
de computador para repetir o mesmo caso na DE2-115. Os hashes FNV-1a das
seis máscaras C coincidiram com os
[registros da placa da etapa 6](../../docs/resultados/integracao_nios_2026-12-06.txt).

Para repetir os testes do comparador e da leitura do dump com NumPy e OpenCV:

```bash
python3 -m unittest discover -s python/comparator -v
python3 -m unittest discover -s nios_software/tests -p test_ismce_mask.py -v
```

Quando o Python inclui Tcl via tkinter, os testes também executam o
script de captura com uma MBOX simulada, sem Quartus ou placa.
