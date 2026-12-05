import codecs
import struct
import shapefile

from ..model import DataError, MAX_RECORDS, TIME_FIELDS, matched_field
from .spatial import append_xy, projection

SUPPORTED = {1, 3, 8, 11, 13, 18, 21, 23, 28}


def check_shape(stream, length, declared):
    head = stream.read(min(length, 44))
    kind, = struct.unpack_from("<I", head)
    if kind == 0 and length == 4:
        return
    if kind != declared or kind not in SUPPORTED:
        raise DataError("Tipo de feição incompatível com o perfil SHP.")
    if kind in (1, 11, 21):
        sizes = {1: (20,), 11: (28, 36), 21: (20, 28)}
        if length not in sizes[kind]:
            raise DataError("Comprimento de ponto SHP inválido.")
        return
    if kind in (3, 13, 23):
        parts, points = struct.unpack_from("<ii", head, 36)
        if not 1 <= parts <= points <= MAX_RECORDS:
            raise DataError("Contagem de partes ou vértices SHP fora dos limites.")
        base = 44 + 4 * parts + 16 * points
        if base > length:
            raise DataError("Comprimento de polilinha SHP insuficiente.")
        offsets = struct.unpack(f"<{parts}i", stream.read(4 * parts))
        ends = (*offsets[1:], points)
        if offsets[0] != 0 or any(b - a < 2 for a, b in zip(offsets, ends)):
            raise DataError("Índice de partes da polilinha SHP inválido.")
    else:
        points, = struct.unpack_from("<i", head, 36)
        if not 0 <= points <= MAX_RECORDS:
            raise DataError("Quantidade de pontos SHP fora dos limites.")
        base = 40 + 16 * points
    block = 16 + 8 * points
    if kind in (13, 18):
        base += block  # intervalo Z e valores por vértice
    sizes = (base,) if kind in (3, 8) else (base, base + block)
    if length not in sizes:
        raise DataError("Comprimento de geometria SHP incompatível com a contagem de vértices.")


def check_index(path, extended=False):
    index_path = path.with_suffix(".shx")
    index_size = index_path.stat().st_size
    size = path.stat().st_size
    with path.open("rb") as shapes, index_path.open("rb") as entries:
        index = entries.read(100)
        header = shapes.read(100)
        for data, length in ((header, size), (index[:100], index_size)):
            if (len(data) != 100 or struct.unpack_from(">I", data)[0] != 9994 or
                    struct.unpack_from(">I", data, 24)[0] * 2 != length or
                    struct.unpack_from("<I", data, 28)[0] != 1000):
                raise DataError("Cabeçalho ou comprimento SHP/SHX inválido.")
        if header[32:36] != index[32:36] or (index_size - 100) % 8:
            raise DataError("Índice SHX incompatível com a geometria.")
        expected = 100
        count = (index_size - 100) // 8
        if not extended and count > MAX_RECORDS:
            raise DataError("O arquivo SHP excede o limite de feições.")
        for number, (offset, words) in enumerate((struct.unpack(">II", entries.read(8)) for _ in range(count)), 1):
            if offset * 2 != expected or words < 2:
                raise DataError("Deslocamento ou comprimento inválido no SHX.")
            shapes.seek(expected)
            if shapes.read(8) != struct.pack(">II", number, words):
                raise DataError("O índice SHX aponta para um registro SHP incompatível.")
            check_shape(shapes, words * 2, struct.unpack_from("<I", header, 32)[0])
            expected += 8 + words * 2
        if expected != size:
            raise DataError("O índice SHX não cobre todo o SHP.")
    return count


def read_shp(path, result):
    extended = hasattr(result, "attrs")
    count = check_index(path, extended)
    result.reading.update(feicoes_indexadas=count, dbf_excluidas=0)
    cpg = path.with_suffix(".cpg")
    encoding = cpg.read_text("utf-8-sig").strip() if cpg.exists() else "UTF-8"
    if encoding == "65001":
        encoding = "utf-8"
    elif encoding.isdecimal():
        encoding = "cp" + encoding
    try:
        codecs.lookup(encoding)
    except LookupError as exc:
        raise DataError("Codificação declarada no CPG desconhecida.") from exc
    crs, transform = projection(path.with_suffix(".prj").read_text("utf-8-sig").strip())
    with shapefile.Reader(str(path), encoding=encoding) as reader:
        if reader.numRecords != count or reader.shapeType not in SUPPORTED:
            raise DataError("Contagem DBF incompatível ou tipo SHP fora do perfil de pontos e linhas.")
        when_field = None if extended else matched_field([field[0] for field in reader.fields[1:]], TIME_FIELDS)
        if extended:
            from ..v3.inputs import fields
            when_field = fields([f[0] for f in reader.fields[1:]], result.options.get("campos", {}))["hora"]
        layer = "SHP"
        result.layers[layer] = {"crs": crs.to_string(), "campo_horario": when_field,
                                "horario_aplica_se_a": "feição", "codificacao": encoding}
        if extended:
            result.layers[layer]["atributos"]=[f[0] for f in reader.fields[1:]]
            result.layers[layer]["definicao_original"]=path.with_suffix(".prj").read_text("utf-8-sig")
        shapes = reader.iterShapes()
        for index in range(count):
            shape = next(shapes)
            if extended:
                result.attrs = {}
            ref = f"feição {index + 1}"
            values = reader.record(index)
            if values is None:
                result.reading["dbf_excluidas"] += 1
                result.append(layer, ref, None, None, None, ("DBF_EXCLUIDO",))
                continue
            if extended:
                result.attrs = values.as_dict()
                base_attrs = result.attrs.copy()
            if shape.shapeType not in (0, reader.shapeType):
                raise DataError(f"{ref}: geometria incompatível com o cabeçalho SHP.")
            when = values[when_field] if when_field else None
            if not shape.points:
                append_xy(result, layer, ref, when, None, transform)
            else:
                for vertex, point in enumerate(shape.points, 1):
                    if extended:
                        result.attrs = base_attrs.copy()
                        key="_geometria_original"
                        while key in result.attrs:key="_"+key
                        coord={"xy":list(point),"tipo":shape.shapeType}
                        for dim in ("z","m"):
                            values=getattr(shape,dim,None)
                            if values is not None and len(values)>=vertex:coord[dim]=values[vertex-1]
                        result.attrs[key]=coord
                    append_xy(result, layer, f"{ref} · vértice {vertex}", when, point, transform)

