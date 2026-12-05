import csv
import hashlib
import io
import json
from pathlib import Path
import platform
import sqlite3
import tempfile
from zipfile import ZipFile, ZipInfo

import fitdecode
import pyproj
import shapefile
import shapely

from . import VERSION
from .storage import new_output
from .model import DataError, MESSAGES
from verificar import verify


def json_bytes(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"),
                      allow_nan=False).encode("utf-8") + b"\n"


def audit(result):
    return {
        "esquema": "aerotrace.auditoria/1", "versao": VERSION, "fonte_principal": result.main,
        "fontes": result.sources, "camadas": result.layers, "leitura": result.reading, "receita": "gps-historico/1",
        "etapas": ["captura_dos_bytes", "sha256_por_componente", "leitura_estrutural",
                   "normalizacao_utc_e_epsg4326", "qualidade_em_ordem_de_origem", "exportacao"],
        "ambiente": {"python": platform.python_version(), "sqlite": sqlite3.sqlite_version,
                     "fitdecode": fitdecode.__version__, "pyshp": shapefile.__version__,
                     "pyproj": pyproj.__version__, "proj": pyproj.proj_version_str,
                     "shapely": shapely.__version__, "geos": shapely.geos_version_string},
    }


def record_values(r):
    return {"n": r.index, "camada": r.layer, "origem": r.ref, "horario_fonte": r.source_time,
            "utc": r.utc or None, "latitude": r.lat, "longitude": r.lon, "ocorrencias": list(r.issues)}


def safe_cell(value):
    if isinstance(value, str) and value.lstrip().startswith(("=", "+", "-", "@")):
        return "'" + value
    return value


def csv_rows(records):
    buffer = io.StringIO(newline="")
    writer = csv.writer(buffer, lineterminator="\n", quoting=csv.QUOTE_ALL)
    keys = ("n", "camada", "origem", "horario_fonte", "utc", "latitude", "longitude", "ocorrencias")
    writer.writerow(keys)
    yield buffer.getvalue().encode("utf-8")
    for record in records:
        buffer.seek(0)
        buffer.truncate()
        row = record_values(record)
        row["ocorrencias"] = "|".join(row["ocorrencias"])
        writer.writerow([safe_cell(row[key]) for key in keys])
        yield buffer.getvalue().encode("utf-8")


def write_archive(result, path):
    with ZipFile(path, "w") as archive:
        products = {}
        def write(name, chunks):
            # Metadados fixos e armazenamento sem compressão para repetição byte a byte.
            info = ZipInfo(name, (1980, 1, 1, 0, 0, 0))
            info.create_system = 3
            info.external_attr = 0o100644 << 16
            digest, size = hashlib.sha256(), 0
            with archive.open(info, "w") as target:
                for chunk in chunks:
                    target.write(chunk)
                    digest.update(chunk)
                    size += len(chunk)
            return {"bytes": size, "sha256": digest.hexdigest()}

        products["auditoria.json"] = write("auditoria.json", [json_bytes(audit(result))])
        quality = {**result.summary(), "regras": MESSAGES}
        products["qualidade.json"] = write("qualidade.json", [json_bytes(quality)])
        products["registros.csv"] = write("registros.csv", csv_rows(result.records))
        products["registros.jsonl"] = write("registros.jsonl", (json_bytes(record_values(r)) for r in result.records))
        write("manifesto.json", [json_bytes({"esquema": "aerotrace.pacote/1", "produtos": products})])


def export_package(result, destination):
    with new_output(destination, ".zip") as temp:
        write_archive(result, temp)
        digest, _ = verify(temp)
    return digest


def replay(source, package):
    from .engine import analyze
    digest, old_manifest = verify(package)
    with ZipFile(package) as archive:
        old_audit = json.loads(archive.read("auditoria.json"))
    if not isinstance(old_audit, dict):
        raise DataError("Documento de auditoria inválido.")
    result = analyze(source)
    current = audit(result)
    if old_audit.get("fontes") != current["fontes"]:
        raise DataError("Os nomes, comprimentos ou SHA-256 das fontes divergem.")
    if old_audit.get("versao") not in {"1.0.0", "2.0.0", VERSION}:
        raise DataError("Versão de auditoria incompatível.")
    for key in ("esquema", "fonte_principal", "camadas", "leitura", "receita", "etapas"):
        if old_audit.get(key) != current[key]:
            raise DataError(f"A reprodução diverge no campo de auditoria «{key}».")
    with tempfile.TemporaryDirectory() as folder:
        fresh = Path(folder) / "repeticao.zip"
        write_archive(result, fresh)
        _, new_manifest = verify(fresh)
    for name in ("registros.csv", "registros.jsonl", "qualidade.json"):
        if old_manifest["produtos"][name] != new_manifest["produtos"][name]:
            raise DataError(f"Resultado divergente ao reproduzir {name}.")
    verify(package, digest)
    return old_audit.get("ambiente") == current["ambiente"]

