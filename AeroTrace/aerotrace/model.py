from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime, timezone
import math
import re

MAX_RECORDS = 100_000
TIME_FIELDS = ("timestamp", "horario", "horário", "data_hora", "datetime", "time", "utc")
MESSAGES = {
    "POS_AUSENTE": "Latitude ou longitude ausente",
    "POS_INVALIDA": "Coordenada inválida ou fora dos limites",
    "HORA_AUSENTE": "Horário ausente",
    "HORA_INVALIDA": "Horário inválido ou precisão incompatível",
    "HORA_SEM_FUSO": "Horário sem fuso explícito",
    "HORA_REGRESSIVA": "Horário anterior ao último válido na camada",
    "DUPLICADO": "Posição e instante UTC repetidos na camada",
    "DBF_EXCLUIDO": "Feição marcada como excluída na tabela DBF",
}
ISO = re.compile(r"\d{4}-\d{2}-\d{2}[Tt ]\d{2}:\d{2}(?::\d{2}(?:\.\d{1,6})?)?(?:[Zz]|[+-](?:[01]\d|2[0-3]):[0-5]\d)?\Z")


class DataError(ValueError):
    """Diagnóstico que pode ser apresentado ao operador."""


def matched_field(fields, aliases, required=False):
    found = [key for key in fields if key.strip().casefold() in aliases]
    if len(found) > 1:
        raise DataError(f"Campos ambíguos: {', '.join(found)}.")
    if not found and required:
        raise DataError(f"Falta o campo obrigatório «{aliases[0]}».")
    return found[0] if found else None


def normalized_time(value):
    text = "" if value is None else str(value)
    value = text.strip()
    if not value:
        return text, "", "HORA_AUSENTE"
    if not ISO.fullmatch(value):
        return text, "", "HORA_INVALIDA"
    try:
        dt = datetime.fromisoformat(value.upper().replace("Z", "+00:00"))
        if dt.tzinfo is None:
            return text, "", "HORA_SEM_FUSO"
        utc = dt.astimezone(timezone.utc)
    except (ValueError, OverflowError):
        return text, "", "HORA_INVALIDA"
    return text, utc.isoformat(timespec="microseconds").replace("+00:00", "Z"), None


def normalized_position(lat, lon):
    if any(v is None or str(v).strip() == "" for v in (lat, lon)):
        return None, None, "POS_AUSENTE"
    try:
        lat, lon = float(lat), float(lon)
        if math.isfinite(lat) and math.isfinite(lon) and abs(lat) <= 90 and abs(lon) <= 180:
            return lat, lon, None
    except (TypeError, ValueError, OverflowError):
        pass
    return None, None, "POS_INVALIDA"


@dataclass(frozen=True, slots=True)
class Record:
    index: int
    layer: str
    ref: str
    source_time: str
    utc: str
    lat: float | None
    lon: float | None
    issues: tuple[str, ...]


@dataclass
class Analysis:
    main: str
    sources: list
    layers: dict = field(default_factory=dict)
    reading: dict = field(default_factory=dict)
    records: list[Record] = field(default_factory=list)
    _previous: dict = field(default_factory=dict, repr=False)
    _seen: set = field(default_factory=set, repr=False)

    def append(self, layer, ref, when, lat, lon, extra=()):
        if len(self.records) >= MAX_RECORDS:
            raise DataError(f"A fonte excede o limite de {MAX_RECORDS} registros.")
        source_time, utc, time_error = normalized_time(when)
        lat, lon, pos_error = normalized_position(lat, lon)
        issues = [e for e in (pos_error, time_error, *extra) if e]
        if utc:
            if utc < self._previous.get(layer, ""):
                issues.append("HORA_REGRESSIVA")
            self._previous[layer] = utc
            if lat is not None:
                key = layer, utc, lat, lon
                if key in self._seen:
                    issues.append("DUPLICADO")
                self._seen.add(key)
        self.records.append(Record(len(self.records) + 1, layer, str(ref), source_time,
                                   utc, lat, lon, tuple(issues)))

    def summary(self):
        times = [r.utc for r in self.records if r.utc]
        return {
            "registros": len(self.records),
            "posicoes_validas": sum(r.lat is not None for r in self.records),
            "horarios_validos": len(times),
            "registros_com_ocorrencias": sum(bool(r.issues) for r in self.records),
            "inicio_utc": min(times, default=None), "fim_utc": max(times, default=None),
            "por_codigo": dict(sorted(Counter(i for r in self.records for i in r.issues).items())),
        }

