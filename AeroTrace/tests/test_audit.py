from concurrent.futures import ThreadPoolExecutor
import csv
import hashlib
import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
from zipfile import ZipFile

from aerotrace.engine import analyze
from aerotrace.export import export_package, replay
from verificar import verify

ROOT = Path(__file__).resolve().parents[1]


class AuditTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.source = self.folder / "amostra.csv"
        self.source.write_bytes((ROOT / "examples" / "serie_sintetica.csv").read_bytes())
        self.analysis = analyze(self.source)
        self.zip = self.folder / "relatorio.zip"

    def test_deterministic_bundle_and_external_digest(self):
        digest = export_package(self.analysis, self.zip)
        other = self.folder / "outro.zip"
        self.assertEqual(export_package(analyze(self.source), other), digest)
        self.assertEqual(other.read_bytes(), self.zip.read_bytes())
        self.assertEqual(verify(other, digest)[0], hashlib.sha256(self.zip.read_bytes()).hexdigest())
        self.assertTrue(replay(self.source, self.zip))
        with self.assertRaisesRegex(ValueError, "externa"):
            verify(other, "0" * 64)

    def test_zip_contains_all_records_and_evidence_refs(self):
        export_package(self.analysis, self.zip)
        with ZipFile(self.zip) as z:
            csvrows = list(csv.DictReader(io.StringIO(z.read("registros.csv").decode())))
            jsonrows = [json.loads(row) for row in z.read("registros.jsonl").splitlines()]
            self.assertEqual(len(jsonrows), len(csvrows))
            self.assertEqual(len(jsonrows), 72)
            self.assertEqual(jsonrows[40]["utc"], None)
            self.assertEqual(jsonrows[40]["horario_fonte"], self.analysis.records[40].source_time)
            self.assertEqual(csvrows[55]["origem"], "linha 57")
            audit = json.loads(z.read("auditoria.json"))
            self.assertEqual(audit["fontes"][0]["sha256"], hashlib.sha256(self.source.read_bytes()).hexdigest())
            self.assertNotIn(str(self.folder), str(audit))

    def test_replay_detects_different_source_even_for_identical_points(self):
        export_package(self.analysis, self.zip)
        self.source.write_bytes(self.source.read_bytes() + b"\n")
        with self.assertRaisesRegex(ValueError, "fontes"):
            replay(self.source, self.zip)

    def test_internal_tampering_and_unexpected_member(self):
        export_package(self.analysis, self.zip)
        bad = self.folder / "alterado.zip"
        with ZipFile(self.zip) as original, ZipFile(bad, "w") as out:
            for name in original.namelist():
                data = original.read(name)
                out.writestr(name, data[:-1] + b" " if name == "registros.csv" else data)
        with self.assertRaisesRegex(ValueError, "integridade"):
            verify(bad)
        with ZipFile(self.zip, "a") as out:
            out.writestr("extra", b"a")
        with self.assertRaisesRegex(ValueError, "Inventário"):
            verify(self.zip)

    def test_replay_catches_changed_results_even_if_hashes_recomputed(self):
        export_package(self.analysis, self.zip)
        bad = self.folder / "novo.zip"
        with ZipFile(self.zip) as a, ZipFile(bad,"w") as b:
            manifest = json.loads(a.read("manifesto.json"))
            for name in manifest["produtos"]:
                data = a.read(name)
                if name == "registros.jsonl":
                    data += b"{}\n"
                    manifest["produtos"][name] = {"bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()}
                b.writestr(name, data)
            b.writestr("manifesto.json", json.dumps(manifest))
        verify(bad)
        with self.assertRaisesRegex(ValueError, "registros.jsonl"):
            replay(self.source, bad)

    def test_csv_formula_neutralized_json_lossless(self):
        self.source.write_text("lat,lon,timestamp\n0,-1,=1+1\n", encoding="utf-8")
        export_package(analyze(self.source), self.zip)
        with ZipFile(self.zip) as a:
            record = next(csv.DictReader(io.StringIO(a.read("registros.csv").decode())))
            self.assertEqual(record["horario_fonte"], "'=1+1")
            self.assertEqual(record["longitude"], "-1.0")
            self.assertEqual(json.loads(a.read("registros.jsonl"))["horario_fonte"], "=1+1")

    def test_export_never_replaces_existing_file(self):
        self.zip.write_bytes(b"anterior")
        with self.assertRaises(ValueError):
            export_package(self.analysis, self.zip)
        self.assertEqual(self.zip.read_bytes(), b"anterior")

    def test_failed_write_leaves_no_partial_output(self):
        with patch("aerotrace.export.write_archive", side_effect=OSError("interrompido")), self.assertRaises(OSError):
            export_package(self.analysis, self.zip)
        self.assertEqual(list(self.folder.iterdir()), [self.source])

    def test_concurrent_export_only_one_wins(self):
        def attempt(_):
            try:
                return export_package(self.analysis, self.zip)
            except (ValueError, FileExistsError):
                return None
        with ThreadPoolExecutor(max_workers=2) as pool:
            outcomes = list(pool.map(attempt, range(2)))
        self.assertEqual(len([s for s in outcomes if s]), 1)
        self.assertIn(verify(self.zip)[0], outcomes)

    def test_verifier_without_site_packages(self):
        export_package(self.analysis, self.zip)
        run = subprocess.run([sys.executable, "-I", "-S", str(ROOT / "verificar.py"), str(self.zip)],
                             capture_output=True, cwd=self.folder)
        self.assertEqual(run.returncode, 0, run.stderr)

    def test_cli_pipeline_and_error_exit(self):
        def cli(*args):
            return subprocess.run([sys.executable, "-B", "-m", "aerotrace", *map(str, args)],
                                  cwd=ROOT, capture_output=True)
        for args in (("analisar", self.source, self.zip), ("verificar", self.zip),
                     ("reproduzir", self.source, self.zip)):
            result = cli(*args)
            self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(cli("verificar", self.zip, "--sha256", "0"*64).returncode, 1)

