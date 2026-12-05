"""Releitura independente das fontes e comparação em fluxo com o JSONL auditado."""
import json
from pathlib import Path
import tempfile
from zipfile import ZipFile
from verificar import verify
from ..model import DataError
from .store import database,import_file,selection,check

def reproduce(package,folder,*,overrides=None,cancel=None,progress=lambda *args:None):
    digest,manifest=verify(package)
    if manifest["esquema"]!="aerotrace.pacote/3":
        raise DataError("Use a reprodução da edição 2 para pacotes anteriores.")
    folder=Path(folder).resolve()
    with ZipFile(package) as z,tempfile.TemporaryDirectory() as tmp:
        if z.getinfo("auditoria.json").file_size>64*1024**2:
            raise DataError("Auditoria demasiado grande para o perfil de reprodução.")
        doc=json.loads(z.read("auditoria.json"))
        if doc.get("metodo")!="observacoes/3.0":
            raise DataError("Metodologia incompatível.")
        with database(Path(tmp)/"reproducao.at3",create=True) as db,z.open("registros.jsonl") as stream:
            count=0
            for source in doc["fontes"]:
                name=source["name"]
                if not name or Path(name).name!=name or any(c in name for c in "/\\:"):
                    raise DataError("Nome de fonte incompatível com a reprodução local.")
                local=(overrides or {}).get(str(source["id"]),folder/name)
                sid=import_file(db,local,json.loads(source["options"]),expected=json.loads(source["inventory"]),cancel=cancel,progress=progress)
                earliest=db.execute("SELECT min(id) FROM records WHERE source=?",(sid,)).fetchone()[0]
                delta=source["primeiro_id"]-earliest
                filters={**doc["filtro"],"source":sid}
                if filters.get("record") is not None:filters["record"]-=delta
                where,args=selection(**filters)
                for row in db.execute(f"SELECT r.* FROM records r WHERE {where} ORDER BY id",args):
                    check(cancel);expected=dict(row);expected.update(id=row["id"]+delta,source=source["id"])
                    line=stream.readline()
                    if not line or json.loads(line)!=expected:
                        raise DataError(f"Reprodução divergente em {name}, registro {row['n']}.")
                    count+=1
            if stream.readline():raise DataError("O pacote contém linhas adicionais.")
    verify(package,digest)
    return count
