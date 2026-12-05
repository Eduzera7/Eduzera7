from contextlib import contextmanager
import hashlib
from pathlib import Path
import tempfile

from .model import DataError

MAX_BYTES = 64 * 1024 * 1024
FORMATS = {".csv", ".fit", ".shp", ".gpkg", ".gpx"}


def inventory(path, extended=False):
    ext = path.suffix.lower()
    if ext not in FORMATS and not (extended and ext in {".geojson", ".json", ".kml", ".kmz", ".zip"}):
        raise DataError("Selecione um arquivo FIT, GPX, SHP, CSV ou GPKG.")
    if not path.is_file():
        raise DataError("Arquivo de origem inexistente.")
    if ext == ".gpkg" and any(Path(str(path) + s).exists() for s in ("-wal", "-shm", "-journal")):
        raise DataError("GeoPackage com arquivos de transação. Forneça uma cópia consolidada.")
    if ext != ".shp":
        return {ext: path}
    found = {}
    for item in path.parent.iterdir():
        key = item.suffix.lower()
        if item.stem.casefold() == path.stem.casefold() and key in {".shp", ".shx", ".dbf", ".prj", ".cpg"}:
            if key in found or not item.is_file():
                raise DataError(f"Componente SHP ambíguo ou inválido: {key}.")
            found[key] = item
    missing = {".shp", ".shx", ".dbf", ".prj"} - found.keys()
    if extended:
        missing.discard(".shx")
    if missing:
        raise DataError("Componentes SHP ausentes: " + ", ".join(sorted(missing)))
    return found


def stamp(path):
    stat = path.stat()
    return stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns


@contextmanager
def snapshot(source, *, extended=False, notify=lambda size, total: None):
    path = Path(source).absolute()
    files = inventory(path, extended)
    before = {ext: stamp(p) for ext, p in files.items()}
    expected = sum(s[2] for s in before.values())
    if not extended and expected > MAX_BYTES:
        raise DataError("O conjunto de entrada excede 64 MiB.")
    with tempfile.TemporaryDirectory(prefix="aerotrace-") as directory:
        hashes = []
        total = 0
        for ext, original in sorted(files.items()):
            dest = Path(directory) / ("fonte" + ext)
            digest = hashlib.sha256()
            size = 0
            with original.open("rb") as src, dest.open("xb") as dst:
                while block := src.read(1024 * 1024):
                    total += len(block)
                    size += len(block)
                    notify(total, expected)
                    if not extended and total > MAX_BYTES:
                        raise DataError("O conjunto de entrada excede 64 MiB.")
                    digest.update(block)
                    dst.write(block)
            hashes.append({"nome": original.name, "bytes": size, "sha256": digest.hexdigest()})
        if files != inventory(path, extended) or any(stamp(p) != before[k] for k, p in files.items()):
            raise DataError("A fonte mudou durante a leitura. Importe uma cópia estável.")
        yield Path(directory) / ("fonte" + path.suffix.lower()), hashes

