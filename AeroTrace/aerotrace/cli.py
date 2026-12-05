import argparse
from pathlib import Path
import sys


def main(args=None):
    parser = argparse.ArgumentParser(prog="aerotrace", description="Revisão local de registros históricos de GPS.")
    commands = parser.add_subparsers(dest="command", metavar="comando")
    build = commands.add_parser("analisar", help="Analisar uma fonte e exportar o pacote.")
    build.add_argument("fonte", type=Path)
    build.add_argument("pacote", type=Path)
    repeat = commands.add_parser("reproduzir", help="Recalcular e comparar os produtos.")
    repeat.add_argument("fonte", type=Path)
    repeat.add_argument("pacote", type=Path)
    check = commands.add_parser("verificar", help="Conferir os resumos digitais de um pacote.")
    check.add_argument("pacote", type=Path)
    check.add_argument("--sha256", help="SHA-256 externo do ZIP")
    from .project import STATUS
    for cmd, desc in (("mapa", "Gravar a seleção como GeoPackage."),
                      ("relatorio", "Gravar o relatório de qualidade em HTML."),
                      ("projeto", "Salvar as referências verificáveis às fontes.")):
        tool = commands.add_parser(cmd, help=desc)
        tool.add_argument("destino", type=Path)
        tool.add_argument("fontes", nargs="*", type=Path)
        if cmd != "projeto":
            tool.add_argument("--projeto", type=Path, help="Reabrir um projeto com seu filtro salvo")
        tool.add_argument("--de", help="Primeiro dia UTC, inclusive")
        tool.add_argument("--ate", help="Último dia UTC, inclusive")
        tool.add_argument("--qualidade", choices=STATUS)
    project_check = commands.add_parser("conferir-projeto", help="Reler as fontes e verificar a seleção.")
    project_check.add_argument("arquivo", type=Path)
    options = parser.parse_args(args)
    try:
        if options.command == "conferir-projeto":
            from .project import open_project, selected_rows
            items, selection = open_project(options.arquivo)
            print(f"{len(items)} fontes conferidas; {sum(1 for _ in selected_rows(items, selection))} registros na seleção.")
        elif options.command in ("mapa", "relatorio", "projeto"):
            from dataclasses import replace
            from .products import export_gpkg, export_report
            from .project import import_sources, open_project, save_project, Selection
            project = getattr(options, "projeto", None)
            if bool(project) == bool(options.fontes):
                raise ValueError("Informe as fontes ou selecione um projeto salvo.")
            items, selected = open_project(project) if project else (import_sources(options.fontes), Selection())
            changes = {k:v for k,v in (("start", options.de), ("end", options.ate), ("status", options.qualidade)) if v is not None}
            selected = replace(selected, **changes)
            if options.command == "projeto":
                save_project(items, selected, options.destino)
                print("Projeto salvo.")
            else:
                writer = export_gpkg if options.command == "mapa" else export_report
                print("SHA-256 do arquivo: " + writer(items, selected, options.destino))
        elif options.command == "analisar":
            from .engine import analyze
            from .export import export_package
            result = analyze(options.fonte)
            digest = export_package(result, options.pacote)
            print(f"{len(result.records)} registros. SHA-256 do pacote: {digest}")
        elif options.command == "reproduzir":
            from .export import replay
            same = replay(options.fonte, options.pacote)
            print("Fontes, receita e produtos reproduzidos.")
            print("Versões do ambiente coincidem." if same else "As versões dos ambientes diferem.")
        elif options.command == "verificar":
            from verificar import verify
            digest, _ = verify(options.pacote, options.sha256)
            print(f"Integridade conferida. SHA-256 do pacote: {digest}")
        else:
            from .v3.desktop import launch
            launch()
        return 0
    except (ValueError, OSError) as exc:
        print(str(exc), file=sys.stderr)
        return 1

