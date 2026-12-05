from contextlib import closing
from datetime import datetime
import hashlib
from html import escape
import json
from pathlib import Path
import sqlite3
import struct
import tempfile
from xml.sax.saxutils import escape as xml
from zipfile import ZipFile, ZIP_DEFLATED

from pyproj import CRS
from .. import VERSION
from ..model import DataError
from ..products import GPKG_SCHEMA
from .store import encode,now
from .queries import quality,intervals,extent,viewport
from .outputs import write_csv

XLSX_ROWS=1048575

def xlsx(db,path,where,args):
    from openpyxl import Workbook
    from openpyxl.cell import WriteOnlyCell
    book=Workbook(write_only=True)
    cur=db.execute(f"SELECT r.* FROM records r WHERE {where} ORDER BY id",args)
    titles=[c[0] for c in cur.description]
    def new_sheet():
        sheet=book.create_sheet(f"Registros {len(book.worksheets)+1}")
        sheet.append(titles)
        return sheet
    sheet=new_sheet()
    try:
        for i,row in enumerate(cur):
            if i and i % XLSX_ROWS==0:
                sheet=new_sheet()
            cells=[]
            for v in row:
                if isinstance(v,str):
                    if len(v)>32767:
                        raise DataError("Um atributo ultrapassa 32.767 caracteres por célula no Excel. Use CSV ou GeoPackage.")
                    cell=WriteOnlyCell(sheet,value=v);cell.data_type="s";cells.append(cell)
                else:
                    cells.append(v)
            sheet.append(cells)
        return len(book.worksheets)
    finally:
        # Também fecha os escritores temporários se a planilha for rejeitada.
        try:
            book.save(path)
        finally:
            book.close()

def gpkg(db,path,where,args,filters):
    with closing(sqlite3.connect(path)) as out,out:
        out.executescript(GPKG_SCHEMA)
        out.execute("ALTER TABLE registros ADD COLUMN atributos_json TEXT")
        out.executemany("INSERT INTO gpkg_spatial_ref_sys VALUES(?,?,?,?,?,?)",[
            ("Indefinido",-1,"NONE",-1,"undefined",""),("Indefinido",0,"NONE",0,"undefined",""),
            ("WGS 84",4326,"EPSG",4326,CRS.from_epsg(4326).to_wkt("WKT1_GDAL"),"")])
        out.executemany("INSERT INTO gpkg_contents(table_name,data_type,srs_id) VALUES(?,?,?)",
                        [("registros","features",4326),("fontes","attributes",None)])
        out.execute("INSERT INTO gpkg_geometry_columns VALUES('registros','geom','POINT',4326,0,0)")
        for s in source_list(db,filters):
            out.execute("INSERT INTO fontes(fonte_id,arquivo,inventario_json,filtro_json,versao) VALUES(?,?,?,?,?)",
                        (s["id"],s["name"],s["inventory"],encode(filters),VERSION))
        def records():
            for r in db.execute(f"SELECT r.*,s.name FROM records r JOIN sources s ON r.source=s.id WHERE {where} ORDER BY r.id",args):
                geom=None if r["lat"] is None else struct.pack("<2sBBiBIdd",b"GP",0,1,4326,1,1,r["lon"],r["lat"])
                yield (geom,r["source"],r["name"],r["n"],r["layer"],r["ref"],r["original"],r["utc"],r["lat"],r["lon"],r["issues"],r["attrs"])
        out.executemany("""INSERT INTO registros(geom,fonte_id,arquivo,numero,camada,origem,horario_fonte,utc,
            latitude,longitude,ocorrencias,atributos_json) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)""",records())
        out.execute("""UPDATE gpkg_contents SET (min_x,min_y,max_x,max_y)=(SELECT min(longitude),min(latitude),
            max(longitude),max(latitude) FROM registros) WHERE table_name='registros'""")
        out.execute("CREATE INDEX tempo ON registros(utc)")
        if out.execute("PRAGMA integrity_check").fetchone()[0]!="ok" or out.execute("PRAGMA foreign_key_check").fetchone():
            raise DataError("Falha na validação do GeoPackage.")

