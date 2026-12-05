from contextlib import closing
from pathlib import Path
import json
import shutil
import sqlite3
import struct
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from aerotrace.engine import analyze
from aerotrace.export import replay
from aerotrace.model import DataError
from aerotrace.products import export_gpkg, export_report
from aerotrace.project import Selection, import_sources, open_project, save_project, selected_rows

ROOT = Path(__file__).resolve().parents[1]
EXAMPLES = ROOT / "examples"
CSV = EXAMPLES / "serie_sintetica.csv"
FIT = EXAMPLES / "registros_sinteticos.fit"


class V2Cases(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)

    def test_multi_all_formats(self):
        sources = import_sources([p for p in sorted(EXAMPLES.iterdir())
                                 if p.suffix in (".csv", ".gpkg", ".shp", ".fit", ".gpx")])
        rows = list(selected_rows(sources, Selection()))
        self.assertEqual(len(sources), 5)
        self.assertEqual(len(rows), 90)
        self.assertEqual(sum(r.lat is not None for s, r in rows), 89)
        self.assertEqual(sum(bool(r.issues) for s, r in rows), 4)

    def test_add_existing_and_atomic_failure(self):
        sources = import_sources([CSV, CSV])
        self.assertEqual(len(import_sources([CSV], sources)), 1)
        with self.assertRaises(DataError):
            import_sources([FIT, self.dir/"ausente.fit"], sources)
        self.assertEqual(len(sources), 1)

    def test_same_basename_distinct_sources(self):
        a, b = self.dir/"A", self.dir/"B"
        a.mkdir()
        b.mkdir()
        for i, p in enumerate((a, b)):
            (p/"igual.csv").write_text(f"lat,lon\n0,{i}\n")
        items = import_sources([a/"igual.csv", b/"igual.csv"])
        self.assertEqual(len(items), 2)
        self.assertNotEqual(items[0].key, items[1].key)

    def test_edited_open_source_is_detected(self):
        path = self.dir/"local.csv"
        shutil.copyfile(CSV, path)
        items = import_sources([path])
        path.write_bytes(path.read_bytes()+b"\n")
        with self.assertRaisesRegex(DataError, "mudou"):
            import_sources([path], items)

    def test_limit_is_transactional(self):
        with patch("aerotrace.project.MAX_TOTAL", 3), self.assertRaises(DataError):
            import_sources([FIT, CSV])

    def test_time_and_quality_filter(self):
        sources = import_sources([CSV, FIT])

        def numbers(**criteria):
            return [r.index for _, r in selected_rows(sources, Selection(**criteria))]
        self.assertEqual(numbers(status="Com ocorrências"), [19, 30, 41, 56])
        self.assertEqual(numbers(status="HORA_SEM_FUSO"), [41])
        self.assertEqual(numbers(status="Sem posição"), [56])
        self.assertEqual(numbers(start="01/01/2001", end="2001-01-01", status="Com ocorrências"), [19, 30, 56])
        self.assertEqual(numbers(source=sources[1].key), [1, 2, 3])
        self.assertEqual(numbers(end="2000-12-31"), [])

    def test_filter_invalid_or_unknown(self):
        for bad in (dict(start="31/02/2001"), dict(start="2001-01-02", end="2001-01-01"), dict(status="incerto")):
            with self.subTest(bad=bad), self.assertRaises(DataError):
                Selection(**bad)
        with self.assertRaises(DataError):
            list(selected_rows(import_sources([CSV]), Selection(source="outra")))

    def test_project_moves_with_source_directory(self):
        a = self.dir/"arquivo"
        a.mkdir()
        shutil.copyfile(CSV, a/CSV.name)
        sources = import_sources([a/CSV.name])
        choice = Selection(sources[0].key, "Com ocorrências", "2001-01-01")
        save_project(sources, choice, a/"amostra.aerotrace")
        b = self.dir/"cópia"
        a.rename(b)
        restored, sel = open_project(b/"amostra.aerotrace")
        self.assertEqual(choice, sel)
        self.assertEqual(restored[0].path, (b/CSV.name).resolve())
        self.assertEqual(len(list(selected_rows(restored, sel))), 3)

    def test_project_hashes_include_sidecars(self):
        for p in EXAMPLES.glob("pontos_sinteticos.*"):
            shutil.copyfile(p, self.dir/p.name)
        sources = import_sources([self.dir/"pontos_sinteticos.shp"])
        project = self.dir/"meu.aerotrace"
        save_project(sources, Selection(), project)
        (self.dir/"pontos_sinteticos.cpg").write_text("utf-8")
        with self.assertRaisesRegex(DataError, "SHA-256"):
            open_project(project)

    def test_project_invalid_documents(self):
        p = self.dir/"p.aerotrace"
        for text in ("", "[]", "{}", '{"esquema":"xxx","fontes":[]}'):
            p.write_text(text)
            with self.subTest(text=text), self.assertRaises(DataError):
                open_project(p)

    def test_project_rejects_nonlocal_paths(self):
        p = self.dir/"p.aerotrace"
        save_project(import_sources([CSV]), Selection(), p)
        doc = json.loads(p.read_bytes())
        for name in ("https://example.invalid/g.csv", r"\\servidor\a.csv"):
            doc["fontes"][0]["caminho"] = name
            p.write_text(json.dumps(doc))
            with self.assertRaises(DataError):
                open_project(p)

    def test_gpkg_values_and_null_geometry(self):
        items = import_sources([CSV, FIT])
        path = self.dir/"mapa.gpkg"
        export_gpkg(items, Selection(), path)
        with closing(sqlite3.connect(path)) as db:
            self.assertEqual(db.execute("PRAGMA application_id").fetchone()[0], 0x47504b47)
            self.assertEqual(db.execute("SELECT COUNT(*),COUNT(geom) FROM registros").fetchone(), (75, 74))
            self.assertEqual(db.execute("SELECT count(*) FROM fontes").fetchone()[0], 2)
            blob, lon, lat = db.execute("SELECT geom,longitude,latitude FROM registros WHERE fid=1").fetchone()
            self.assertEqual(struct.unpack("<2sBBiBIdd", blob), (b"GP", 0, 1, 4326, 1, 1, lon, lat))
            self.assertEqual(db.execute("SELECT numero FROM registros WHERE geom IS NULL").fetchone(), (56,))
            self.assertEqual(db.execute("PRAGMA foreign_key_check").fetchall(), [])
        self.assertEqual(len(analyze(path).records), 75)

    def test_selected_gpkg_uses_original_ids(self):
        sources = import_sources([CSV, FIT])
        path = self.dir/"selecao.gpkg"
        export_gpkg(sources, Selection(source=sources[0].key, status="Com ocorrências"), path)
        with closing(sqlite3.connect(path)) as db:
            self.assertEqual([x[0] for x in db.execute("SELECT numero FROM registros ORDER BY fid")], [19, 30, 41, 56])
            inventory, criteria = db.execute("SELECT inventario_json,filtro_json FROM fontes").fetchone()
            self.assertEqual(json.loads(inventory), sources[0].result.sources)
            self.assertEqual(json.loads(criteria)["status"], "Com ocorrências")

    def test_empty_selection_writes_empty_layer(self):
        path = self.dir/"vazio.gpkg"
        export_gpkg(import_sources([FIT]), Selection(end="1990-01-01"), path)
        with closing(sqlite3.connect(path)) as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM registros").fetchone()[0], 0)
            self.assertIsNone(db.execute("SELECT min_x FROM gpkg_contents WHERE table_name='registros'").fetchone()[0])

    def test_report_and_escaping(self):
        items = import_sources([CSV])
        items[0].result.main = "<marcador>"
        path = self.dir/"revisao.html"
        export_report(items, Selection(status="Com ocorrências"), path)
        text = path.read_text("utf-8")
        self.assertIn("4 registros · 3 posições válidas · 3 horários válidos", text)
        self.assertIn("&lt;marcador&gt;", text)
        self.assertNotIn("<marcador>", text)
        self.assertIn(items[0].result.sources[0]["sha256"], text)

    def test_writers_leave_existing_file_intact(self):
        items = import_sources([CSV])
        for ext, fn in [(".gpkg", export_gpkg), (".html", export_report), (".aerotrace", save_project)]:
            p = self.dir/("x"+ext)
            p.write_bytes(b"anterior")
            with self.assertRaises(DataError):
                fn(items, Selection(), p)
            self.assertEqual(p.read_bytes(), b"anterior")

    def test_v1_package_replays(self):
        self.assertIsInstance(replay(CSV, ROOT/"tests/fixtures/pacote_v1.zip"), bool)

    def test_cli_project_to_filtered_map(self):
        project, geo = self.dir/"local.aerotrace", self.dir/"local.gpkg"
        for args in (["projeto", project, CSV, FIT, "--qualidade", "Com ocorrências"], ["conferir-projeto", project],
                     ["mapa", geo, "--projeto", project]):
            proc = subprocess.run([sys.executable, "-B", "-m", "aerotrace", *
                                  map(str, args)], cwd=ROOT, capture_output=True)
            self.assertEqual(proc.returncode, 0, proc.stderr)
        with closing(sqlite3.connect(geo)) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM registros").fetchone()[0], 4)


