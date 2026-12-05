"""Produtos locais da seleção: uma camada OGC e um relatório para impressão."""
from collections import Counter
from contextlib import closing
from dataclasses import asdict
from datetime import datetime, timezone
from html import escape
import json
import sqlite3
import struct
from pyproj import CRS

from . import VERSION
from .model import DataError, MESSAGES
from .project import selected_sources, selected_rows
from .storage import new_output, sha256_file

GPKG_SCHEMA = """
PRAGMA application_id=1196444487;
PRAGMA user_version=10300;
PRAGMA foreign_keys=ON;
CREATE TABLE gpkg_spatial_ref_sys (
    srs_name TEXT NOT NULL, srs_id INTEGER NOT NULL PRIMARY KEY, organization TEXT NOT NULL,
    organization_coordsys_id INTEGER NOT NULL, definition TEXT NOT NULL, description TEXT);
CREATE TABLE gpkg_contents (
    table_name TEXT NOT NULL PRIMARY KEY, data_type TEXT NOT NULL, identifier TEXT UNIQUE,
    description TEXT DEFAULT '', last_change DATETIME NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
    min_x DOUBLE, min_y DOUBLE, max_x DOUBLE, max_y DOUBLE,
    srs_id INTEGER REFERENCES gpkg_spatial_ref_sys(srs_id));
CREATE TABLE gpkg_geometry_columns (
    table_name TEXT NOT NULL REFERENCES gpkg_contents(table_name), column_name TEXT NOT NULL,
    geometry_type_name TEXT NOT NULL, srs_id INTEGER NOT NULL REFERENCES gpkg_spatial_ref_sys(srs_id),
    z TINYINT NOT NULL, m TINYINT NOT NULL, PRIMARY KEY(table_name,column_name), UNIQUE(table_name));
CREATE TABLE fontes (
    fid INTEGER PRIMARY KEY, fonte_id TEXT NOT NULL UNIQUE, arquivo TEXT NOT NULL,
    inventario_json TEXT NOT NULL, filtro_json TEXT NOT NULL, versao TEXT NOT NULL);
CREATE TABLE registros (
    fid INTEGER PRIMARY KEY, geom POINT, fonte_id TEXT NOT NULL REFERENCES fontes(fonte_id),
    arquivo TEXT NOT NULL, numero INTEGER NOT NULL, camada TEXT NOT NULL, origem TEXT NOT NULL,
    horario_fonte TEXT, utc TEXT, latitude REAL, longitude REAL, ocorrencias TEXT, UNIQUE(fonte_id,numero));
"""


def export_gpkg(items, selection, destination):
    sources = selected_sources(items, selection)
    if not sources:
        raise DataError("Importe pelo menos uma fonte.")
    with new_output(destination, ".gpkg") as temp:
        with closing(sqlite3.connect(temp)) as db, db:
            db.executescript(GPKG_SCHEMA)
            db.executemany("INSERT INTO gpkg_spatial_ref_sys VALUES (?,?,?,?,?,?)", [
                ("Undefined Cartesian SRS", -1, "NONE", -1, "undefined", ""),
                ("Undefined geographic SRS", 0, "NONE", 0, "undefined", ""),
                ("WGS 84", 4326, "EPSG", 4326, CRS.from_epsg(4326).to_wkt("WKT1_GDAL"), "")])
            for table, kind, crs in [("registros", "features", 4326), ("fontes", "attributes", None)]:
                db.execute("INSERT INTO gpkg_contents(table_name,data_type,identifier,srs_id) VALUES (?,?,?,?)",
                           (table, kind, table, crs))
            db.execute("INSERT INTO gpkg_geometry_columns VALUES ('registros','geom','POINT',4326,0,0)")
            criteria = json.dumps(asdict(selection), ensure_ascii=False, sort_keys=True)
            for s in sources:
                db.execute("INSERT INTO fontes(fonte_id,arquivo,inventario_json,filtro_json,versao) VALUES (?,?,?,?,?)",
                           (s.key, s.result.main, json.dumps(s.result.sources, ensure_ascii=False), criteria, VERSION))

            def rows():
                for source, r in selected_rows(sources, selection):
                    geom = None if r.lat is None else struct.pack("<2sBBiBIdd", b"GP", 0, 1, 4326, 1, 1, r.lon, r.lat)
                    yield (geom, source.key, source.result.main, r.index, r.layer, r.ref,
                           r.source_time or None, r.utc or None, r.lat, r.lon, "|".join(r.issues))
            db.executemany("""INSERT INTO registros(geom,fonte_id,arquivo,numero,camada,origem,
                horario_fonte,utc,latitude,longitude,ocorrencias) VALUES (?,?,?,?,?,?,?,?,?,?,?)""", rows())
            db.execute("""UPDATE gpkg_contents SET (min_x,min_y,max_x,max_y) =
                (SELECT MIN(longitude),MIN(latitude),MAX(longitude),MAX(latitude) FROM registros)
                WHERE table_name='registros'""")
            db.execute("CREATE INDEX registros_utc ON registros(utc)")
            if db.execute("PRAGMA integrity_check").fetchone() != ("ok",) or db.execute("PRAGMA foreign_key_check").fetchone():
                raise DataError("Falha na conferência do GeoPackage.")
        digest = sha256_file(temp)
    return digest


