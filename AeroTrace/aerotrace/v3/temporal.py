"""Normalização explícita, resolução máxima de um microssegundo."""
from datetime import datetime, timezone, timedelta
from functools import lru_cache
import re
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
from ..model import DataError, ISO

@lru_cache(maxsize=32)
def zone(name):
    if not name:
        return None
    if name.upper() in ("UTC", "Z"):
        return timezone.utc
    if re.fullmatch(r"[+-](?:[01]\d|2[0-3]):[0-5]\d", name):
        return timezone((1 if name[0] == "+" else -1) * timedelta(hours=int(name[1:3]), minutes=int(name[4:])))
    try:
        return ZoneInfo(name)
    except ZoneInfoNotFoundError as e:
        raise DataError("Fuso desconhecido. Use UTC, ±HH:MM ou um fuso IANA instalado.") from e

def normalize(value, tz):
    original = "" if value is None else str(value)
    s = original.strip()
    if not s:
        return original, None, "HORA_AUSENTE"
    try:
        if "/" in s:
            d, sep, rest = s.partition(" ")
            a, b, c = d.split("/")
            s = (f"{a}-{b}-{c}" if len(a) == 4 else f"{c}-{b}-{a}") + sep + rest
        if not ISO.fullmatch(s):
            raise ValueError()
        dt = datetime.fromisoformat(s.upper())
        if dt.tzinfo is None:
            if tz is None:
                return original, None, "HORA_SEM_FUSO"
            candidates = set()
            for fold in (0, 1):
                u = dt.replace(tzinfo=tz, fold=fold).astimezone(timezone.utc)
                if u.astimezone(tz).replace(tzinfo=None) == dt:
                    candidates.add(u)
            if len(candidates) != 1:
                return original, None, "HORA_LOCAL_AMBIGUA_OU_INEXISTENTE"
            dt = candidates.pop()
        return original, dt.astimezone(timezone.utc).isoformat(timespec="microseconds")[:-6] + "Z", None
    except (ValueError, OverflowError):
        return original, None, "HORA_INVALIDA"
