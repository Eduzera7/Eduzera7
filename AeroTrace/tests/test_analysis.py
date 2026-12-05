import hashlib
from pathlib import Path
import shutil
import sqlite3
import struct
import tempfile
import unittest
from unittest.mock import patch
import shapefile

from aerotrace.engine import analyze
from aerotrace.model import DataError
from scripts.gerar_exemplos import crc

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"


class SyntheticCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        for src in EXAMPLES.iterdir():
            if src.is_file():
                shutil.copyfile(src, self.folder / src.name)

    def source(self, ext):
        return next(self.folder.glob("*." + ext))

    def tabular(self, text):
        p = self.source("csv")
        p.write_text(text, encoding="utf-8")
        return analyze(p)

    def gpkg_execute(self, sql, args=()):
        with sqlite3.connect(self.source("gpkg")) as db:
            db.execute(sql, args)
        db.close()


class TabularTests(SyntheticCase):
    def test_demonstration_known_anomalies(self):
        result = analyze(self.source("csv"))
        self.assertEqual(len(result.records), 72)
        self.assertEqual({r.index: r.issues for r in result.records if r.issues}, {
            19: ("DUPLICADO",), 30: ("HORA_REGRESSIVA",), 41: ("HORA_SEM_FUSO",), 56: ("POS_AUSENTE",)})
        info = result.summary()
        self.assertEqual(info["posicoes_validas"], 71)
        self.assertEqual(info["horarios_validos"], 71)
        self.assertEqual(info["registros_com_ocorrencias"], 4)
        self.assertEqual(info["fim_utc"], "2001-01-01T12:11:50.000000Z")

    def test_bom_semicolon_decimal_comma_and_offset_midnight(self):
        result = self.tabular("\ufeffhorário;lat;lon\n2001-01-01T00:01:02.03+01:30;-0,1;0,2\n")
        row = result.records[0]
        self.assertEqual((row.lat, row.lon), (-.1, .2))
        self.assertEqual(row.utc, "2000-12-31T22:31:02.030000Z")
        self.assertEqual(row.issues, ())

    def test_timestamp_field_optional(self):
        r = self.tabular("lat\tlng\n0\t0\n").records[0]
        self.assertEqual(r.issues, ("HORA_AUSENTE",))

    def test_quoted_header_with_comma_separator(self):
        r = self.tabular('"latitude","longitude","timestamp"\n"1","2","2001-01-01T12:00Z"').records[0]
        self.assertEqual((r.lat, r.lon, r.issues), (1, 2, ()))

    def test_utc_order_and_repeated_rows_across_offsets(self):
        result = self.tabular("lat,lon,timestamp\n0,0,2001-01-01T00:00:00Z\n"
                              "1,1,2001-01-02T00:00:00Z\n0,0,2001-01-01T02:00:00+02:00\n")
        self.assertEqual(result.records[-1].issues, ("HORA_REGRESSIVA", "DUPLICADO"))

    def test_positions_and_hours_never_imputed(self):
        for lat, lon, when, flags in [
            ("nan", "0", "2001-02-29T00:00:00Z", ("POS_INVALIDA", "HORA_INVALIDA")),
            ("1", "inf", "2001-01-01", ("POS_INVALIDA", "HORA_INVALIDA")),
            ("-91", "3", "2001-01-01T12:00:00", ("POS_INVALIDA", "HORA_SEM_FUSO")),
            ("0", "181", "2001-01-01T01:00:00+30:00", ("POS_INVALIDA", "HORA_INVALIDA")),
            ("", "0", "", ("POS_AUSENTE", "HORA_AUSENTE")),
            ("xyz", "0", "2001-01-01T12:00:00.0123456Z", ("POS_INVALIDA", "HORA_INVALIDA")),
        ]:
            with self.subTest(lat=lat, when=when):
                row = self.tabular(f"latitude,longitude,timestamp\n{lat},{lon},{when}\n").records[0]
                self.assertEqual((row.issues, row.lat, row.utc), (flags, None, ""))
                self.assertEqual(row.source_time, when)

    def test_csv_ref_is_last_physical_line(self):
        row = self.tabular('lat,lon,obs\n1,2,"a\nb"\n').records[0]
        self.assertEqual(row.ref, "linha 3")

    def test_structural_errors_abort_entire_source(self):
        for csv in ("lat,lat,lon\n0,0,0", "lat,lon,longitude\n0,0,0", "lat,longerrado\n0,0",
                    "lat,lon,time,utc\n0,0,,", "lat,lon\n1,2\n3", 'lat,lon\n1,"2',
                    "lat,lon\n", "latitude,longitude,\n0,2,"):
            with self.subTest(csv=csv), self.assertRaises(DataError):
                self.tabular(csv)

    def test_encoding_error(self):
        self.source("csv").write_bytes(b"lat,lon\n1,\xff")
        with self.assertRaises(DataError):
            analyze(self.source("csv"))

    def test_input_limits(self):
        with patch("aerotrace.model.MAX_RECORDS", 1), self.assertRaises(DataError):
            analyze(self.source("csv"))
        with patch("aerotrace.source.MAX_BYTES", 1), self.assertRaises(DataError):
            analyze(self.source("csv"))

    def test_source_change_during_capture(self):
        from aerotrace import source
        real = source.stamp
        def changed(path):
            result = real(path)
            return (*result[:-1], object())
        with patch.object(source, "stamp", changed), self.assertRaisesRegex(DataError, "mudou"):
            analyze(self.source("csv"))

    def test_originals_unchanged_and_hashes_match(self):
        before = {p.name: (p.stat().st_mtime_ns, hashlib.sha256(p.read_bytes()).hexdigest())
                  for p in self.folder.iterdir()}
        for ext, files in (("csv", 1), ("fit", 1), ("gpkg", 1), ("shp", 5)):
            result = analyze(self.source(ext))
            self.assertEqual(len(result.sources), files)
            for meta in result.sources:
                self.assertEqual(meta["sha256"], before[meta["nome"]][1])
        after = {p.name: (p.stat().st_mtime_ns, hashlib.sha256(p.read_bytes()).hexdigest())
                 for p in self.folder.iterdir()}
        self.assertEqual(before, after)


