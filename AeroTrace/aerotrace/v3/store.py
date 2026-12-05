"""Projeto SQLite. Uma transação por fonte, leitores independentes e paginação por chave."""
from contextlib import closing, contextmanager
from datetime import datetime, timezone
from pathlib import Path
import base64
import hashlib
import json
import sqlite3

from .. import VERSION
from ..model import DataError, normalized_position
from ..source import snapshot
from .inputs import read
from .temporal import normalize, zone

APP_ID = 0x41545233
SCHEMA = """
CREATE TABLE sources(id INTEGER PRIMARY KEY,name TEXT NOT NULL,identity TEXT UNIQUE,inventory TEXT NOT NULL,
    options TEXT NOT NULL,layers TEXT,reading TEXT,count INTEGER NOT NULL DEFAULT 0,role TEXT NOT NULL);
CREATE TABLE records(id INTEGER PRIMARY KEY, source INTEGER NOT NULL REFERENCES sources(id), n INTEGER NOT NULL,
    layer TEXT NOT NULL, ref TEXT NOT NULL, original TEXT, utc TEXT, lat REAL, lon REAL, attrs TEXT NOT NULL, issues TEXT NOT NULL);
CREATE INDEX chronological ON records(source,layer,utc,id) WHERE utc IS NOT NULL;
CREATE INDEX timeline ON records(utc,id) WHERE utc IS NOT NULL;
CREATE INDEX source_rows ON records(source,id);
CREATE VIRTUAL TABLE spatial USING rtree(id,minx,maxx,miny,maxy);
CREATE TABLE events(id INTEGER PRIMARY KEY, utc TEXT NOT NULL, action TEXT NOT NULL, details TEXT NOT NULL);
CREATE TABLE reviews(id INTEGER PRIMARY KEY,utc TEXT NOT NULL,kind TEXT NOT NULL,subject TEXT NOT NULL,note TEXT NOT NULL);
"""
BATCH = 4096

def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")

def encode(value):
    def fallback(obj):
        if isinstance(obj, bytes):
            return {"base64": base64.b64encode(obj).decode("ascii")}
        if isinstance(obj, (tuple,list)):
            return list(obj)
        return str(obj)
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), default=fallback, allow_nan=False)

def emit(db, action, details):
    db.execute("INSERT INTO events(utc,action,details) VALUES(?,?,?)", (now(),action,encode(details)))

@contextmanager
def database(path, *, create=False, readonly=False):
    path = Path(path).resolve()
    if create:
        with path.open("xb"):
            pass
    with closing(sqlite3.connect(path.as_uri() + ("?mode=ro" if readonly else "?mode=rw"), uri=True, timeout=15)) as db:
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA trusted_schema=OFF")
        db.execute("PRAGMA foreign_keys=ON")
        db.execute("PRAGMA cache_size=-16384")
        db.execute("PRAGMA temp_store=FILE")
        if create:
            db.execute("PRAGMA journal_mode=WAL")
            db.executescript(f"BEGIN; PRAGMA application_id={APP_ID}; PRAGMA user_version=1;" + SCHEMA)
            emit(db,"Criação",{"versao":VERSION,"metodo":"observacoes/3.0"})
            db.commit()
        if db.execute("PRAGMA application_id").fetchone()[0] != APP_ID or db.execute("PRAGMA user_version").fetchone()[0] != 1:
            raise DataError("Projeto incompatível. Para projetos 2.0 use Migrar projeto.")
        if db.execute("SELECT 1 FROM sqlite_schema WHERE type IN ('view','trigger') LIMIT 1").fetchone():
            raise DataError("Estrutura de projeto inesperada.")
        if readonly:
            db.execute("PRAGMA query_only=ON")
        yield db

class Cancelled(DataError):
    pass

def check(cancel):
    if cancel and cancel.is_set():
        raise Cancelled("Operação cancelada. A transação em andamento foi desfeita.")

class Sink:
    def __init__(self,db,source,options,cancel,progress):
        self.db,self.source,self.options = db,source,options
        self.tz = zone(options.get("fuso"))
        self.cancel,self.progress = cancel,progress
        self.layers,self.reading,self.buffer = {},{},[]
        self.records = self
        self.count = 0
        self.attrs = {}
        self.prefix = ""
    def __len__(self):
        return self.count
    def append(self,layer,ref,when,lat,lon,extra=(),attrs=None):
        self.count += 1
        raw,utc,time_error = normalize(when,self.tz)
        lat,lon,pos_error = normalized_position(lat,lon)
        issues = "|".join(e for e in (*extra,time_error,pos_error) if e)
        self.buffer.append((self.source,self.count,self.prefix+layer,ref,raw,utc,lat,lon,
                            encode(self.attrs if attrs is None else attrs),issues))
        if len(self.buffer) >= BATCH:
            self.flush()
    def flush(self):
        check(self.cancel)
        self.db.executemany("INSERT INTO records(source,n,layer,ref,original,utc,lat,lon,attrs,issues) VALUES(?,?,?,?,?,?,?,?,?,?)",self.buffer)
        self.buffer.clear()
        self.progress("Registros lidos",self.count,0)

