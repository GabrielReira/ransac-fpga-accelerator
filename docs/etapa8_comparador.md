# Etapa 8 — comparação com a referência Python

O comparador usa `python/ransac.py` e os arquivos recebidos da placa por
`python/uart_image.py`. Para cada imagem, executa a referência Python e
compara o resultado com a máscara e o modelo calculados no Nios II com o
acelerador. Os algoritmos existentes em Python, C e Verilog são preservados.

## Receber os resultados da placa

Carregue o mesmo `.sof` e o `uart_image.elf` da
[etapa 7](etapa7_uart.md). Na raiz do repositório, execute no PowerShell:

```powershell
foreach ($imagem in (Get-ChildItem python/test_images -Filter *.jpg | Sort-Object Name)) {
    python python/uart_image.py --port COM3 --image $imagem.FullName --output "nios_software/results/etapa8_uart/$($imagem.BaseName)"
    if ($LASTEXITCODE -ne 0) { throw "Falha em $($imagem.Name)" }
}
```

Isso executa o fluxo completo nas seis imagens: envio do RGB, processamento
na placa e recebimento da máscara/modelo. A comparação usa a máscara da
faixa, portanto o download opcional do RGB de debug não é necessário.
A UART permanece em 9600 baud, 8N1; aguarde a conclusão de cada imagem.

Os dois lados recebem a mesma imagem reduzida para **320×180** com
`INTER_AREA`: 1.000 tentativas, threshold de 1 px, mínimo de 50 inliers,
seed 42 e espessura 3. O programa embarcado usa `double`.

## Comparar

```powershell
python python/comparator/compare.py --fpga-dir nios_software/results/etapa8_uart
```

O comparador confere as dimensões, os parâmetros, os valores 0/1 da
máscara e os hashes do RGB e da máscara. Também verifica se a máscara
recebida corresponde ao modelo devolvido pela placa. Em caso de arquivo
ausente, resultado de outra imagem ou dado inválido, encerra com erro.

As saídas ficam em `nios_software/results/comparator/`, ignoradas pelo Git:

- `results.json`: modelos, parâmetros e todas as métricas;
- `results.csv`: tabela resumida por imagem;
- `comparison.png`: comparação visual das seis imagens;
- pastas por imagem: debug Python, máscaras e comparação individual.

Use `--output` para mudar o destino e `--images` para mudar a pasta de
imagens fonte. A comparação pode ser repetida sem a placa, usando os
arquivos já recebidos. Os hashes impedem a comparação com outro RGB.

## Como interpretar

São medidas três coisas distintas:

1. **Máscara original:** usa a mesma polilinha do OpenCV que a referência
   Python desenha, sem as marcações dos inliers, e compara com a máscara
   recebida da FPGA. IoU e Dice vão de 0 a 1; 1 indica coincidência.
2. **Máscara com largura horizontal comum:** rasteriza o modelo Python
   linha a linha, com a mesma largura horizontal de 3 pixels usada pelo C.
   Compara essa representação com a máscara real recebida da placa.
   Essa máscara auxiliar permite observar o efeito da geometria da curva
   com uma regra de desenho comum; não substitui a saída Python original.
3. **Posição da curva:** compara `x(y)` dos dois modelos nas linhas inteiras
   do trecho vertical comum. Registra erro médio, máximo e RMSE em pixels,
   além da sobreposição dos intervalos verticais.

O Python desenha uma polilinha com espessura definida pelo OpenCV; o C
preenche uma largura horizontal fixa em cada linha. Por isso, modelos
quase idênticos podem ter máscaras originais diferentes. O painel visual
mostra o debug Python à esquerda e a comparação com largura horizontal
comum à direita: magenta para Python, verde para FPGA e branco para ambos.
A imagem da direita é uma visualização feita no computador a partir da
máscara recebida; não é o RGB de debug transmitido pela placa.

A mesma seed não produz as mesmas amostras: a referência usa o gerador do
NumPy e permutações; o C usa xorshift e sorteia três índices distintos.
O ajuste numérico e a rasterização da ROI também são implementados de
formas diferentes. O relatório apresenta as diferenças medidas, sem um
limiar automático de aprovação.
Se um dos modelos estiver ausente ou não houver trecho comum, o erro da
curva fica sem valor, em vez de ser informado como zero.

Os testes do comparador são executados com:

```powershell
python python/comparator/test_compare.py
```

Eles verificam métricas conhecidas, deslocamento de um pixel, curvas sem
trecho comum, integridade dos dados e reprodução do debug Python original.

## Demonstracao de desempenho

Para escolher imagem, parametros e modo em um JSON e executar o teste
pelo Python, use o [guia da demonstracao](demonstracao.md). O programa
carrega o firmware, envia a imagem e apresenta o perfil medido na placa.
