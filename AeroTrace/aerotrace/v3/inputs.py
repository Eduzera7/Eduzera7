import csv
import json
from ..model import DataError, matched_field
from ..readers.spatial import projection

ALIASES = {
    "hora": ("timestamp", "instante", "tempo_orig", "data_hora", "datetime", "time", "utc", "horario", "horário"),
    "y": ("latitude", "lat", "position_lat"), "x": ("longitude", "lon", "lng", "position_long"),
    "altitude": ("enhanced_altitude","alt_m","altitude","ele"), "velocidade": ("enhanced_speed","velocidade","speed"),
    "distancia": ("distance","distancia"), "id": ("fid","id_pt","id_ponto"),
    "arquivo": ("arquivo",), "trilha": ("trilha",), "parte": ("parte",)
}

def csv_header(path, sep=None):
    with path.open(encoding="utf-8-sig", newline="") as f:
        line = f.readline(1024 * 1024)
    if not sep:
        try:
            sep = csv.Sniffer().sniff(line, delimiters=",;\t").delimiter
        except csv.Error as e:
            raise DataError("Separador CSV indeterminado.") from e
    keys = next(csv.reader([line], delimiter=sep, strict=True))
    names = [s.strip().casefold() for s in keys]
    if "" in names or len(set(names)) != len(keys):
        raise DataError("Cabeçalho CSV vazio ou repetido.")
    return sep, keys

def fields(keys, overrides):
    found = {}
    for key, aliases in ALIASES.items():
        field = overrides.get(key)
        if field and field not in keys:
            raise DataError(f"Coluna desconhecida: {field}")
        matches = [f for alias in aliases for f in keys if f.casefold().strip() == alias]
        if len(matches) > 1 and key in ("x", "y","hora") and not field:
            raise DataError(f"Associe o campo {key} manualmente: {', '.join(matches)}")
        found[key] = field or next(iter(matches), None)
    return found

def csv_read(path, sink):
    sep, keys = csv_header(path, sink.options.get("separador"))
    mapping = fields(keys, sink.options.get("campos", {}))
    if not (mapping["x"] and mapping["y"]):
        raise DataError("Associe as colunas de latitude/Y e longitude/X nas configurações de importação.")
    crs, transform = projection(sink.options.get("crs") or "EPSG:4326")
    wgs = crs.to_epsg() == 4326
    sink.layers["CSV"] = dict(crs=crs.to_string(), campos=mapping, atributos=keys, separador=sep)
    with path.open(encoding="utf-8-sig", newline="") as f:
        reader = csv.reader(f, delimiter=sep, strict=True)
        next(reader)
        for row in reader:
            if not row:
                continue
            if len(row) != len(keys):
                raise DataError(f"Linha {reader.line_num} com número inesperado de campos.")
            attrs = dict(zip(keys, row))
            x, y = attrs[mapping["x"]], attrs[mapping["y"]]
            if sep != ",":
                x, y = x.replace(",", "."), y.replace(",", ".")
            extra = ()
            if not wgs and x and y:
                try:
                    x, y = transform.transform(float(x), float(y), errcheck=True)
                except (ValueError, RuntimeError):
                    x = y = None
                    extra = ("CONVERSAO_INVALIDA",)
            layer = "CSV"
            groups = [attrs[mapping[k]] for k in ("arquivo","trilha","parte") if mapping[k]]
            if groups:
                layer += " " + json.dumps(groups, ensure_ascii=False)
            sink.append(layer, str(reader.line_num), attrs.get(mapping["hora"]), y, x, extra, attrs)

def read(path, sink):
    from ..engine import READERS
    ext = path.suffix.casefold()
    if ext == ".csv":
        csv_read(path, sink)
    elif ext == ".gpx":
        from .vectors import xml_points
        xml_points(path,sink,gpx=True)
    elif ext in (".geojson", ".json", ".kml", ".kmz", ".zip"):
        from .vectors import read_vector
        read_vector(path, sink)
    else:
        if ext == ".shp" and not path.with_suffix(".shx").exists():
            from .vectors import rebuild_index
            rebuild_index(path)
            sink.reading["shx_reconstruido_na_copia"] = True
        READERS[ext](path, sink)
