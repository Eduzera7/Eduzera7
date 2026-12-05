"""Fontes independentes, seleção de registros e projetos locais reprodutíveis."""
from dataclasses import asdict, dataclass
from datetime import date, datetime
import hashlib
import json
import os
from pathlib import Path

from .engine import analyze
from .export import json_bytes
from .model import Analysis, DataError, MESSAGES
from .storage import new_output

MAX_SOURCES = 64
MAX_TOTAL = 500_000
STATUS = ("Todos", "Com ocorrências", "Sem ocorrências", "Sem posição", "Sem horário UTC", *MESSAGES)
SCHEMA = "aerotrace.projeto/2"


@dataclass(frozen=True)
class Source:
    path: Path
    result: Analysis
    key: str

    @classmethod
    def load(cls, path):
        path = Path(path).resolve()
        result = analyze(path)
        key = hashlib.sha256(json_bytes(result.sources)).hexdigest()
        return cls(path, result, key)


def import_sources(paths, existing=()):
    """O chamador recebe a coleção inteira somente após validar o lote."""
    items = list(existing)
    known = {s.key for s in items}
    by_path = {s.path: s.key for s in items}
    total = sum(len(s.result.records) for s in items)
    for p in dict.fromkeys(map(Path, paths)):
        s = Source.load(p)
        if s.path in by_path and by_path[s.path] != s.key:
            raise DataError(
                f"A fonte {s.result.main} mudou desde a abertura. Inicie outro projeto para a nova versão.")
        if s.key in known:
            continue
        total += len(s.result.records)
        if total > MAX_TOTAL or len(items) >= MAX_SOURCES:
            raise DataError("O projeto comporta até 64 fontes e 500.000 registros.")
        items.append(s)
        known.add(s.key)
        by_path[s.path] = s.key
    return tuple(items)


def iso_day(value):
    if not isinstance(value, str):
        raise DataError("Data inválida.")
    value = value.strip()
    if not value:
        return ""
    try:
        if "/" in value:
            return datetime.strptime(value, "%d/%m/%Y").date().isoformat()
        return date.fromisoformat(value).isoformat()
    except ValueError as exc:
        raise DataError("Informe as datas como DD/MM/AAAA ou AAAA-MM-DD.") from exc


@dataclass(frozen=True)
class Selection:
    source: str = ""
    status: str = "Todos"
    start: str = ""
    end: str = ""

    def __post_init__(self):
        if not isinstance(self.source, str) or self.status not in STATUS:
            raise DataError("Seleção de fonte ou qualidade inválida.")
        for field in ("start", "end"):
            object.__setattr__(self, field, iso_day(getattr(self, field)))
        if self.start and self.end and self.start > self.end:
            raise DataError("A data inicial é posterior à data final.")

    def accepts(self, row):
        if self.start or self.end:
            day = row.utc[:10]
            if not day or (self.start and day < self.start) or (self.end and day > self.end):
                return False
        if self.status == "Todos":
            return True
        if self.status == "Com ocorrências":
            return bool(row.issues)
        if self.status == "Sem ocorrências":
            return not row.issues
        if self.status == "Sem posição":
            return row.lat is None
        if self.status == "Sem horário UTC":
            return not row.utc
        return self.status in row.issues


def selected_sources(items, selection):
    if not selection.source:
        return items
    match = [s for s in items if s.key == selection.source]
    if not match:
        raise DataError("A fonte selecionada não pertence ao projeto.")
    return match


def selected_rows(items, selection):
    for source in selected_sources(items, selection):
        for row in source.result.records:
            if selection.accepts(row):
                yield source, row


def save_project(items, selection, destination):
    if not items:
        raise DataError("Importe pelo menos uma fonte.")
    selected_sources(items, selection)
    parent = Path(destination).resolve().parent
    records = []
    for source in items:
        try:
            path = Path(os.path.relpath(source.path, parent)).as_posix()
        except ValueError:  # volumes diferentes no Windows
            path = source.path.as_posix()
        records.append({"caminho": path, "id": source.key, "componentes": source.result.sources})
    document = {"esquema": SCHEMA, "fontes": records, "filtro": asdict(selection)}
    with new_output(destination, ".aerotrace") as temp:
        temp.write_bytes(json_bytes(document))


def open_project(path):
    path = Path(path).resolve()
    if path.stat().st_size > 4 * 1024 * 1024:
        raise DataError("Arquivo de projeto muito grande.")
    try:
        document = json.loads(path.read_bytes())
        sources = document["fontes"]
        if document["esquema"] != SCHEMA or not isinstance(sources, list) or not 1 <= len(sources) <= MAX_SOURCES:
            raise DataError("Formato de projeto inválido ou quantidade de fontes incompatível.")
        selection = Selection(**document["filtro"])
        items = []
        total = 0
        known = set()
        for entry in sources:
            local = entry["caminho"]
            if not isinstance(local, str) or not local or local.startswith(("//", "\\\\")) or "://" in local:
                raise DataError("O projeto exige caminhos de arquivos locais.")
            source = Source.load(path.parent / local)
            if source.key in known or source.key != entry["id"] or source.result.sources != entry["componentes"]:
                raise DataError(f"Inventário ou SHA-256 divergente para {source.result.main}.")
            total += len(source.result.records)
            if total > MAX_TOTAL:
                raise DataError("O projeto excede 500.000 registros.")
            known.add(source.key)
            items.append(source)
        selected_sources(items, selection)
        return tuple(items), selection
    except (json.JSONDecodeError, KeyError, TypeError, UnicodeError) as exc:
        raise DataError("Arquivo de projeto inválido ou incompleto.") from exc
