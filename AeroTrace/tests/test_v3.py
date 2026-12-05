import csv
from contextlib import closing
import io
import json
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch
from zipfile import ZipFile
from aerotrace.model import DataError
from aerotrace.storage import sha256_file
from aerotrace.v3.store import database,import_file,page,Cancelled,review
from aerotrace.v3.temporal import normalize,zone
from aerotrace.v3.queries import intervals,quality,extent,viewport,timeline
from aerotrace.v3.outputs import export
from aerotrace.v3.lab import study
from aerotrace.v3.migrate import migrate
from aerotrace.project import import_sources,save_project,Selection
from verificar import verify

EX=Path(__file__).resolve().parents[1]/"examples"

class Methods(unittest.TestCase):
    def test_times(self):
        for v in ("2001-01-02T03:04:05.001002Z","2001/01/02 03:04:05.001002","02/01/2001 03:04:05.001002"):
            self.assertEqual(normalize(v,zone("UTC"))[1],"2001-01-02T03:04:05.001002Z")
        self.assertEqual(normalize("02/01/2001 03:04:05.123",zone("+03:00"))[1],"2001-01-02T00:04:05.123000Z")
        self.assertEqual(normalize("2001-01-02 03:04:05",None)[2],"HORA_SEM_FUSO")
        self.assertEqual(normalize("2001-01-02 03:04:05.1234567",None)[2],"HORA_INVALIDA")
    def test_clock_change(self):
        for v in ("2024-03-31 01:15:00","2024-10-27 01:15:00"):
            self.assertIsNone(normalize(v,zone("Europe/Dublin"))[1])
    def test_lab(self):
        regular=study("Amostragem regular");noisy=study("Amostragem com ruído")
        self.assertEqual(len(regular),3);self.assertEqual(sum(r["observacoes"] for r in regular),90)
        self.assertEqual(regular[1]["distancia_geodesica_m"],0);self.assertGreater(noisy[1]["distancia_geodesica_m"],0)
        self.assertGreater(regular[1]["lacuna_anterior_s"],30)
        self.assertNotEqual(regular[0]["primeiro_utc"][:10],regular[0]["ultimo_utc"][:10])

