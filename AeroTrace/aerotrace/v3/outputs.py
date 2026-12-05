"""Exportação integral da seleção, em fluxo e com publicação atômica."""
import csv
from pathlib import Path
from ..storage import new_output
from .store import selection

def write_csv(db,path,where,args):
    with path.open("w",newline="",encoding="utf-8-sig") as f:
        cur=db.execute(f"SELECT r.* FROM records r WHERE {where} ORDER BY id",args)
        w=csv.writer(f)
        w.writerow([c[0] for c in cur.description])
        from ..export import safe_cell
        for row in cur:
            values=list(row)
            for i in (3,4,5):  # texto de camada, referência e horário original
                values[i]=safe_cell(values[i])
            w.writerow(values)

def export(db,destination,**filters):
    path=Path(destination)
    where,args=selection(**filters)
    with new_output(path,path.suffix.lower()) as temp:
        if path.suffix.lower()==".csv":
            write_csv(db,temp,where,args)
        else:
            from .formats import write
            return write(db,temp,where,args,filters)
