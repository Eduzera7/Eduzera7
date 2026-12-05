# Arquitetura e manutenção

A janela Tk 8.6 usa os leitores e verificações de integridade da 2.0. O módulo aerotrace.v3 trata os projetos em disco e a interface da 3.0. Mantivemos Tk para aproveitar os recursos de acessibilidade do sistema, o empacotamento e os testes existentes. O desempenho depende do processamento fora da interface e das consultas SQLite. Uma migração de toolkit exigiria outra qualificação de acessibilidade e distribuição.

## Caminho dos dados

1. A entrada local é inventariada. As partes do SHP têm hashes separados. A cópia temporária é feita em blocos de 1 MiB e a identidade do arquivo é conferida antes e depois. A leitura posterior usa essa cópia. O inventário inclui nome, bytes e SHA-256.
2. Os leitores emitem observações. Lotes de até 4.096 registros chegam à tabela records. A coluna attrs guarda os atributos originais em JSON. Cada linha aponta para a fonte, camada e referência original. Colunas separadas guardam a posição transformada e o tempo normalizado.
3. A transação por fonte abrange registros, índice R*Tree, controles de duplicação e inversão, inventário e evento de importação. O projeto usa SQLite WAL, chaves estrangeiras, tabelas temporárias em disco e cache por conexão de aproximadamente 16 MiB. O pico de memória total inclui bibliotecas, interface, feição atual e caches adicionais do sistema.
4. Os índices source_rows, chronological e timeline atendem paginação e pesquisas temporais. A navegação busca a próxima chave. A tabela exibe até 150 linhas por página. No mapa, cada célula e categoria mostra um representante real, acompanhado da quantidade de observações na janela. A consulta de exportação percorre todos os registros do filtro.
5. Cada tarefa da janela abre sua própria conexão. Somente a thread principal toca nos componentes gráficos. O cancelamento é verificado entre blocos e no progress handler do SQLite. O primeiro registro de uma nova fonte só fica visível aos leitores depois do commit. Uma queda descarta a transação em curso e preserva as fontes já confirmadas.
6. As fontes são processadas em sequência dentro de uma seleção múltipla. Identidade inclui componentes e opções. Importar a mesma fonte com a mesma configuração é idempotente. Configurações diferentes geram uma nova entrada. A retomada ocorre por fonte concluída. Reserve espaço para a cópia, o banco, o WAL, índices temporários e a saída.

## Contratos para validação independente

O arquivo .at3 é SQLite com application_id hexadecimal 41545233 e user_version 1. A tabela sources descreve cada entrada. records contém id, source, n, layer, ref, original, utc, lat, lon, attrs e issues. spatial aponta ao mesmo id. events e reviews mantêm histórico. O identificador é estável dentro do projeto. Projetos distintos devem ser comparados pelo inventário, pela configuração, pela referência e pelos valores.

Use sqlite3 em modo somente leitura e confira PRAGMA integrity_check, PRAGMA foreign_key_check e SELECT rtreecheck('spatial'). A assinatura criptográfica dos arquivos de entrada exige uma referência externa confiável. O banco SQLite local pode ser editado por quem tiver acesso de escrita. Para conservar uma versão auditável, exporte o pacote e guarde seu SHA-256 separadamente.

## Manutenção

Com Python 3.13, instale requirements.txt num ambiente virtual. Execute python -m unittest discover -s tests -v. Em Windows x64, scripts/build-windows.ps1 usa rodas com hashes, gera o executável, abre a janela, importa exemplos e valida nove exportações. O build tenta criar também o instalador quando o compilador Inno Setup 6 está presente. O ambiente de desenvolvimento utiliza rede somente para obtenção das ferramentas.

O CLI anterior permanece em python -m aerotrace e mantém os contratos e limites dos comandos antigos. Para volumes grandes, abra a janela 3.0 ou use python -m aerotrace.v3.cli. Exemplo de fluxo independente:

```text
python -m aerotrace.v3.cli criar revisao.at3
python -m aerotrace.v3.cli importar revisao.at3 examples/serie_sintetica.csv
python -m aerotrace.v3.cli qualidade revisao.at3
python -m aerotrace.v3.cli exportar revisao.at3 resultado.gpkg
python -m aerotrace.v3.cli exportar revisao.at3 pacote.zip
python verificar.py pacote.zip
python -m aerotrace.v3.cli reproduzir pacote.zip examples
```

Para migrar, use Projetos e Migrar da 2.0. O aplicativo guarda uma cópia do manifesto anterior, verifica os hashes das fontes e só publica o .at3 após validar o novo banco. O evento de migração registra o filtro anterior. O usuário pode aplicá-lo novamente na interface 3.0.

Para alterar regras, versione a metodologia, conserve os casos antigos e gere novas referências com origem identificada. Valide o leitor, a janela e o executável distribuído. Faça cópias de projetos fechados. Com a janela aberta, o WAL pode conter alterações recentes.