def source_list(db,filters):
    s=filters.get("source")
    return [dict(row) for row in db.execute("SELECT s.*, (SELECT min(r.id) FROM records r WHERE r.source=s.id) primeiro_id FROM sources s WHERE (? IS NULL OR s.id=?) ORDER BY s.id",(s,s))]

def audit(db,filters):
    return dict(versao=VERSION,projeto=Path(db.execute("PRAGMA database_list").fetchone()[2]).name,
                filtro=filters,metodo="observacoes/3.0",fontes=source_list(db,filters),
                historico=[dict(r) for r in db.execute("SELECT * FROM events ORDER BY id")],
                revisoes_do_projeto=[dict(r) for r in db.execute("SELECT * FROM reviews ORDER BY id")])

def kml(stream,rows):
    stream.write(b'<?xml version="1.0" encoding="UTF-8"?><kml xmlns="http://www.opengis.net/kml/2.2"><Document>')
    for row in rows:
        geom="" if row["lat"] is None else f"<Point><coordinates>{row['lon']},{row['lat']}</coordinates></Point>"
        when=f"<TimeStamp><when>{row['utc']}</when></TimeStamp>" if row["utc"] else ""
        data="".join(f'<Data name="{k}"><value>{xml(str(v))}</value></Data>' for k,v in dict(row).items() if v is not None)
        stream.write(f"<Placemark><name>{row['id']}</name>{when}<ExtendedData>{data}</ExtendedData>{geom}</Placemark>".encode())
    stream.write(b"</Document></kml>")

def package(db,path,where,args,filters):
    from verificar import verify
    with tempfile.TemporaryDirectory() as tmp, ZipFile(path,"w",ZIP_DEFLATED,allowZip64=True) as z:
        folder=Path(tmp)
        write_csv(db,folder/"registros.csv",where,args)
        with (folder/"registros.jsonl").open("w",encoding="utf-8",newline="\n") as f:
            for r in db.execute(f"SELECT r.* FROM records r WHERE {where} ORDER BY id",args):
                f.write(encode(dict(r))+"\n")
        for name,obj in (("auditoria",audit(db,filters)),("qualidade",quality(db,**filters))):
            (folder/(name+".json")).write_text(encode(obj),encoding="utf-8")
        manifest={}
        for f in sorted(folder.iterdir()):
            with f.open("rb") as stream:
                manifest[f.name]={"bytes":f.stat().st_size,"sha256":hashlib.file_digest(stream,"sha256").hexdigest()}
            z.write(f,f.name)
        z.writestr("manifesto.json",encode({"esquema":"aerotrace.pacote/3","produtos":manifest}))
    verify(path)

