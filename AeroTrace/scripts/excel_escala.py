"""Verificação do limite físico do Excel, usando o escritor de produção."""
from contextlib import closing
from pathlib import Path
import tempfile
import time
import json
import argparse
from openpyxl import load_workbook
from aerotrace.v3.store import database
from aerotrace.v3.outputs import export
from aerotrace.v3.resources import peak_mb

def run(output):
    count=1_048_579
    with tempfile.TemporaryDirectory() as tmp:
        folder=Path(tmp);start=time.monotonic()
        with database(folder/"planilha.at3",create=True) as db:
            with db:
                db.execute("INSERT INTO sources(name,identity,inventory,options,count,role) VALUES('Sintético','excel','[]','{}',?,'observacoes')",(count,))
                db.executemany("INSERT INTO records(source,n,layer,ref,original,utc,lat,lon,attrs,issues) VALUES(1,?,'CSV',?,'',NULL,0,0,'{}','HORA_AUSENTE')",((i,str(i)) for i in range(1,count+1)))
            dest=folder/"planilha.xlsx";start=time.monotonic();sheets=export(db,dest);elapsed=time.monotonic()-start
        book=load_workbook(dest,read_only=True);counts=[];seen=0
        try:
            for sheet in book:
                rows=sheet.values;headers=next(rows);idx=headers.index("n");n=0
                for row in rows:
                    seen+=1;n+=1
                    if row[idx]!=seen:raise ValueError("Número de registro divergente.")
                counts.append(n)
        finally:book.close()
        if seen!=count or sheets!=2:raise ValueError("Divisão incompleta.")
        output.write_text(json.dumps(dict(registros=seen,por_planilha=counts,segundos_exportacao=round(elapsed,3),
            memoria_pico_MiB=round(peak_mb(),2),arquivo_bytes=dest.stat().st_size),indent=2),encoding="utf-8")
if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("saida",type=Path);run(p.parse_args().saida)
