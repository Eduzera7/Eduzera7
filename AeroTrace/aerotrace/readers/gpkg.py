from contextlib import closing
import sqlite3
import struct

from pyproj import CRS
from shapely import from_wkb
from shapely.errors import GEOSException

from ..model import DataError, TIME_FIELDS, matched_field
from .spatial import append_xy, projection

TYPES = {"POINT", "MULTIPOINT", "LINESTRING", "MULTILINESTRING"}


def quoted(name):
    if not isinstance(name, str) or not name or "\0" in name:
        raise DataError("Identificador de camada inválido.")
    return '"' + name.replace('"', '""') + '"'


def unpack_geometry(blob, srs, declared):
    if (not isinstance(blob, bytes) or len(blob) < 13 or blob[:3] != b"GP\x00"
            or blob[3] & 0xE0):
        raise DataError("Cabeçalho de geometria GeoPackage inválido ou estendido.")
    flags = blob[3]
    endian = "<" if flags & 1 else ">"
    if struct.unpack_from(endian + "i", blob, 4)[0] != srs:
        raise DataError("A geometria declara um SRC diferente da camada.")
    envelope = (flags >> 1) & 7
    if envelope > 4:
        raise DataError("Envelope de geometria GeoPackage inválido.")
    offset = 8 + (0, 32, 48, 48, 64)[envelope]
    try:
        geom = from_wkb(blob[offset:])
    except GEOSException as exc:
        raise DataError("Conteúdo geométrico WKB inválido.") from exc
    if geom is None or bool(flags & 16) != geom.is_empty:
        raise DataError("Indicador de geometria vazia inconsistente.")
    kind = geom.geom_type.upper()
    if kind not in TYPES or declared not in (kind, "GEOMETRY"):
        raise DataError("Geometria fora do perfil de pontos e linhas ou incompatível com a camada.")
    return geom


def read_layer(db, row, tables, result):
    layer, column, kind, srs, contents_srs, definition, org, code = row
    if layer not in tables or srs != contents_srs or definition is None:
        raise DataError("Metadados de camada ou SRC incompletos.")
    if kind.upper() not in TYPES | {"GEOMETRY"}:
        raise DataError(f"Camada «{layer}» fora do perfil de pontos e linhas.")
    cols = list(db.execute(f"PRAGMA table_info({quoted(layer)})"))
    pk = [c[1] for c in cols if c[5] and c[2].upper() == "INTEGER"]
    if len(pk) != 1 or sum(bool(c[5]) for c in cols) != 1 or column not in [c[1] for c in cols]:
        raise DataError("Chave primária inteira ou coluna de geometria inválida.")
    names = [c[1] for c in cols if c[1] != column]
    if hasattr(result, "attrs"):
        from ..v3.inputs import fields
        when_field = fields(names, result.options.get("campos", {}))["hora"]
    else:
        when_field = matched_field([n for n in names if n != pk[0]], TIME_FIELDS)
    crs, transform = projection(definition)
    if str(org).upper() == "EPSG" and not crs.equals(CRS.from_epsg(code), ignore_axis_order=True):
        raise DataError("Código EPSG em conflito com a definição do SRC.")
    result.layers[layer] = {"crs": crs.to_string(), "srs_id": srs, "campo_horario": when_field,
                            "horario_aplica_se_a": "feição", "chave": pk[0], "feicoes": 0}
    if hasattr(result,"attrs"):
        result.layers[layer].update(atributos=names,definicao_original=definition)
    time_sql = quoted(when_field) if when_field else "NULL"
    sql = f"SELECT {quoted(pk[0])}, {quoted(column)}, {time_sql} FROM {quoted(layer)} ORDER BY {quoted(pk[0])}"
    if hasattr(result, "attrs"):
        sql = sql.replace(" FROM ", ", " + ", ".join(map(quoted, names)) + " FROM ", 1)
    for key, blob, when, *values in db.execute(sql):
        if values:
            result.attrs = dict(zip(names, values))
            base_attrs=result.attrs.copy()
        result.layers[layer]["feicoes"] += 1
        ref = f"feição {key}"
        try:
            geom = None if blob is None else unpack_geometry(blob, srs, kind.upper())
        except DataError as exc:
            raise DataError(f"{layer}, {ref}: {exc}") from exc
        if geom is None or geom.is_empty:
            append_xy(result, layer, ref, when, None, transform)
            continue
        parts = geom.geoms if geom.geom_type.startswith("Multi") else [geom]
        for part, geometry in enumerate(parts, 1):
            for vertex, point in enumerate(geometry.coords, 1):
                if values:
                    result.attrs=base_attrs.copy()
                    key="_coordenada_original"
                    while key in result.attrs:key="_"+key
                    result.attrs[key]=list(point)
                append_xy(result, layer, f"{ref} · parte {part} · vértice {vertex}", when, point, transform)


def read_gpkg(path, result):
    uri = path.as_uri() + "?mode=ro&immutable=1"
    with closing(sqlite3.connect(uri, uri=True)) as db:
        db.execute("PRAGMA trusted_schema=OFF")
        db.execute("PRAGMA query_only=ON")
        if db.execute("PRAGMA application_id").fetchone()[0] != 0x47504B47:
            raise DataError("Identificador de aplicação GeoPackage inválido.")
        if db.execute("PRAGMA quick_check").fetchall() != [("ok",)]:
            raise DataError("Falha na verificação de estrutura SQLite.")
        tables = {r[1] for r in db.execute("PRAGMA table_list") if r[2] == "table" and r[0] == "main"}
        if not {"gpkg_contents", "gpkg_geometry_columns", "gpkg_spatial_ref_sys"} <= tables:
            raise DataError("Tabelas obrigatórias do GeoPackage ausentes.")
        sql = """SELECT c.table_name, g.column_name, g.geometry_type_name, g.srs_id,
                        c.srs_id, s.definition, s.organization, s.organization_coordsys_id
                 FROM gpkg_contents c
                 LEFT JOIN gpkg_geometry_columns g ON c.table_name = g.table_name
                 LEFT JOIN gpkg_spatial_ref_sys s ON g.srs_id = s.srs_id
                 WHERE c.data_type = 'features' ORDER BY c.table_name COLLATE BINARY"""
        layers = list(db.execute(sql))
        result.reading["camadas_vetoriais"] = len(layers)
        result.reading["outros_conteudos"] = [dict(nome=name, tipo=kind) for name, kind in
            db.execute("SELECT table_name, data_type FROM gpkg_contents WHERE data_type != 'features' ORDER BY table_name")]
        if not layers:
            raise DataError("GeoPackage sem camadas vetoriais de feições.")
        for row in layers:
            if row[0] in result.layers or row[2] is None:
                raise DataError("Camada com declaração geométrica ambígua ou ausente.")
            read_layer(db, row, tables, result)

