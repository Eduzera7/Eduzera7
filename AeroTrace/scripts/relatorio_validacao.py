"""Consolida as medições existentes sem converter metas em resultados."""
import json
from pathlib import Path
import sys

def reports(evidence=None):
    folder=Path("docs/validacao-3");folder.mkdir(parents=True,exist_ok=True)
    performance=["# Desempenho medido","",
       "CSV sintético gerado localmente. A importação inclui captura, hash, conversão, índices e controle temporal. A exportação usa CSV integral. A consulta busca até 150 linhas por chave, perto da metade do projeto. RAM é o pico do processo, incluindo as bibliotecas. O ensaio verifica os atributos, horários, coordenadas e IDs de cada linha exportada, a contagem espacial e a integridade SQLite. Os valores representam execuções individuais.","",
       "| Sistema | Fontes × linhas | Importadas / exportadas | Importação (s) | Página (ms) | CSV (s) | Pico (MiB) | Banco (MiB) |",
       "|---|---:|---:|---:|---:|---:|---:|---:|"]
    files=[folder/f for f in ("100k.json","700k.json","1M.json","5M.json","10M.json")]
    if evidence:files.append(evidence/"escala-700k-windows.json")
    for f in files:
        if not f.exists():continue
        r=json.loads(f.read_text(encoding="utf-8"))
        performance.append(f"| {r['sistema'].split('-')[0]} | {r['fontes']} × {r['por_fonte']:,} | {r['importados']:,} / {r['exportados']:,} | {r['importacao_com_indices_s']:.2f} | {r['pagina_ms']:.3f} | {r['exportacao_s']:.2f} | {r['pico_rss_MiB']:.1f} | {r['banco_bytes']/1048576:.1f} |")
    for f in [folder/"responsividade-macos.json"]+([evidence/"responsividade-windows.json"] if evidence else []):
        if f.exists():
            r=json.loads(f.read_text());performance+=["",f"Janela ({f.stem.split('-')[-1]}), importação de {r['registros']:,} linhas. Com eventos solicitados a cada 50 ms, a mediana foi {r['intervalo_mediano_ms']} ms, o percentil 95 foi {r['intervalo_p95_ms']} ms e o maior intervalo foi {r['maior_intervalo_ms']} ms. Foram observadas {r['chamadas']} chamadas."]
    f=folder/"excel-macos.json"
    if f.exists():
        r=json.loads(f.read_text());performance+=["",f"Excel no Mac. {r['registros']:,} IDs conferidos em duas planilhas com {r['por_planilha'][0]:,} e {r['por_planilha'][1]} linhas de dados. A exportação levou {r['segundos_exportacao']} s."]
    performance+=["","## Repetição","","Execute os comandos na raiz do código. As bases temporárias são removidas ao terminar. As medições dependem do disco, do sistema e do perfil da fonte.","","\x60\x60\x60text","python -m scripts.escala 700000 resultado.json","python -m scripts.escala 5000000 dez-milhoes.json --fontes 2","python -m scripts.responsividade 700000 janela.json","python -m scripts.excel_escala planilha.json","\x60\x60\x60"]
    Path("docs/Desempenho.md").write_text("\n".join(performance)+"\n",encoding="utf-8")
    tests=["# Relatório de testes","","Os testes usam exclusivamente dados sintéticos. Cobrem o núcleo histórico, SHA-256, CRC, horários, ZIP, conversão de coordenadas, migração, cancelamento e encerramento abrupto com transação aberta. A suíte também verifica MBTiles, segmentação sintética, seleção, reprodução de pacotes, preservação de atributos e exportações.",""]
    if (folder/"testes-macos.txt").exists():
        lines=(folder/"testes-macos.txt").read_text().splitlines();tests.append("Mac, suíte automatizada. "+" ".join(s for s in lines if s.startswith("Ran ") or s=="OK"))
    f=folder/"testes-windows.json"
    if f.exists():
        r=json.loads(f.read_text());tests+=["",f"Windows, suíte automatizada. Sistema {r['sistema']}. {r['executados']} testes, {r['falhas']} falhas, {r['erros']} erros e {r['ignorados']} ignorados."]
    if evidence:
        f=evidence/"autoteste-windows.json"
        if f.exists():
            r=json.loads(f.read_text(encoding="utf-8"));tests+=["",f"Executável portátil aberto em {r['sistema']}, arquitetura {r['arquitetura']}. A janela percorreu {len(r['paginas'])} áreas, abriu {r['registros_conjunto']} registros, gravou {r['exportacoes']} exportações e persistiu {r['revisoes']} revisão. As chamadas de rede Python foram bloqueadas durante este teste."]
    tests+=["","As amostras e o código de geração acompanham o projeto. A auditoria distingue os ensaios do executável de testes do código-fonte. A abertura nos desktops comerciais Windows 10 e 11 x64 e no ArcGIS Pro requer validação própria."]
    Path("docs/Testes.md").write_text("\n".join(tests)+"\n",encoding="utf-8")
if __name__=="__main__":reports(Path(sys.argv[1]) if len(sys.argv)>1 else None)
