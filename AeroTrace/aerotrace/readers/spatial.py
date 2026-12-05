from pyproj import CRS, Transformer, network
from pyproj.exceptions import ProjError

from ..model import DataError


def projection(definition):
    network.set_network_enabled(False)
    try:
        crs = CRS.from_user_input(definition)
        if not (crs.is_projected or crs.is_geographic):
            raise DataError("A camada precisa de um sistema de referência geográfico ou projetado.")
        transform = Transformer.from_crs(crs, 4326, always_xy=True,
                                         allow_ballpark=False, only_best=True)
    except ProjError as exc:
        raise DataError("Sistema de referência inválido ou transformação local indisponível.") from exc
    return crs, transform


def append_xy(result, layer, ref, when, xy, transform, extra=()):
    if xy is None:
        result.append(layer, ref, when, None, None, extra)
        return
    try:
        lon, lat = transform.transform(*xy[:2], errcheck=True)
    except ProjError:
        lat = lon = float("nan")
    result.append(layer, ref, when, lat, lon, extra)