class Project(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.dir=Path(self.temp.name);self.path=self.dir/"Projeto.at3"
        self.con=database(self.path,create=True);self.db=self.con.__enter__()
        self.addCleanup(self.con.__exit__,None,None,None)
    def csv(self,name,text):
        p=self.dir/name;p.write_text(text,encoding="utf-8");return p
    def demo(self):
        return import_file(self.db,next(EX.glob("*.csv")))
    def test_mixed_fields_duplicates(self):
        p=self.csv("a.csv","instante,position_lat,position_long,outro\n2001/01/02 02:00:00,0,0,x\n2001/01/02 02:00:00,0,0,y\n2001/01/02 01:00:00,181,0,z\n,,0,ausente\n")
        h=sha256_file(p);sid=import_file(self.db,p,{"fuso":"UTC"});self.assertEqual(import_file(self.db,p,{"fuso":"UTC"}),sid)
        other=self.csv("b.csv","t;a;b;rótulo\n2001-01-03T00:00:00Z;1;2;extra\n")
        import_file(self.db,other,{"campos":{"x":"b","y":"a","hora":"t"}})
        q=quality(self.db,source=sid);self.assertEqual(q["total"],4)
        for err in ("DUPLICADO","HORA_REGRESSIVA","POS_INVALIDA","HORA_AUSENTE","POS_AUSENTE"):self.assertEqual(q["ocorrencias"][err],1)
        self.assertEqual(json.loads(page(self.db)[0]["attrs"])["outro"],"x")
        self.assertEqual(intervals(self.db,source=sid)["lacunas"],1);self.assertEqual(sha256_file(p),h)
        self.assertEqual(len(timeline(self.db)),4);self.assertEqual(len(page(self.db,after=2,limit=1)),1)
    def test_projection(self):
        p=self.csv("m.csv","x,y\n111319.490793,0\n")
        import_file(self.db,p,{"campos":{"x":"x","y":"y"},"crs":"EPSG:3857"})
        self.assertAlmostEqual(page(self.db)[0]["lon"],1,places=7)
    def test_shp_no_shx(self):
        shp=next(EX.glob("*.shp"))
        for f in EX.glob(shp.stem+".*"):
            if f.suffix!=".shx":shutil.copyfile(f,self.dir/f.name)
        p=self.dir/shp.name;h=sha256_file(p);sid=import_file(self.db,p)
        self.assertEqual(quality(self.db,source=sid)["total"],4);self.assertFalse(p.with_suffix(".shx").exists())
        self.assertEqual(sha256_file(p),h)
    def test_archive_and_bad_member(self):
        p=self.dir/"grupo.zip"
        with ZipFile(p,"w") as z:
            z.write(next(EX.glob("*.csv")),"a/fonte.csv");z.write(next(EX.glob("*.gpx")),"b/fonte.gpx")
        sid=import_file(self.db,p);self.assertEqual(quality(self.db,source=sid)["total"],78)
        inventory=json.loads(self.db.execute("SELECT reading FROM sources").fetchone()[0]);self.assertEqual(len(inventory["componentes_internos"]),2)
        p=self.dir/"ruim.zip"
        with ZipFile(p,"w") as z:z.writestr("../fuga.csv","dados")
        with self.assertRaises(DataError):import_file(self.db,p)
        self.assertEqual(quality(self.db)["total"],78)
    def test_bad_xml(self):
        p=self.csv("ruim.kml",'<!DOCTYPE kml [<!ENTITY x "x">]><kml/>')
        with self.assertRaises(Exception):import_file(self.db,p)
        self.assertEqual(quality(self.db)["total"],0)
    def test_vector_inputs(self):
        geo=self.csv("gerado.geojson",json.dumps({"type":"FeatureCollection","features":[{"type":"Feature","properties":{"outro":"texto"},"geometry":{"type":"LineString","coordinates":[[0,0],[1,1]]}}]}))
        sid=import_file(self.db,geo)
        self.assertEqual(quality(self.db,source=sid)["total"],2)
        self.assertEqual(json.loads(page(self.db)[0]["attrs"])["outro"],"texto")
        kmz=self.dir/"dados.kmz"
        with ZipFile(kmz,"w") as z:z.writestr("doc.kml",'<kml xmlns="http://www.opengis.net/kml/2.2"><Document><Placemark><Point><coordinates>0,0</coordinates></Point></Placemark></Document></kml>')
        self.assertEqual(quality(self.db,source=import_file(self.db,kmz))["total"],1)
    def test_cancellation_and_retry(self):
        event=threading.Event()
        def stop(stage,n,total):
            if stage=="Registros lidos":event.set()
        with self.assertRaises(Cancelled):import_file(self.db,next(EX.glob("*.csv")),cancel=event,progress=stop)
        self.assertEqual(self.db.execute("SELECT count(*) FROM sources").fetchone()[0],0)
        self.demo();self.assertEqual(quality(self.db)["total"],72)
    def test_process_crash_and_retry(self):
        self.demo()
        code="""import os,sys
from aerotrace.v3.store import database,import_file
with database(sys.argv[1]) as db:
    import_file(db,sys.argv[2],progress=lambda stage,n,total:os._exit(79) if stage=='Índice espacial' else None)
"""
        r=subprocess.run([sys.executable,"-c",code,str(self.path),str(next(EX.glob("*.fit")))],check=False)
        self.assertEqual(r.returncode,79);self.assertEqual(quality(self.db)["total"],72)
        self.assertEqual(self.db.execute("PRAGMA integrity_check").fetchone()[0],"ok");import_file(self.db,next(EX.glob("*.fit")))
        self.assertEqual(quality(self.db)["total"],75)
    def test_reader_during_import(self):
        observed=[]
        def sample(stage,n,total):
            if stage=="Registros lidos":
                with database(self.path,readonly=True) as db:observed.append(quality(db)["total"])
        import_file(self.db,next(EX.glob("*.csv")),progress=sample);self.assertEqual(set(observed),{0})
    def test_view(self):
        self.demo();points=viewport(self.db,extent(self.db))
        self.assertEqual(sum(p["quantidade"] for p in points),quality(self.db)["com_posicao"])
    def test_review_and_exports(self):
        self.demo();review(self.db,"sintético","1","leitura revisada")
        for ext in ("csv","xlsx","geojson","kml","kmz","gpkg","html","pdf","zip"):
            out=self.dir/("produto."+ext)
            with self.subTest(ext=ext):
                export(self.db,out,record=1);self.assertGreater(out.stat().st_size,20)
                if ext=="zip":
                    verify(out)
                    with ZipFile(out) as z:self.assertEqual(len(z.read("registros.jsonl").splitlines()),1)
                if ext=="gpkg":
                    with closing(sqlite3.connect(out)) as db:self.assertEqual(db.execute("SELECT count(atributos_json) FROM registros").fetchone()[0],1)
                if ext=="geojson":self.assertEqual(len(json.loads(out.read_text())["features"]),1)
    def test_xlsx_split_and_text(self):
        from openpyxl import load_workbook
        p=self.csv("orig.csv","lat,lon,timestamp\n0,0,=1+1\n1,0,=2\n2,0,=3\n")
        import_file(self.db,p);out=self.dir/"saida.xlsx"
        with patch("aerotrace.v3.formats.XLSX_ROWS",2):self.assertEqual(export(self.db,out),2)
        book=load_workbook(out,read_only=True)
        try:
            self.assertEqual(len(book.sheetnames),2);self.assertEqual(book.worksheets[0]["F2"].data_type,"s")
        finally:book.close()
    def test_migration(self):
        old=self.dir/"antigo.aerotrace";source=next(EX.glob("*.csv"))
        save_project(import_sources([source]),Selection(),old);h=sha256_file(old)
        dst=self.dir/"novo.at3";backup=migrate(old,dst)
        self.assertEqual(sha256_file(backup),h);self.assertEqual(sha256_file(old),h)
        with database(dst,readonly=True) as db:self.assertEqual(quality(db)["total"],72)
    def test_tiles(self):
        from PIL import Image
        from aerotrace.v3.tiles import inspect_tiles,render_tiles
        p=self.dir/"fundo.mbtiles";buf=io.BytesIO();Image.new("RGB",(32,32),"red").save(buf,format="PNG")
        with closing(sqlite3.connect(p)) as db,db:
            db.executescript("CREATE TABLE tiles(zoom_level,tile_column,tile_row,tile_data); CREATE TABLE metadata(name,value);")
            db.execute("INSERT INTO metadata VALUES('format','png')");db.execute("INSERT INTO tiles VALUES(0,0,0,?)",(buf.getvalue(),))
        meta,stamp=inspect_tiles(p);image=render_tiles(p,stamp,meta["zoom"],(-4,-2,4,2),100,100)
        self.assertEqual(image.getpixel((50,50)),(255,0,0))

class Replay(unittest.TestCase):
    def test_selected_second_source(self):
        from aerotrace.v3.replay import reproduce
        with tempfile.TemporaryDirectory() as tmp:
            folder=Path(tmp);out=folder/"auditável.zip"
            with database(folder/"revisao.at3",create=True) as db:
                import_file(db,next(EX.glob("*.csv")));sid=import_file(db,next(EX.glob("*.fit")))
                export(db,out,source=sid,record=74)
            self.assertEqual(reproduce(out,EX),1)

class Reviewed(unittest.TestCase):
    def test_synthetic_geometry(self):
        from aerotrace.v3.lab import reviewed_features
        with tempfile.TemporaryDirectory() as tmp,database(Path(tmp)/"s.at3",create=True) as db:
            review(db,"segmento sintético",json.dumps(study("Amostragem regular")[1]),"Revisado")
            features=list(reviewed_features(db));self.assertEqual(len(features),1)
            self.assertEqual(len(features[0]["geometry"]["coordinates"]),30)
            self.assertEqual(features[0]["properties"]["amostras"][0]["id"],31)
