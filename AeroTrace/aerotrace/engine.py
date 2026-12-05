import csv
import sqlite3
import struct
import fitdecode
import shapefile
from pyproj.exceptions import ProjError

from .model import Analysis, DataError
from .source import snapshot
from .readers.gpkg import read_gpkg
from .readers.gpx import read_gpx
from .readers.shp import read_shp
from .readers.tabular import read_csv, read_fit
from pathlib import Path

READERS = {".csv": read_csv, ".fit": read_fit, ".shp": read_shp, ".gpkg": read_gpkg, ".gpx": read_gpx}


def analyze(source):
    try:
        with snapshot(source) as (path, hashes):
            result = Analysis(Path(source).name, hashes)
            READERS[path.suffix](path, result)
            if not result.records:
                raise DataError("A fonte não contém registros no perfil suportado.")
            result._previous.clear()
            result._seen.clear()
            return result
    except DataError:
        raise
    except (OSError, UnicodeError, csv.Error, sqlite3.Error, struct.error,
            fitdecode.exceptions.FitError, shapefile.ShapefileException, ProjError,
            ValueError, IndexError, TypeError, EOFError, OverflowError) as exc:
        raise DataError(f"Falha ao ler {Path(source).name}. Detalhe técnico: {exc}") from exc

