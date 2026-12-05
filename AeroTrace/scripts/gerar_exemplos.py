"""Gera exemplos artificiais a partir de fórmulas e constantes, sem entradas externas."""
import argparse
import csv
from datetime import datetime, timedelta, timezone
from math import sin, cos
from pathlib import Path
import sqlite3
import struct
import shapefile
from pyproj import CRS

EPOCH = datetime(2001, 1, 1, 12, 0, tzinfo=timezone.utc)
WGS = CRS.from_epsg(4326).to_wkt("WKT1_GDAL")


def stamp(seconds):
    return (EPOCH + timedelta(seconds=seconds)).isoformat().replace("+00:00", "Z")


def csv_sample(folder):
    with (folder / "serie_sintetica.csv").open("x", encoding="utf-8", newline="") as out:
        writer = csv.writer(out, lineterminator="\n")
        writer.writerow(["timestamp", "latitude", "longitude"])
        rows = []
        for i in range(72):
            t = i / 71
            x = 0.13 * t + 0.008 * sin(t * 19)
            y = 0.012 * sin(t * 15) + 0.030 * t + 0.004 * cos(t * 29)
            rows.append([stamp(10 * i), f"{y:.7f}", f"{x:.7f}"])
        rows[18] = list(rows[17])
        rows[29][0] = stamp(265)
        rows[40][0] = rows[40][0][:-1]
        rows[55][1] = ""
        writer.writerows(rows)


def crc(data):
    value = 0
    for byte in data:
        value ^= byte
        for _ in range(8):
            value = (value >> 1) ^ (0xA001 if value & 1 else 0)
    return value


def fit_sample(folder):
    second = int((EPOCH - datetime(1989, 12, 31, tzinfo=timezone.utc)).total_seconds())
    def definition(local, global_id, fields):
        return struct.pack("<BBBHB", 0x40 | local, 0, 0, global_id, len(fields)) + bytes(
            n for field in fields for n in field)
    content = bytearray(definition(0, 0, [(0, 1, 0), (1, 2, 0x84), (2, 2, 0x84),
                                          (3, 4, 0x8c), (4, 4, 0x86)]))
    content.extend(struct.pack("<BBHHII", 0, 4, 255, 1, 1, second))
    content.extend(definition(1, 20, [(253, 4, 0x86), (0, 4, 0x85), (1, 4, 0x85)]))
    for i in range(3):
        content.extend(struct.pack("<BIii", 1, second + i * 10, i * 4096, -i * 8192))
    head = struct.pack("<BBHI4s", 14, 0x10, 2100, len(content), b".FIT")
    full = head + struct.pack("<H", crc(head)) + content
    (folder / "registros_sinteticos.fit").write_bytes(full + struct.pack("<H", crc(full)))


def shp_sample(folder):
    base = folder / "pontos_sinteticos"
    with shapefile.Writer(str(base), shapeType=shapefile.POINT) as out:
        out.field("timestamp", "C", size=30)
        for i in range(4):
            out.point(i * 100, i * 200)
            out.record(stamp(i * 20))
    base.with_suffix(".prj").write_text(CRS.from_epsg(3857).to_wkt("WKT1_ESRI"), encoding="utf-8")
    base.with_suffix(".cpg").write_bytes(b"UTF-8")
    with base.with_suffix(".dbf").open("r+b") as table:
        table.seek(1)
        table.write(bytes([101, 1, 1]))  # data sintética fixa no cabeçalho DBF


def gpkg_sample(folder):
    dest = folder / "camadas_sinteticas.gpkg"
    db = sqlite3.connect(dest)
    try:
        db.executescript("""
            PRAGMA application_id=1196444487;
            PRAGMA user_version=10400;
            CREATE TABLE gpkg_spatial_ref_sys(srs_name TEXT NOT NULL, srs_id INTEGER PRIMARY KEY,
                organization TEXT NOT NULL, organization_coordsys_id INTEGER NOT NULL,
                definition TEXT NOT NULL, description TEXT);
            CREATE TABLE gpkg_contents(table_name TEXT PRIMARY KEY, data_type TEXT NOT NULL,
                identifier TEXT UNIQUE, description TEXT DEFAULT '', last_change DATETIME NOT NULL
                DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')), min_x DOUBLE, min_y DOUBLE,
                max_x DOUBLE, max_y DOUBLE, srs_id INTEGER REFERENCES gpkg_spatial_ref_sys);
            CREATE TABLE gpkg_geometry_columns(table_name TEXT NOT NULL REFERENCES gpkg_contents,
                column_name TEXT NOT NULL, geometry_type_name TEXT NOT NULL,
                srs_id INTEGER NOT NULL REFERENCES gpkg_spatial_ref_sys, z TINYINT NOT NULL,
                m TINYINT NOT NULL, PRIMARY KEY(table_name,column_name), UNIQUE(table_name));
            CREATE TABLE amostras(fid INTEGER PRIMARY KEY, geom POINT, timestamp TEXT);
            CREATE TABLE segmentos(fid INTEGER PRIMARY KEY, geom LINESTRING, timestamp TEXT);
        """)
        db.executemany("INSERT INTO gpkg_spatial_ref_sys VALUES (?,?,?,?,?,?)",
                       [("Indefinido cartesiano", -1, "NONE", -1, "undefined", ""),
                        ("Indefinido geográfico", 0, "NONE", 0, "undefined", ""),
                        ("WGS 84", 4326, "EPSG", 4326, WGS, "")])
        for table, kind in (("amostras", "POINT"), ("segmentos", "LINESTRING")):
            db.execute("INSERT INTO gpkg_contents(table_name,data_type,srs_id,last_change) VALUES (?,?,?,?)",
                       (table, "features", 4326, stamp(0)))
            db.execute("INSERT INTO gpkg_geometry_columns VALUES (?,?,?,?,0,0)", (table, "geom", kind, 4326))
        header = b"GP\0\1" + struct.pack("<i", 4326)
        for i in range(3):
            point = header + struct.pack("<BIdd", 1, 1, i / 1000, -i / 1000)
            db.execute("INSERT INTO amostras VALUES (?,?,?)", (i + 1, point, stamp(i * 10)))
        line = header + struct.pack("<BII4d", 1, 2, 2, 0, 0, 0.002, 0.001)
        db.execute("INSERT INTO segmentos VALUES (1,?,?)", (line, stamp(0)))
        db.commit()
    finally:
        db.close()


def gpx_sample(folder):
    from xml.etree import ElementTree as ET
    root = ET.Element("gpx", xmlns="http://www.topografix.com/GPX/1/1", version="1.1", creator="AeroTrace")
    track = ET.SubElement(root, "trk")
    for j in range(2):
        segment = ET.SubElement(track, "trkseg")
        for i in range(3):
            point = ET.SubElement(segment, "trkpt", lat=f"{(i+j)/1000:.3f}", lon=f"{i/2000:.4f}")
            ET.SubElement(point, "time").text = stamp(30*j + 5*i)
    ET.ElementTree(root).write(folder / "trilha_sintetica.gpx", encoding="utf-8", xml_declaration=True)


def generate(directory):
    folder = Path(directory)
    folder.mkdir(parents=True, exist_ok=True)
    if any(folder.iterdir()):
        raise ValueError("Escolha uma pasta vazia para os exemplos.")
    for generator in (csv_sample, fit_sample, shp_sample, gpkg_sample, gpx_sample):
        generator(folder)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("pasta", type=Path)
    generate(parser.parse_args().pasta)

