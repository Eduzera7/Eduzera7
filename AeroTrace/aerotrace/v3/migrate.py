import json
from pathlib import Path
import tempfile
import shutil
from ..project import open_project
from ..storage import new_output,sha256_file
from ..model import DataError
from .store import database,import_file,emit

def migrate(old,dest):
    old=Path(old).resolve();dest=Path(dest).resolve()
    if old==dest or dest.exists():
        raise DataError("Escolha um novo arquivo de projeto.")
    backup=dest.with_name(dest.stem+"-original-2.0.aerotrace")
    with new_output(backup,".aerotrace") as tmp:
        shutil.copyfile(old,tmp)
    # O caminho relativo das fontes é relativo ao projeto original.
    if sha256_file(old)!=sha256_file(backup):
        raise DataError("O projeto mudou durante a cópia.")
    items,selected=open_project(old)
    with new_output(dest,".at3") as temp, tempfile.TemporaryDirectory(dir=dest.parent) as folder:
        project=Path(folder)/"migracao.at3"
        with database(project,create=True) as db:
            for s in items:
                import_file(db,s.path,expected=s.result.sources)
            with db:
                emit(db,"Migração 2.0",dict(original=old.name,backup=backup.name,sha256=sha256_file(backup),filtro_anterior=vars(selected)))
            if db.execute("PRAGMA integrity_check").fetchone()[0]!="ok":
                raise DataError("Integridade do banco inválida.")
        shutil.copyfile(project,temp)
    return backup