class FitTests(SyntheticCase):
    def test_semicircles_and_utc(self):
        result = analyze(self.source("fit"))
        r = result.records[2]
        self.assertEqual((r.lat, r.lon), (8192 * 180/2**31, -16384 * 180/2**31))
        self.assertEqual(r.utc, "2001-01-01T12:00:20.000000Z")
        self.assertEqual(r.issues, ())

    def test_crc_and_truncation(self):
        p = self.source("fit")
        raw = p.read_bytes()
        for bad in (raw[:-1], raw[:18], raw[:8] + b"bad!" + raw[12:],
                    raw[:-1] + bytes([raw[-1] ^ 1]), raw[:12] + bytes([raw[12] ^ 1]) + raw[13:]):
            with self.subTest(length=len(bad)), self.assertRaises(DataError):
                p.write_bytes(bad)
                analyze(p)

    def test_chained_files_keep_separate_time_order(self):
        p = self.source("fit")
        p.write_bytes(p.read_bytes() * 2)
        r = analyze(p)
        self.assertEqual(len(r.records), 6)
        self.assertEqual(len(r.layers), 2)
        self.assertEqual(r.summary()["por_codigo"], {})
        self.assertEqual(r.reading["mensagens_record"], 6)
        self.assertEqual(r.reading["outras_mensagens"], 2)

    def test_fit_invalid_coordinate_sentinel(self):
        path = self.source("fit")
        original = path.read_bytes()
        data = bytearray(original[:-2])
        struct.pack_into("<i", data, len(data) - 8, 0x7fffffff)
        path.write_bytes(data + struct.pack("<H", crc(data)))
        row = analyze(path).records[-1]
        self.assertEqual(row.issues, ("POS_AUSENTE",))
        self.assertIsNone(row.lat)

    def test_compressed_timestamp(self):
        p = self.source("fit")
        raw = p.read_bytes()
        body = raw[14:-2]
        last = struct.unpack_from("<I", body, len(body) - 12)[0]
        def_message = struct.pack("<BBBHB", 0x42, 0, 0, 20, 2) + bytes([0,4,0x85,1,4,0x85])
        compressed = struct.pack("<Bii", 0xC0 | ((last+10) & 31), 0, 0)
        data = body + def_message + compressed
        head = raw[:4] + struct.pack("<I", len(data)) + raw[8:12]
        file = head + struct.pack("<H", crc(head)) + data
        p.write_bytes(file + struct.pack("<H", crc(file)))
        self.assertEqual(analyze(p).records[-1].utc, "2001-01-01T12:00:30.000000Z")


