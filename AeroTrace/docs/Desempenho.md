# Desempenho medido

CSV sintético gerado localmente. A importação inclui captura, hash, conversão, índices e controle temporal. A exportação usa CSV integral. A consulta busca até 150 linhas por chave, perto da metade do projeto. RAM é o pico do processo, incluindo as bibliotecas. O ensaio verifica os atributos, horários, coordenadas e IDs de cada linha exportada, a contagem espacial e a integridade SQLite. Os valores representam execuções individuais.

| Sistema | Fontes × linhas | Importadas / exportadas | Importação (s) | Página (ms) | CSV (s) | Pico (MiB) | Banco (MiB) |
|---|---:|---:|---:|---:|---:|---:|---:|
| macOS | 1 × 100,000 | 100,000 / 100,000 | 0.86 | 0.134 | 0.25 | 89.7 | 35.0 |
| macOS | 1 × 700,000 | 700,000 / 700,000 | 6.53 | 0.154 | 1.81 | 97.2 | 243.9 |
| macOS | 1 × 1,000,000 | 1,000,000 / 1,000,000 | 10.02 | 0.163 | 2.53 | 97.2 | 357.5 |
| macOS | 1 × 5,000,000 | 5,000,000 / 5,000,000 | 69.50 | 0.165 | 12.85 | 99.7 | 1784.6 |
| macOS | 2 × 5,000,000 | 10,000,000 / 10,000,000 | 157.78 | 0.344 | 33.76 | 116.9 | 3578.5 |

Janela (macos), importação de 700,000 linhas. Com eventos solicitados a cada 50 ms, a mediana foi 54.94 ms, o percentil 95 foi 63.5 ms e o maior intervalo foi 74.56 ms. Foram observadas 138 chamadas.

Excel no Mac. 1,048,579 IDs conferidos em duas planilhas com 1,048,575 e 4 linhas de dados. A exportação levou 37.255 s.

## Repetição

Execute os comandos na raiz do código. As bases temporárias são removidas ao terminar. As medições dependem do disco, do sistema e do perfil da fonte.

```text
python -m scripts.escala 700000 resultado.json
python -m scripts.escala 5000000 dez-milhoes.json --fontes 2
python -m scripts.responsividade 700000 janela.json
python -m scripts.excel_escala planilha.json
```
