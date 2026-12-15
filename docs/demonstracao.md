# Teste na placa pelo Python

O teste executa o mesmo programa C no Nios II, sem e com o acelerador de
consenso. O Python envia a imagem pela UART e mostra os resultados e os
tempos medidos na placa.

## Antes de executar

Ligue a DE2-115 e mantenha o USB-Blaster e o adaptador USB–UART conectados
ao computador. Feche qualquer terminal serial que esteja usando a porta COM.

No Programmer do Quartus, carregue:

```text
quartus/RANSAC_acelerado/output_files/nios_accel/nios_accel.sof
```

Marque **Program/Configure**, clique em **Start** e aguarde **100% — Successful**.
O mesmo `.sof` serve para os dois modos. Depois de desligar a placa, será
necessário carregá-lo novamente.

Os programas C dos dois modos também precisam estar compilados:

```text
nios_software/build/nios/demonstracao/sem-acelerador/uart_image.elf
nios_software/build/nios/demonstracao/com-acelerador/uart_image.elf
```

Esses arquivos não ficam no Git. Para recompilar, veja o [guia de integração](integracao_nios.md).
No build Linux, use `APP=uart`, `REAL=double` e o `.sopcinfo` de
`nios_consensus_accel`, com `ACCEL=0` e `ACCEL=1`.

## Executar os dois modos

1. Abra `python/demonstracao.json`. Confira `porta` (por exemplo, `COM3`) e
   `quartus` (pasta da instalação). Em `imagem`, use um nome de
   `python/test_images/`, sem `.jpg`, como `solidWhiteCurve`.
2. Coloque `"aceleracao": false`, salve e execute na raiz do repositório:

   ```powershell
   python python/demonstracao.py
   ```

3. Aguarde o programa terminar e o prompt voltar.
4. Mude somente para `"aceleracao": true`, salve e repita o comando.

O Python carrega o programa C correspondente antes de cada teste.
Não precisa carregar o ELF manualmente nem gravar o `.sof` entre os modos.
LEDG0 a LEDG7 acendem durante o processamento e apagam ao terminar.
LEDG8 indica que o clock está estabilizado.

Para testar outra imagem, altere `imagem` e repita os dois modos. Os demais
parâmetros também podem ser ajustados no JSON, mas devem ser iguais nas
duas execuções. Deixe `debug` como `false` para receber apenas a máscara
e os dados do processamento. A UART usa 9600 baud.

## Ler o resultado

A saída mostra pontos, inliers, modelos avaliados no hardware e no software,
além do tempo total e do tempo de cada parte do algoritmo. Alguns modelos
são reavaliados em software quando há decisões incertas ou valores fora
da representação do acelerador.

O ganho é o tempo sem acelerador dividido pelo tempo com acelerador.
Carga do programa, envio da imagem e recebimento das saídas ficam fora
dessa medição.

A comparação usa a última execução salva do outro modo, desde que entrada,
parâmetros, clock e executáveis sejam compatíveis. A saída avisa quando
usa esse resultado salvo ou quando ainda falta executar o outro modo.
Se os modelos, as contagens ou as máscaras forem diferentes, informa erro.
O ganho só aparece com resultados iguais e uso do acelerador confirmado.

Os arquivos ficam em `nios_software/results/demonstracao/`, separados por
modo e imagem: máscara binária, PNG e JSON com modelo e tempos. Se repetir
a mesma imagem no mesmo modo, os arquivos anteriores serão sobrescritos.
O ganho usa essas últimas medidas; não é uma média. O log de carga fica
em `carregamento.log`. Essa pasta é ignorada pelo Git.

Os testes realizados estão no [registro dos resultados](resultados/demonstracao_python).
A comparação com a referência Python é um teste separado, descrito no
[guia da etapa 8](etapa8_comparador.md).
