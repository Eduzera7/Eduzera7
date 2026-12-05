"""Publicação atômica de novos arquivos na mesma pasta do destino."""
from contextlib import contextmanager
import hashlib
import os
from pathlib import Path
import tempfile

from .model import DataError


def sha256_file(path):
    with open(path, "rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


@contextmanager
def new_output(destination, suffix):
    path = Path(destination)
    if path.suffix.casefold() != suffix:
        raise DataError(f"Escolha um arquivo com extensão {suffix}.")
    if path.exists():
        raise DataError("O arquivo já existe. Escolha um nome novo.")
    fd, name = tempfile.mkstemp(prefix=".aerotrace-", suffix=suffix, dir=path.parent)
    os.close(fd)
    temporary = Path(name)
    try:
        yield temporary
        if os.name == "nt":
            os.rename(temporary, path)
        else:
            os.link(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)

