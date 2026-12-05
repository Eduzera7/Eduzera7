"""Ensaio ponta a ponta. Executar na raiz: python -m scripts.escala ..."""
import argparse
import csv
from datetime import datetime, timedelta, timezone
import hashlib
import json
import os
from pathlib import Path
import platform
import sys
import tempfile
import time
from aerotrace.v3.store import database, import_file, page

from aerotrace.v3.resources import peak_mb

def run(count, sources, output):
    from aerotrace.v3.outputs import export
    with tempfile.TemporaryDirectory() as temp:
        folder=Path(temp)
        project=folder/"ensaio.at3"
        source=folder/"sintetico.csv"
        epoch=datetime(2001,1,1,tzinfo=timezone.utc)
        with source.open("w",newline="",encoding="utf-8") as f:
            w=csv.writer(f); w.writerow(["instante","latitude","longitude","amostra"])
            for i in range(count):
                w.writerow([(epoch+timedelta(seconds=i)).isoformat(),(i%151)/10000,(i%109)/10000,str(i)])
        raw_hash=hashlib.file_digest(source.open("rb"),"sha256").hexdigest()
        marks={}; phases={}; last_stage=[None,None]
        def progress(stage,n,total):
            instant=time.monotonic()
            if last_stage[0]!=stage:
                if last_stage[0]:phases[last_stage[0]]=phases.get(last_stage[0],0)+instant-last_stage[1]
                last_stage[:]=[stage,instant]
            if stage not in marks:
                marks[stage]=time.monotonic()
        started=time.monotonic()
        with database(project,create=True) as db:
            for i in range(sources):
                target=folder/f"sintetico-{i}.csv"
                os.link(source,target)
                import_file(db,target,progress=progress)
            imported=time.monotonic()
            progress("encerrado",0,0)
            n=db.execute("SELECT count(*) FROM records").fetchone()[0]
            assert n==count*sources and db.execute("SELECT count(*) FROM spatial").fetchone()[0]==n
            start=time.monotonic()
            rows=page(db,after=n//2,limit=150)
            assert len(rows)==min(150,n-n//2)
            ms=(time.monotonic()-start)*1000
            start=time.monotonic(); dest=folder/"dados.csv"; export(db,dest)
            elapsed=time.monotonic()-start
            verified=0
            with dest.open(encoding="utf-8-sig",newline="") as stream:
                for r in csv.DictReader(stream):
                    i=verified%count
                    expected_time=(epoch+timedelta(seconds=i)).isoformat()
                    attrs=json.loads(r["attrs"])
                    assert attrs==dict(instante=expected_time,latitude=str((i%151)/10000),longitude=str((i%109)/10000),amostra=str(i))
                    assert int(r["source"])==verified//count+1 and int(r["n"])==i+1
                    assert r["original"]==expected_time and r["utc"]==expected_time[:-6]+".000000Z"
                    assert float(r["lat"])==(i%151)/10000 and float(r["lon"])==(i%109)/10000 and not r["issues"]
                    verified+=1
            assert verified==n
            assert db.execute("PRAGMA integrity_check").fetchone()[0]=="ok"
            assert all(json.loads(r[0])[0]["sha256"]==raw_hash for r in db.execute("SELECT inventory FROM sources"))
        result=dict(sistema=platform.platform(),python=platform.python_version(),por_fonte=count,fontes=sources,
            importados=n,exportados=verified,importacao_com_indices_s=round(imported-started,3),
            etapas_s={k:round(v,3) for k,v in phases.items()},
            verificacao="todos os IDs, fontes, atributos originais, coordenadas, horários UTC e contagens",
            pagina_ms=round(ms,3),exportacao_s=round(elapsed,3),pico_rss_MiB=round(peak_mb(),2),
            banco_bytes=project.stat().st_size,saida_bytes=dest.stat().st_size,
            sha256_csv=hashlib.file_digest(dest.open("rb"),"sha256").hexdigest(),integridade="ok")
        output.write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding="utf-8")
        print(result,flush=True)

if __name__=="__main__":
    p=argparse.ArgumentParser(); p.add_argument("quantidade",type=int);p.add_argument("saida",type=Path);p.add_argument("--fontes",type=int,default=1)
    args=p.parse_args();run(args.quantidade,args.fontes,args.saida)