def report(db,path,filters):
    from reportlab.lib import colors
    from reportlab.lib.styles import getSampleStyleSheet
    from reportlab.lib.units import mm
    from reportlab.platypus import SimpleDocTemplate,Paragraph,Spacer
    from reportlab.graphics.shapes import Drawing,Circle,Rect
    q=quality(db,**filters); stats=intervals(db,**filters); data=audit(db,filters)
    box=extent(db,**filters); points=viewport(db,box,**filters)
    sections=[
        ("Projeto",f"{data['projeto']} · AeroTrace {VERSION} · emissão UTC {now()}"),
        ("Seleção",f"{q['total']} registros · {q['com_posicao']} com posição · {q['com_horario']} com horário UTC. Período observado: {q['primeiro_utc']} a {q['ultimo_utc']}."),
        ("Qualidade",encode(q["ocorrencias"])+" · intervalos: "+encode(stats)),
        ("Método e limitações","Contagens sobre a seleção integral. Lacunas acima de 300 segundos são medidas entre amostras cronológicas da mesma fonte e camada. Entre duas observações, o percurso permanece desconhecido. Qualidade do registro e interpretação humana são avaliadas separadamente."),
        ("Configurações",encode(filters))]
    for s in data["fontes"]:
        components=json.loads(s["inventory"])
        sections.append((s["name"],f'{s["count"]} registros na fonte. Configuração {s["options"]}. '+ " · ".join(f'{c["nome"]} SHA-256 {c["sha256"]}' for c in components)))
    for r in data["revisoes_do_projeto"]:
        sections.append(("Revisão do projeto "+str(r["id"]),r["subject"]+" · "+r["note"]))
    title="Relatório de pesquisa histórica"
    x,y,X,Y=box
    coords=[(10+430*(p["lon"]-x)/(X-x),10+155*(p["lat"]-y)/(Y-y)) for p in points]
    caption=f"{len(points)} representantes visuais para {sum(p['quantidade'] for p in points)} posições. Longitude no eixo horizontal e latitude no vertical. Método observacoes/3.0."
    if path.suffix==".html":
        svg="".join(f'<circle cx="{a:.2f}" cy="{175-b:.2f}" r="2" fill="#087575"/>' for a,b in coords)
        body="".join(f"<h2>{escape(h)}</h2><p>{escape(d)}</p>" for h,d in sections)
        path.write_text(f'<!doctype html><html lang="pt-BR"><meta charset="utf-8"><title>{title}</title><style>body{{max-width:52rem;margin:3rem auto;font:16px/1.6 system-ui;color:#172e3c;overflow-wrap:anywhere}}h2{{border-top:1px solid #bdcecf;padding-top:1rem}}svg{{background:#edf4f3;width:100%}}</style><h1>{title}</h1>{body}<h2>Distribuição espacial</h2><svg viewBox="0 0 450 175">{svg}</svg><p>{caption}</p></html>',encoding="utf-8")
    else:
        styles=getSampleStyleSheet(); story=[Paragraph(title,styles["Title"])]
        for h,d in sections:
            story.extend([Paragraph(xml(h),styles["Heading2"]),Paragraph(xml(d),styles["BodyText"])])
        diagram=Drawing(450,175);diagram.add(Rect(0,0,450,175,fillColor=colors.HexColor("#eff6f4"),strokeColor=None))
        for a,b in coords:
            diagram.add(Circle(a,b,1.8,fillColor=colors.HexColor("#087575"),strokeColor=None))
        story.extend([Paragraph("Distribuição espacial",styles["Heading2"]),diagram,Paragraph(caption,styles["BodyText"])])
        SimpleDocTemplate(str(path),leftMargin=18*mm,rightMargin=18*mm).build(story)

def write(db,path,where,args,filters):
    ext=path.suffix.lower()
    if ext==".gpkg":
        return gpkg(db,path,where,args,filters)
    if ext==".xlsx":
        return xlsx(db,path,where,args)
    if ext in (".pdf",".html"):
        return report(db,path,filters)
    if ext==".zip":
        return package(db,path,where,args,filters)
    rows=db.execute(f"SELECT r.* FROM records r WHERE {where} ORDER BY id",args)
    if ext==".kml":
        with path.open("wb") as stream:
            kml(stream,rows)
    elif ext==".kmz":
        with ZipFile(path,"w",ZIP_DEFLATED) as z,z.open("doc.kml","w",force_zip64=True) as stream:
            kml(stream,rows)
    elif ext==".geojson":
        with path.open("w",encoding="utf-8") as f:
            f.write('{"type":"FeatureCollection","features":[')
            for i,r in enumerate(rows):
                geom=None if r["lat"] is None else {"type":"Point","coordinates":[r["lon"],r["lat"]]}
                f.write(("," if i else "")+encode(dict(type="Feature",geometry=geom,properties=dict(r))))
            f.write("]}")
    else:
        raise DataError("Formato de exportação desconhecido.")