def export_report(items, selection, destination):
    sources = selected_sources(items, selection)
    if not sources:
        raise DataError("Importe pelo menos uma fonte.")
    codes, by_source = Counter(), Counter()
    total = positioned = timed = flagged = 0
    for s, r in selected_rows(sources, selection):
        total += 1
        positioned += r.lat is not None
        timed += bool(r.utc)
        flagged += bool(r.issues)
        by_source[s.key] += 1
        codes.update(r.issues)
    rows = []
    for s in sources:
        components = "".join(f"<li>{escape(f['nome'])} · {f['bytes']} bytes<br><code>{escape(f['sha256'])}</code></li>"
                             for f in s.result.sources)
        rows.append(f"<tr><th>{escape(s.result.main)}</th><td>{len(s.result.records)}</td><td>{by_source[s.key]}</td>"
                    f"<td><ul>{components}</ul></td></tr>")
    quality = "".join(f"<tr><th>{escape(desc)}</th><td>{codes[key]}</td></tr>" for key, desc in MESSAGES.items())
    date = datetime.now(timezone.utc).isoformat(timespec="seconds")
    heading = "Todas as fontes" if not selection.source else sources[0].result.main
    page = f"""<!doctype html><html lang="pt-BR"><meta charset="utf-8"><title>AeroTrace · Relatório de revisão</title>
<style>body{{font:16px/1.5 system-ui,sans-serif;color:#142f38;max-width:960px;margin:40px auto;padding:0 20px}}
h1{{font:36px Georgia,serif}}h2{{margin:30px 0 8px}}table{{border-collapse:collapse;width:100%}}
th,td{{text-align:left;vertical-align:top;padding:8px;border-bottom:1px solid #becdce}}
ul{{margin:0;padding-left:14px}}code{{font-size:11px;overflow-wrap:anywhere}}th{{font-weight:600}}
@media print{{body{{font-size:11pt;margin:0}}tr{{break-inside:avoid}}}}</style>
<h1>Relatório de revisão GPS</h1><p>AeroTrace {VERSION} · Emissão UTC {date}</p>
<p>Fonte: {escape(heading)}<br>Qualidade: {escape(selection.status)}<br>
Período UTC: {escape(selection.start or 'sem limite inicial')} a {escape(selection.end or 'sem limite final')}.</p>
<h2>Seleção</h2><p>{total} registros · {positioned} posições válidas · {timed} horários válidos ·
{flagged} registros com ocorrências.</p>
<h2>Qualidade</h2><table><thead><tr><th>Verificação</th><th>Registros</th></tr></thead><tbody>{quality}</tbody></table>
<h2>Proveniência</h2><table><thead><tr><th>Fonte</th><th>Total</th><th>Seleção</th><th>Componentes e SHA-256</th>
</tr></thead><tbody>{''.join(rows)}</tbody></table></html>"""
    with new_output(destination, ".html") as temp:
        temp.write_bytes(page.encode("utf-8"))
        digest = sha256_file(temp)
    return digest
