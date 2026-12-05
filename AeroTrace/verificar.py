"""Verificador independente do pacote AeroTrace. Usa apenas a biblioteca padrão."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import sys
import zipfile

FILES = {"registros.csv", "registros.jsonl", "qualidade.json", "auditoria.json"}
HEX = re.compile(r"[0-9a-f]{64}\Z")


def verify(path, expected=None):
    """Confere o inventário e os bytes; um resumo externo pode ancorar o ZIP."""
    try:
        # Usa o mesmo descritor para o resumo e a inspeção dos membros.
        with open(path, "rb") as stream:
            digest = hashlib.file_digest(stream, "sha256").hexdigest()
            if expected is not None and digest != expected.strip().lower():
                raise ValueError("SHA-256 do pacote difere da referência externa.")
            stream.seek(0)
            with zipfile.ZipFile(stream) as archive:
                names = archive.namelist()
                if len(names) != len(FILES) + 1 or set(names) != FILES | {"manifesto.json"}:
                    raise ValueError("Inventário do pacote inesperado, incompleto ou duplicado.")
                if archive.getinfo("manifesto.json").file_size > 65536:
                    raise ValueError("Manifesto excede o limite do formato.")
                manifest = json.loads(archive.read("manifesto.json"))
                if manifest["esquema"] not in ("aerotrace.pacote/1","aerotrace.pacote/3") or set(manifest["produtos"]) != FILES:
                    raise ValueError("Esquema ou lista de produtos inválida.")
                for name in sorted(FILES):
                    item = manifest["produtos"][name]
                    if item["bytes"] != archive.getinfo(name).file_size or not HEX.fullmatch(item["sha256"]):
                        raise ValueError(f"Tamanho ou referência inválida em {name}.")
                    with archive.open(name) as part:
                        if hashlib.file_digest(part, "sha256").hexdigest() != item["sha256"]:
                            raise ValueError(f"Falha de integridade em {name}.")
                return digest, manifest
    except (OSError, EOFError, zipfile.BadZipFile, KeyError, TypeError, RuntimeError,
            NotImplementedError, ValueError) as exc:
        raise ValueError(f"Falha na verificação: {exc}") from exc


def main():
    parser = argparse.ArgumentParser(description="Verificar o inventário e os SHA-256 de uma exportação.")
    parser.add_argument("pacote", type=Path)
    parser.add_argument("--sha256", help="Resumo do ZIP guardado separadamente")
    args = parser.parse_args()
    try:
        digest, _ = verify(args.pacote, args.sha256)
    except ValueError as exc:
        print(exc, file=sys.stderr)
        return 1
    print(f"Integridade conferida. SHA-256 do pacote: {digest}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

