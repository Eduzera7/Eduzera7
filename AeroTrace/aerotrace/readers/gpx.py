"""Leitura em fluxo de pontos GPX 1.0/1.1 declarados no documento."""
from collections import Counter
import xml.parsers.expat as expat

from ..model import DataError


def read_gpx(path, result):
    parser = expat.ParserCreate(namespace_separator="|")
    stack = []
    ns = ""
    track = segment = planned = 0
    counts = Counter()
    point = None
    recording = False
    point_paths = {("gpx", "wpt"), ("gpx", "trk", "trkseg", "trkpt")}

    def start(tag, attrs):
        nonlocal ns, track, segment, planned, point, recording
        namespace, _, name = tag.rpartition("|")
        if not stack:
            version = attrs.get("version")
            if version not in ("1.0", "1.1") or name != "gpx" or namespace != "http://www.topografix.com/GPX/" + version.replace(".", "/"):
                raise DataError("Raiz, versão ou namespace GPX incompatível.")
            ns = namespace
            result.reading["versao_gpx"] = version
        stack.append(name if namespace == ns else None)
        if len(stack) > 128:
            raise DataError("Estrutura GPX excessivamente aninhada.")
        where = tuple(stack)
        if where == ("gpx", "trk"):
            track += 1
            segment = 0
        elif where == ("gpx", "trk", "trkseg"):
            segment += 1
        elif where == ("gpx", "rte", "rtept"):
            planned += 1
        elif where in point_paths:
            layer = "Pontos avulsos" if name == "wpt" else f"Trilha {track} · segmento {segment}"
            counts[layer] += 1
            result.layers.setdefault(layer, {"crs": "EPSG:4326", "campo_horario": "time", "tipo": name})
            point = [layer, f"{name} {counts[layer]}", None, attrs.get("lat"), attrs.get("lon")]
        elif where[:-1] in point_paths and name == "time" and namespace == ns:
            if point[2] is not None:
                raise DataError("Ponto GPX com mais de um horário.")
            point[2] = []
            recording = True

    def text(data):
        if recording:
            point[2].append(data)

    def end(tag):
        nonlocal point, recording
        where = tuple(stack)
        if where[:-1] in point_paths and where[-1] == "time":
            recording = False
            point[2] = "".join(point[2])
        if where in point_paths:
            result.append(*point)
            point = None
        stack.pop()

    def forbid(*args):
        raise DataError("Declarações DTD e entidades externas não fazem parte do perfil GPX.")

    parser.StartElementHandler, parser.EndElementHandler = start, end
    parser.CharacterDataHandler = text
    parser.StartDoctypeDeclHandler = parser.ExternalEntityRefHandler = forbid
    try:
        with path.open("rb") as stream:
            parser.ParseFile(stream)
    except expat.ExpatError as exc:
        raise DataError(f"XML GPX inválido na linha {exc.lineno}.") from exc
    result.reading["pontos_de_rota_planejada_omitidos"] = planned
    result.reading["pontos_por_camada"] = dict(counts)
