# AeroTrace 3.0.0

Aplicativo local em português para revisar observações históricas de GPS. O projeto em disco aceita fontes com esquemas diferentes e registra as configurações de importação e os hashes SHA-256. A unidade de contagem é a observação fornecida. O primeiro registro indica onde a gravação começa; o último indica onde ela termina.

## Primeira abertura

Extraia a distribuição Windows inteira em uma pasta local. Abra AeroTrace.exe. Escolha **Demonstração** e salve um projeto com extensão .at3. A demonstração importa 90 registros de cinco formatos. Em **Projetos**, use **Abrir** para retomar o trabalho. O código-fonte e as dependências para compilação estão no kit de manutenção.

## Uso

1. Crie um projeto e escolha **Importação de dados**. Para CSV, **Prévia e campos** exibe o cabeçalho e as primeiras linhas e guarda a associação para o arquivo escolhido. O padrão CSV é WGS84 em graus decimais. Informe o SRC quando os valores forem projetados.
2. Escolha um fuso para horários locais quando houver documentação que o sustente. O horário original e o UTC ficam em colunas separadas.
3. Examine a tabela, o mapa e os intervalos de amostragem. Duplo clique em um registro abre seus atributos. Use o mesmo filtro em tabelas, mapa, relatórios e exportações.
4. Adicione referências autorizadas e registre uma justificativa ao associar dois registros. Os estudos de trajetórias e baixa movimentação funcionam sobre cenários sintéticos identificados.
5. Exporte GeoPackage para o ArcGIS Pro ou QGIS. Abra a camada registros. A tabela fontes identifica os arquivos e seus hashes. O ZIP auditável permite conferir os bytes com verificar.py. O Excel divide planilhas quando necessário.
6. O projeto é salvo por fonte concluída. Ao terminar, feche o aplicativo antes de copiar o .at3. Use **Migrar da 2.0** para copiar um projeto anterior e validar novamente os arquivos de origem.

## Desenvolvimento

Use Python 3.13 em um ambiente virtual e instale requirements.txt. Execute python iniciar.py para abrir a janela e python -m unittest discover -s tests -v para rodar os testes. O comando python -m aerotrace.v3.cli --help lista as operações independentes da interface. A compilação nativa e o autoteste do executável estão em scripts/build-windows.ps1. Os arquivos de dependências incluem hashes das rodas Windows x64. A edição anterior continua disponível na cópia de segurança.

A documentação de metodologia, arquitetura e validação encontra-se em docs.