class SpatialTests(SyntheticCase):
    def test_multiline_shp_z_uses_only_supplied_xy_vertices(self):
        stem = self.folder / "linha"
        with shapefile.Writer(str(stem), shapeType=shapefile.POLYLINEZ) as out:
            out.field("utc", "C", size=30)
            out.linez([[(0, 0, 1), (10, 10, 2)], [(20, 20, 3), (30, 30, 4)]])
            out.record("2001-01-01T12:00Z")
        shutil.copyfile(self.source("prj"), stem.with_suffix(".prj"))
        result = analyze(stem.with_suffix(".shp"))
        self.assertEqual(len(result.records), 4)
        self.assertEqual(len({r.utc for r in result.records}), 1)
        self.assertEqual(result.records[-1].ref, "feição 1 · vértice 4")

    def test_projected_shp_axis_order(self):
        r = analyze(self.source("shp")).records[1]
        self.assertAlmostEqual(r.lon, .00089831528412, places=10)
        self.assertAlmostEqual(r.lat, .001796630568, places=10)

    def test_sidecar_is_mandatory(self):
        self.source("prj").unlink()
        with self.assertRaisesRegex(DataError, "prj"):
            analyze(self.source("shp"))

    def test_shp_bad_index_offset(self):
        p = self.source("shx")
        contents = bytearray(p.read_bytes())
        contents[103] ^= 1
        p.write_bytes(contents)
        with self.assertRaisesRegex(DataError, "SHX"):
            analyze(self.source("shp"))

    def test_shp_deleted_row_does_not_shift_attributes(self):
        p = self.source("dbf")
        data = bytearray(p.read_bytes())
        offset, size = struct.unpack_from("<HH", data, 8)
        data[offset + size] = ord("*")
        p.write_bytes(data)
        r = analyze(self.source("shp")).records
        self.assertIn("DBF_EXCLUIDO", r[1].issues)
        self.assertIsNone(r[1].lat)
        self.assertEqual(r[2].utc, "2001-01-01T12:00:40.000000Z")
        self.assertAlmostEqual(r[2].lon, .001796630568, places=10)

    def test_gpkg_all_vector_layers_and_feature_time(self):
        r = analyze(self.source("gpkg"))
        self.assertEqual(list(r.layers), ["amostras", "segmentos"])
        self.assertEqual(len(r.records), 5)
        self.assertEqual(r.records[-1].ref, "feição 1 · parte 1 · vértice 2")
        self.assertEqual(r.records[-1].utc, r.records[-2].utc)
        self.assertEqual((r.records[-1].lat, r.records[-1].lon), (.001, .002))

    def test_null_geometry_retained(self):
        self.gpkg_execute("UPDATE amostras SET geom=NULL WHERE fid=1")
        r = analyze(self.source("gpkg"))
        self.assertEqual(len(r.records), 5)
        self.assertEqual(r.records[0].issues, ("POS_AUSENTE",))

    def test_gpkg_little_and_big_endian(self):
        blob = b"GP\0\0" + struct.pack(">iBIdd", 4326, 0, 1, -.02, .03)
        self.gpkg_execute("UPDATE amostras SET geom=? WHERE fid=1", (blob,))
        r = analyze(self.source("gpkg")).records[0]
        self.assertEqual((r.lat, r.lon), (.03, -.02))

    def test_gpkg_inconsistent_geometry(self):
        for blob in (b"xx", b"GP\0\1" + struct.pack("<iBIdd", 3857, 1, 1, 0, 0),
                     b"GP\0\1" + struct.pack("<i", 4326) + b"invalid"):
            with self.subTest(blob=blob), self.assertRaises(DataError):
                self.gpkg_execute("UPDATE amostras SET geom=? WHERE fid=1", (blob,))
                analyze(self.source("gpkg"))

    def test_gpkg_crs_conflict(self):
        self.gpkg_execute("UPDATE gpkg_spatial_ref_sys SET organization_coordsys_id=3857 WHERE srs_id=4326")
        with self.assertRaisesRegex(DataError, "EPSG"):
            analyze(self.source("gpkg"))

    def test_non_spatial_sqlite_rejected(self):
        self.gpkg_execute("PRAGMA application_id=0")
        with self.assertRaisesRegex(DataError, "Identificador"):
            analyze(self.source("gpkg"))

    def test_gpkg_unsupported_layer_aborts(self):
        self.gpkg_execute("UPDATE gpkg_geometry_columns SET geometry_type_name='POLYGON' WHERE table_name='segmentos'")
        with self.assertRaisesRegex(DataError, "pontos e linhas"):
            analyze(self.source("gpkg"))

    def test_live_transaction_rejected(self):
        path = self.source("gpkg")
        Path(str(path) + "-wal").write_bytes(b"")
        with self.assertRaisesRegex(DataError, "transação"):
            analyze(path)

