"""Copia os avisos de redistribuição junto à distribuição local do macOS."""
import importlib.metadata as metadata
from pathlib import Path
import shutil
import sys
import sysconfig


def collect(destination):
    destination = Path(destination)
    destination.mkdir(parents=True, exist_ok=True)
    for name in ("fitdecode", "pyshp", "pyproj", "shapely", "numpy", "certifi", "pyinstaller"):
        package = metadata.distribution(name)
        for entry in package.files or []:
            if ".dist-info" not in entry.parts[0]:
                continue
            if (entry.name != "METADATA" and "licen" not in str(entry).lower()
                    and "copying" not in str(entry).lower() and "notice" not in str(entry).lower()):
                continue
            target = destination / name / Path(*entry.parts[1:])
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(package.locate_file(entry), target)
    shutil.copyfile(Path(sysconfig.get_path("stdlib")) / "LICENSE.txt", destination / "Python.txt")
    for framework in ("Tcl", "Tk"):
        for license_path in Path(sys.base_prefix).glob(f"Frameworks/{framework}.framework/Versions/*/Resources/license.terms"):
            shutil.copyfile(license_path, destination / (framework + ".txt"))
            break


if __name__ == "__main__":
    collect(sys.argv[1])

