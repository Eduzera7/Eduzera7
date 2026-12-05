"""Execução independente do núcleo sem interface gráfica."""
import argparse
import json
from pathlib import Path
from .store import database,import_file
from .outputs import export
from .queries import quality,intervals
from .migrate import migrate

def main():
    p=argparse.ArgumentParser(description="AeroTrace 3 · processamento local")
    sub=p.add_subparsers(dest="acao",required=True)
    for name in ("criar","importar","exportar","qualidade","verificar","migrar"):
        q=sub.add_parser(name);q.add_argument("projeto",type=Path)
        if name=="migrar":q.add_argument("anterior",type=Path)
        if name=="importar":
            q.add_argument("fontes",nargs="+",type=Path)
            q.add_argument("--opcoes",default="{}",help="JSON com campos, crs, tipo e fuso")
        if name in ("exportar","qualidade"):
            q.add_argument("--fonte",type=int);q.add_argument("--desde");q.add_argument("--ate");q.add_argument("--registro",type=int)
        if name=="exportar":q.add_argument("destino",type=Path)
    replay=sub.add_parser("reproduzir");replay.add_argument("pacote",type=Path);replay.add_argument("pasta",type=Path)
    a=p.parse_args()
    if a.acao=="reproduzir":
        from .replay import reproduce
        print(reproduce(a.pacote,a.pasta),"registros reproduzidos.");return
    if a.acao=="migrar":
        print(migrate(a.anterior,a.projeto));return
    with database(a.projeto,create=a.acao=="criar",readonly=a.acao in ("exportar","qualidade","verificar")) as db:
        if a.acao=="importar":
            for f in a.fontes:print(f.name,import_file(db,f,json.loads(a.opcoes)))
        if a.acao=="verificar":
            checks=[db.execute("PRAGMA integrity_check").fetchone()[0],db.execute("SELECT rtreecheck('spatial')").fetchone()[0]]
            if checks!=["ok","ok"] or db.execute("PRAGMA foreign_key_check").fetchone():raise ValueError("Falha de integridade")
            print("Integridade estrutural conferida.")
        if a.acao in ("exportar","qualidade"):
            from .temporal import normalize,zone
            def bound(s,end):
                if not s:return None
                if len(s)==10:s+="T"+("23:59:59.999999Z" if end else "00:00:00Z")
                _,utc,error=normalize(s,zone("UTC"))
                if error:raise ValueError("Limite UTC inválido.")
                return utc
            filters=dict(source=a.fonte,start=bound(a.desde,False),end=bound(a.ate,True),record=a.registro)
            if filters["start"] and filters["end"] and filters["start"]>filters["end"]:raise ValueError("Período invertido.")
            if a.acao=="exportar":print(export(db,a.destino,**filters) or "Exportação concluída.")
            else:print(json.dumps([quality(db,**filters),intervals(db,**filters)],ensure_ascii=False,indent=2))
if __name__=="__main__":
    main()
