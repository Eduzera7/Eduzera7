# Metodologia 3.0.0

## Observações e proveniência

Uma linha CSV, uma mensagem record no FIT, um ponto de trilha GPX ou um vértice de feição documenta uma observação segundo a semântica da fonte. Para linhas SHP e GeoPackage, o horário de feição pode se repetir em vários vértices. Um identificador de registro ou de segmento pertence ao conjunto estudado. Primeiro e último registros delimitam a cobertura da gravação.

Na importação, mantenha o arquivo original e o conjunto de componentes. O CRS declarado pelo SHP/GPKG é convertido com PROJ offline, ordem longitude/latitude e transformações sem aproximação ballpark. CSV usa WGS84 em graus por padrão, com substituição manual na prévia. Campos CSV position_lat e position_long exigem confirmação das unidades da fonte. Somente o leitor FIT aplica automaticamente graus = semicírculos × 180 / 2³¹. O GeoJSON segue RFC 7946. GPX e KML usam WGS84. Um SHX ausente pode ser reconstruído lendo offsets e comprimentos do SHP temporário.

## Tempo e qualidade

O texto disponível do horário permanece na coluna original. utc usa UTC com seis casas fracionárias. Um fuso explícito prevalece. Sem fuso, a configuração da fonte governa a conversão. Horários locais ambíguos ou inexistentes ficam sem UTC. Os formatos com barras aceitam AAAA/MM/DD e DD/MM/AAAA. Para FIT e campos tipados, a representação decodificada acompanha os atributos da fonte.

A duplicação exige a mesma fonte, camada, UTC, latitude e longitude. A primeira ocorrência é preservada e as seguintes recebem um código. Uma inversão compara o instante com o último UTC válido na ordem de leitura da camada. A distribuição dos intervalos usa ordem cronológica dentro de cada fonte e camada. Os limites dos grupos são 0, 1, 10 e 60 segundos. O relatório destaca intervalos acima de 300 segundos. Uma data nova, isoladamente, não delimita um deslocamento.

Posição inválida, ausência de horário UTC e duplicação são ocorrências distintas. Um registro com uma ocorrência ainda pode conter atributos utilizáveis. Registros sem posição podem aparecer numa tabela ou exportação com geometria nula. As contagens de qualidade descrevem verificações dos dados.

## Laboratório de trajetórias e imobilidade

Os cenários internos têm 90 amostras artificiais, com espaçamento nominal de quatro segundos e duas interrupções explícitas. Uma delas atravessa a meia-noite dentro do primeiro segmento. O gerador oferece uma série regular e outra com ruído determinístico. O laboratório calcula diferenças somente entre amostras sequenciais no mesmo segmento. Um intervalo acima de 30 segundos abre outro segmento nesses cenários. Esses limiares pertencem à demonstração.

Para cada par de pontos, Geod.inv resolve o problema geodésico inverso no elipsoide WGS84. A distância calculada do segmento é a soma dos comprimentos desses arcos. A duração é a diferença entre o último e o primeiro horário observado. A distância por passo é resumida pela mediana. Mediana inferior a um metro recebe a hipótese de baixa variação entre amostras. A aderência dessa hipótese depende da frequência e do erro de medição. O cenário com ruído torna esse efeito observável. A distância calculada representa uma aproximação condicionada às amostras disponíveis. [Documentação do método geodésico](https://pyproj4.github.io/pyproj/stable/api/geod.html)

O desenho de cada segmento mostra exclusivamente suas amostras. Uma lacuna conserva duração conhecida e deslocamento desconhecido. Os resultados revisados registram cenário, versão do método, IDs inicial e final, duração, distância e justificativa humana. A associação manual de duas referências grava seus IDs e a observação do pesquisador.

## Exportação e repetição

O filtro pode restringir fonte, período UTC e ID. Os intervalos de seleção são inclusivos. A saída CSV utiliza UTF-8 com BOM e protege células textuais potencialmente interpretadas como fórmulas. O JSON dos atributos conserva os valores originais. XLSX guarda texto como texto, divide a cada 1.048.575 linhas de dados e rejeita células acima de 32.767 caracteres. GeoJSON mantém feições com geometria nula. O GeoPackage guarda as observações e uma tabela de fontes. KML permite placemarks sem posição.

Cada ZIP auditável contém inventário, opções, versões, eventos, revisões do projeto e produtos com SHA-256. A verificação independente verifica cada membro. A reprodução relê as fontes originais indicadas e compara todas as linhas normalizadas com o JSONL da seleção. Os registros históricos dos eventos e a data de emissão de um relatório pertencem à execução em que foram criados.

No ArcGIS Pro, adicione o GeoPackage a partir da pasta e abra registros. O teste independente de interoperabilidade da equipe pode incluir leitura da contagem, SRC, geometrias nulas e atributos. [Orientação da Esri](https://pro.arcgis.com/en/pro-app/latest/help/data/databases/work-with-sqlite-databases-in-arcgis-pro.htm)
