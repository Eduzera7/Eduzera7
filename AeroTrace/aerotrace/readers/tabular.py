import csv
import re
import fitdecode

from ..model import DataError, TIME_FIELDS, matched_field


def read_csv(path, result):
    with path.open(encoding="utf-8-sig", newline="") as stream:
        first = stream.readline()
        stream.seek(0)
        # Decide pelo cabeçalho completo. Valores e vírgulas entre aspas
        # nas linhas de dados não alteram a escolha.
        candidates = []
        for sep in (",", ";", "\t"):
            try:
                keys = next(csv.reader([first], delimiter=sep, strict=True), [])
            except csv.Error:
                continue
            if len(keys) >= 2 and any(k.strip().casefold() in ("lat", "latitude") for k in keys):
                candidates.append(sep)
        if len(candidates) != 1:
            raise DataError("Cabeçalho CSV ambíguo ou sem latitude e longitude.")
        reader = csv.reader(stream, delimiter=candidates[0], strict=True)
        keys = next(reader)
        normalized = [key.strip().casefold() for key in keys]
        if "" in normalized or len(set(normalized)) != len(keys):
            raise DataError("Cabeçalho CSV com campo vazio ou repetido.")
        lat = matched_field(keys, ("latitude", "lat"), True)
        lon = matched_field(keys, ("longitude", "lon", "lng"), True)
        when = matched_field(keys, TIME_FIELDS)
        result.layers["CSV"] = {"crs": "EPSG:4326", "campo_horario": when,
                                "separador": candidates[0], "codificacao": "UTF-8"}
        blanks = 0
        for row in reader:
            if not row:
                blanks += 1
                continue
            if len(row) != len(keys):
                raise DataError(f"Linha {reader.line_num}: quantidade de campos incompatível.")
            values = dict(zip(keys, row))
            coords = [values[lat], values[lon]]
            if candidates[0] != ",":
                coords = [v.replace(",", ".") if re.fullmatch(r"[+-]?\d+,\d+", v.strip()) else v
                          for v in coords]
            result.append("CSV", f"linha {reader.line_num}", values.get(when), *coords)
        result.reading.update(linhas_fisicas=reader.line_num, linhas_vazias=blanks)


def read_fit(path, result):
    initial_count = len(result.records)
    count = 0
    data_count = 0
    with fitdecode.FitReader(str(path), check_crc=fitdecode.CrcCheck.RAISE,
                             error_handling=fitdecode.ErrorHandling.RAISE) as frames:
        for index, frame in enumerate(frames, 1):
            if isinstance(frame, fitdecode.FitCRC):
                count += 1
            if not isinstance(frame, fitdecode.FitDataMessage):
                continue
            data_count += 1
            if frame.name != "record":
                continue
            layer = f"FIT {frames.fit_file_index + 1}"
            result.layers.setdefault(layer, {"crs": "EPSG:4326", "campo_horario": "timestamp",
                                             "unidade_angular": "semicírculos"})
            coords = [frame.get_raw_value(key, fallback=None) for key in ("position_lat", "position_long")]
            lat, lon = [v * (180 / 2**31) if v is not None else None for v in coords]
            if hasattr(result,"attrs"):
                result.attrs = {"campos_fit": [{"nome": f.name, "valor": f.value, "bruto": f.raw_value,
                                               "unidade": f.units} for f in frame.fields]}
            result.append(layer, f"quadro {index}", frame.get_value("timestamp", fallback=None), lat, lon)
        if not count or count != frames.fit_files_count:
            raise DataError("FIT sem rodapé CRC completo.")
        result.reading.update(fluxos_com_crc=count, mensagens_de_dados=data_count,
                              mensagens_record=len(result.records)-initial_count,
                              outras_mensagens=data_count - (len(result.records)-initial_count))