class GPXCases(unittest.TestCase):
    def read(self, xml):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp)/"sintetico.gpx"
            p.write_text(xml, encoding="utf-8")
            return analyze(p)

    def test_segments_stay_separate(self):
        result = analyze(EXAMPLES/"trilha_sintetica.gpx")
        self.assertEqual([len([r for r in result.records if r.layer == layer]) for layer in result.layers], [3, 3])
        self.assertEqual(len(result.records), 6)
        self.assertEqual(result.records[-1].ref, "trkpt 3")

    def test_explicit_types_and_omitted_planned_points(self):
        data = """<g:gpx xmlns:g="http://www.topografix.com/GPX/1/0" version="1.0">
        <g:wpt lat="0" lon="0"><g:time>2001-01-02T00:00:00+02:00</g:time></g:wpt>
        <g:rte><g:rtept lat="3" lon="4"/></g:rte><g:extensions><g:wpt lat="9" lon="8"/></g:extensions></g:gpx>"""
        result = self.read(data)
        self.assertEqual(len(result.records), 1)
        self.assertEqual(result.records[0].utc, "2001-01-01T22:00:00.000000Z")
        self.assertEqual(result.reading["pontos_de_rota_planejada_omitidos"], 1)

    def test_missing_position_and_timezone_are_preserved(self):
        result = self.read('<gpx xmlns="http://www.topografix.com/GPX/1/1" version="1.1"><wpt lon="3">'
                           '<time>2001-01-01T00:00</time></wpt></gpx>')
        self.assertEqual(result.records[0].issues, ("POS_AUSENTE", "HORA_SEM_FUSO"))

    def test_malformed_gpx_aborts(self):
        for xml in ["<gpx/>", "<invalid", "<!DOCTYPE gpx><gpx/>", '<gpx xmlns="http://www.topografix.com/GPX/1/1" version="1.1"><wpt><time/><time/></wpt></gpx>']:
            with self.subTest(xml=xml), self.assertRaises(DataError):
                self.read(xml)
