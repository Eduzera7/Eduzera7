"""Leitores em fluxo por feição, arquivos compactados extraídos em área temporária."""
import hashlib
import json
from pathlib import Path, PurePosixPath, PureWindowsPath
import stat
import ntpath
import struct
import tempfile
import zipfile
import xml.etree.ElementTree as ET
import ijson
from defusedxml.ElementTree import iterparse
from ..model import DataError
from .inputs import fields

def rebuild_index(shp):
    with shp.open("rb") as f, shp.with_suffix(".shx").open("xb") as out:
        head = bytearray(f.read(100))
        if len(head)!=100 or struct.unpack_from(">I",head,24)[0]*2 != shp.stat().st_size:
            raise DataError("Comprimento de SHP inválido.")
        out.write(head)
        while entry:=f.read(8):
            if len(entry)!=8:
                raise DataError("Registro SHP incompleto.")
            offset=f.tell()-8
            _,words=struct.unpack(">II",entry)
            if words<2 or f.tell()+words*2>shp.stat().st_size:
                raise DataError("Comprimento inválido no SHP.")
            out.write(struct.pack(">II",offset//2,words))
            f.seek(words*2,1)
        size=out.tell()
        out.seek(24)
        out.write(struct.pack(">I",size//2))

def feature(sink,props,geometry,ref,layer):
    if not isinstance(props,dict):
        raise DataError("Atributos de feição inválidos.")
    when=props.get(fields(props,sink.options.get("campos",{}))["hora"])
    kind=geometry.get("type") if geometry else None
    coords=geometry.get("coordinates") if geometry else None
    if kind is None:
        parts=[[]]
    elif kind=="Point":
        parts=[[coords]]
    elif kind in ("LineString","MultiPoint"):
        parts=[coords]
    elif kind=="MultiLineString":
        parts=coords
    else:
        raise DataError(f"Geometria fora do perfil de pontos e linhas: {kind}")
    if not parts or not any(parts):
        sink.append(layer,ref,when,None,None,attrs=props)
    for p,part in enumerate(parts,1):
        for v,xy in enumerate(part,1):
            if len(xy)<2:
                raise DataError("Par de coordenadas incompleto.")
            attrs=props if len(xy)==2 else {**props,"_coordenada_original":xy}
            sink.append(layer,f"{ref} · parte {p} · vértice {v}",when,xy[1],xy[0],attrs=attrs)

def geojson(path,sink):
    layer="GeoJSON"
    sink.layers[layer]={"crs":"EPSG:4326","convencao":"RFC 7946"}
    with path.open("rb") as f:
        # Duas passagens permitem validar metadados em qualquer ordem sem materializar a coleção.
        root=None
        has_features=False
        from .store import check
        for i,(prefix,event,value) in enumerate(ijson.parse(f)):
            if i%2048==0:check(sink.cancel)
            if prefix=="crs":
                raise DataError("GeoJSON com SRC legado. Converta para RFC 7946 antes de importar.")
            if prefix=="type" and event=="string":
                root=value
            if prefix=="features" and event=="start_array":
                has_features=True
        f.seek(0)
        if root=="FeatureCollection" and has_features:
            items=ijson.items(f,"features.item",use_float=True)
        elif root=="Feature":
            items=ijson.items(f,"",use_float=True)
        else:
            raise DataError("Forneça Feature ou FeatureCollection no GeoJSON.")
        for n,item in enumerate(items,1):
            if item.get("type")!="Feature":
                raise DataError("Feição GeoJSON inválida.")
            props=item.get("properties") or {}
            if not isinstance(props,dict):
                raise DataError("Atributos GeoJSON inválidos.")
            metadata={k:v for k,v in item.items() if k not in ("type","properties","geometry")}
            if metadata:
                key="_metadados_geojson"
                while key in props:key="_"+key
                props={**props,key:metadata}
            feature(sink,props,item.get("geometry"),str(n),layer)

def xml_points(path,sink,gpx=False):
    stack=[]
    order=track=segment=0
    gns={"http://www.topografix.com/GPX/1/1","http://www.topografix.com/GPX/1/0"}
    ns=""
    for event,elem in iterparse(str(path),events=("start","end"),forbid_dtd=True):
        uri,_,tag=elem.tag.rpartition("}")
        uri=uri.lstrip("{")
        if event=="start":
            if not stack:
                if gpx and (uri not in gns or tag!="gpx") or not gpx and (tag!="kml" or uri!="http://www.opengis.net/kml/2.2"):
                    raise DataError("Raiz ou namespace XML incompatível.")
                ns=uri
            stack.append(elem)
            if len(stack)>128:
                raise DataError("Aninhamento XML excessivo.")
            if gpx and uri==ns and tag=="trk":
                track+=1; segment=0
            if gpx and uri==ns and tag=="trkseg":
                segment+=1
            continue
        if uri==ns and gpx and tag in ("wpt","trkpt","rtept"):
            if tag!="rtept":
                layer="Pontos avulsos" if tag=="wpt" else f"Trilha {track} · segmento {segment}"
                times=elem.findall(f"{{{ns}}}time")
                if len(times)>1:
                    raise DataError("Ponto GPX com mais de um horário.")
                attrs={**elem.attrib,"xml":ET.tostring(elem,encoding="unicode")}
                for child in elem:
                    if not len(child):
                        attrs.setdefault(child.tag.split("}")[-1],child.text)
                order+=1
                sink.layers[layer]={"crs":"EPSG:4326","campo_horario":"time"}
                sink.append(layer,str(order),times[0].text if times else None,elem.get("lat"),elem.get("lon"),attrs=attrs)
            else:
                sink.reading["pontos_de_rota_planejada_omitidos"]=sink.reading.get("pontos_de_rota_planejada_omitidos",0)+1
            stack[-2].remove(elem)
        if not gpx and tag=="Placemark" and uri==ns:
            layer="KML"
            order+=1
            attrs={"xml":ET.tostring(elem,encoding="unicode")}
            for data in elem.findall(".//{*}Data"):
                if data.get("name"):
                    attrs.setdefault(data.get("name"),data.findtext("{*}value"))
            when=elem.findtext("{*}TimeStamp/{*}when")
            sink.layers[layer]={"crs":"EPSG:4326","campo_horario":"TimeStamp"}
            sets=[g for g in elem.iter() if g.tag in (f"{{{ns}}}Point",f"{{{ns}}}LineString")]
            if any(g.tag.split("}")[-1] in ("Polygon","Track","Model") for g in elem.iter()):
                raise DataError("Geometria KML fora do perfil de pontos e linhas.")
            if not sets:
                sink.append(layer,str(order),when,None,None,attrs=attrs)
            for part,g in enumerate(sets,1):
                for v,token in enumerate((g.findtext("{*}coordinates") or "").split(),1):
                    xy=token.split(",")
                    if len(xy)<2:
                        raise DataError("Coordenada KML incompleta.")
                    sink.append(layer,f"{order}/{part}/{v}",when,xy[1],xy[0],attrs=attrs)
            stack[-2].remove(elem)
        stack.pop()

def archive(path,sink):
    from .inputs import read
    from .store import check
    with zipfile.ZipFile(path) as z, tempfile.TemporaryDirectory() as tmp:
        infos=z.infolist()
        if len(infos)>4096 or sum(i.file_size for i in infos)>8*1024**3:
            raise DataError("ZIP excede o orçamento de extração (4096 entradas ou 8 GiB).")
        root=Path(tmp)
        seen=set(); members=[]
        for i in infos:
            raw=i.filename
            p=PurePosixPath(raw)
            if (not p.parts or p.is_absolute() or "\\" in raw or any(c in ("..",".") or ":" in c or c.rstrip(". ")!=c or ntpath.isreserved(c) for c in p.parts)
                    or stat.S_ISLNK(i.external_attr>>16) or i.flag_bits & 1 or i.compress_type not in (0,8)):
                raise DataError("Entrada ZIP insegura ou incompatível.")
            key=p.as_posix().casefold()
            if key in seen or i.file_size>max(16*1024**2,500*i.compress_size):
                raise DataError("Entrada ZIP repetida ou com expansão excessiva.")
            seen.add(key)
            if i.is_dir():
                continue
            dst=root.joinpath(*p.parts)
            dst.parent.mkdir(parents=True,exist_ok=True)
            h=hashlib.sha256()
            with z.open(i) as src,dst.open("xb") as out:
                while block:=src.read(1024**2):
                    check(sink.cancel)
                    h.update(block);out.write(block)
            members.append(dict(nome=p.as_posix(),sha256=h.hexdigest(),bytes=i.file_size))
        allowed={".kml"} if path.suffix==".kmz" else {".csv",".shp",".gpkg",".fit",".gpx",".kml",".geojson",".json"}
        files=[root/m["nome"] for m in members if Path(m["nome"]).suffix.casefold() in allowed]
        if not files:
            raise DataError("O arquivo compactado não contém uma fonte compatível.")
        from ..source import snapshot
        all_layers={}; summaries={}
        for file in files:
            sink.prefix=file.relative_to(root).as_posix()+" / "
            sink.layers={}
            sink.attrs={};sink.reading={}
            with snapshot(file,extended=True,notify=lambda n,t:check(sink.cancel)) as (local,_):
                read(local,sink)
            summaries[file.relative_to(root).as_posix()]=sink.reading
            all_layers.update({sink.prefix+k:v for k,v in sink.layers.items()})
        sink.layers=all_layers
        sink.reading={"componentes_internos":members,"leitura_por_arquivo":summaries}
        sink.prefix=""

def read_vector(path,sink):
    ext=path.suffix.lower()
    if ext in (".geojson",".json"):
        geojson(path,sink)
    elif ext==".kml":
        xml_points(path,sink)
    else:
        archive(path,sink)
