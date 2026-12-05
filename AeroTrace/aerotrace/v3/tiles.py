"""Fond cartográfico local em MBTiles raster TMS; sem cliente de rede."""
from contextlib import closing
from io import BytesIO
import math
from pathlib import Path
import sqlite3
from PIL import Image
from ..model import DataError
from ..source import stamp

def world_y(lat):
    lat=max(-85.05112878,min(85.05112878,lat))
    return (1-math.asinh(math.tan(math.radians(lat)))/math.pi)/2

def tile_db(path):
    db=sqlite3.connect(Path(path).resolve().as_uri()+"?mode=ro&immutable=1",uri=True)
    db.execute("PRAGMA trusted_schema=OFF");db.execute("PRAGMA query_only=ON")
    return closing(db)

def inspect_tiles(path):
    from ..storage import sha256_file
    before=stamp(path)
    if any(Path(str(path)+s).exists() for s in ("-wal","-journal","-shm")):
        raise DataError("Use uma cópia MBTiles consolidada.")
    with tile_db(path) as db:
        if not {"tiles","metadata"} <= {r[0] for r in db.execute("SELECT name FROM sqlite_schema WHERE type='table'")}:
            raise DataError("Forneça MBTiles raster com tabelas tiles e metadata.")
        meta=dict(db.execute("SELECT name,value FROM metadata LIMIT 1000"))
        if meta.get("format","").lower() not in ("png","jpg","jpeg") or meta.get("scheme","tms")!="tms":
            raise DataError("Suporte a PNG/JPEG com orientação TMS.")
        zoom=[r[0] for r in db.execute("SELECT DISTINCT zoom_level FROM tiles WHERE zoom_level BETWEEN 0 AND 24 ORDER BY 1")]
    digest=sha256_file(path)
    if before!=stamp(path) or not zoom:
        raise DataError("Mapa-base vazio ou modificado durante a leitura.")
    return dict(nome=Path(path).name,sha256=digest,zoom=zoom,metadados=meta),before

def render_tiles(path,signature,levels,box,width=900,height=440):
    if stamp(path)!=signature:
        raise DataError("O arquivo MBTiles mudou. Selecione-o novamente.")
    x,y,X,Y=box
    west,east=(x+180)/360,(X+180)/360
    top,bottom=world_y(Y),world_y(y)
    if bottom<=top or east<=west:return None
    target=math.log2(min(width/(256*(east-west)),height/(256*(bottom-top))))
    level=min(levels,key=lambda z:abs(z-target));n=2**level
    xa=max(0,math.floor(west*n));xb=min(n-1,math.floor(east*n))
    ya=max(0,math.floor(top*n));yb=min(n-1,math.floor(bottom*n))
    if (xb-xa+1)*(yb-ya+1)>100:
        return None
    image=Image.new("RGB",(width,height),"#e4edeb")
    with tile_db(path) as db:
        for i in range(xa,xb+1):
            for j in range(ya,yb+1):
                row=db.execute("""SELECT tile_data FROM tiles WHERE zoom_level=? AND tile_column=?
                    AND tile_row=? AND length(tile_data)<=4194304 LIMIT 1""",(level,i,n-1-j)).fetchone()
                if not row:continue
                with Image.open(BytesIO(row[0])) as tile:
                    if tile.format not in ("PNG","JPEG") or max(tile.size)>1024:
                        raise DataError("Bloco raster incompatível.")
                    l=(i/n-west)/(east-west)*width;r=((i+1)/n-west)/(east-west)*width
                    t=(j/n-top)/(bottom-top)*height;b=((j+1)/n-top)/(bottom-top)*height
                    area=(max(0,int(l)),max(0,int(t)),min(width,math.ceil(r)),min(height,math.ceil(b)))
                    if area[2]<=area[0] or area[3]<=area[1]:continue
                    tw,th=tile.size
                    src=(max(0,(area[0]-l)/(r-l)*tw),max(0,(area[1]-t)/(b-t)*th),
                         min(tw,(area[2]-l)/(r-l)*tw),min(th,(area[3]-t)/(b-t)*th))
                    image.paste(tile.convert("RGB").resize((area[2]-area[0],area[3]-area[1]),Image.Resampling.BILINEAR,box=src),area[:2])
    return image