def import_file(db,path,options=None,*,cancel=None,progress=lambda *args:None,expected=None):
    options = dict(options or {})
    path = Path(path)
    role = options.get("tipo","observacoes")
    if role not in ("observacoes","referencia"):
        raise DataError("Tipo de fonte inválido.")
    def copying(n,total):
        check(cancel)
        progress("Cópia e SHA-256",n,total)
    with snapshot(path,extended=True,notify=copying) as (local,files):
        if expected is not None and files != expected:
            raise DataError("O SHA-256 ou inventário diverge do projeto anterior.")
        identity = hashlib.sha256(encode([files,options]).encode()).hexdigest()
        with db:
            db.execute("BEGIN IMMEDIATE")
            existing = db.execute("SELECT id FROM sources WHERE identity=?", (identity,)).fetchone()
            if existing:
                return existing[0]
            sid = db.execute("INSERT INTO sources(name,identity,inventory,options,role) VALUES(?,?,?,?,?)",
                             (path.name,identity,encode(files),encode(options),role)).lastrowid
            sink = Sink(db,sid,options,cancel,progress)
            db.set_progress_handler(lambda: int(bool(cancel and cancel.is_set())), 10000)
            try:
                read(local,sink)
                sink.flush()
                if not sink.count:
                    raise DataError("Fonte sem registros compatíveis.")
                progress("Índice espacial",0,sink.count)
                first = db.execute("SELECT min(id) FROM records WHERE source=?", (sid,)).fetchone()[0]
                for offset in range(0,sink.count,65536):
                    check(cancel)
                    db.execute("""INSERT INTO spatial SELECT id,lon,lon,lat,lat FROM records
                        WHERE id>=? AND id<? AND lat IS NOT NULL""",(first+offset,first+min(sink.count,offset+65536)))
                    progress("Índice espacial",min(sink.count,offset+65536),sink.count)
                progress("Qualidade temporal",0,2)
                for step,(code,over,col,cond) in enumerate((
                        ("HORA_REGRESSIVA","PARTITION BY layer ORDER BY id","utc","utc IS NOT NULL"),
                        ("DUPLICADO","PARTITION BY layer,utc,lat,lon ORDER BY id","id","utc IS NOT NULL AND lat IS NOT NULL"))):
                    predicate = "prev > utc" if step == 0 else "prev IS NOT NULL"
                    db.execute(f"""WITH flagged AS MATERIALIZED (SELECT id FROM
                        (SELECT id,utc,lag({col}) OVER ({over}) AS prev FROM records WHERE source=? AND {cond})
                        WHERE {predicate}) UPDATE records SET issues=ltrim(issues||'|'||?, '|')
                        WHERE id IN (SELECT id FROM flagged)""",(sid,code))
                    progress("Qualidade temporal",step+1,2)
                db.execute("UPDATE sources SET layers=?,reading=?,count=? WHERE id=?",
                           (encode(sink.layers),encode(sink.reading),sink.count,sid))
                emit(db,"Importação",dict(fonte=sid,identidade=identity,registros=sink.count,versao=VERSION))
                check(cancel)
            except sqlite3.OperationalError:
                check(cancel)
                raise
            finally:
                db.set_progress_handler(None,0)
    return sid

def selection(source=None,start=None,end=None,record=None):
    terms,values = [],[]
    for name,value in (("r.source=?",source),("r.utc>=?",start),("r.utc<=?",end),("r.id=?",record)):
        if value is not None and value != "":
            terms.append(name)
            values.append(value)
    return " AND ".join(terms) or "1",values

def page(db,after=0,limit=150,**filters):
    where,args = selection(**filters)
    return list(db.execute(f"SELECT r.* FROM records r WHERE r.id>? AND {where} ORDER BY id LIMIT ?",
                           (after,*args,max(1,min(500,limit)))))

def review(db,kind,subject,note):
    if not note.strip():
        raise DataError("Escreva a observação da revisão.")
    with db:
        key = db.execute("INSERT INTO reviews(utc,kind,subject,note) VALUES(?,?,?,?)",
                         (now(),kind,subject,note)).lastrowid
        emit(db,"Revisão manual",dict(id=key,tipo=kind,objeto=subject))
    return key
