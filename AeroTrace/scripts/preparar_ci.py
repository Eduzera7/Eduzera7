"""Cria recursos demonstrativos no próprio executor utilizando fórmulas locais."""
from pathlib import Path
import sys
import unittest
from PIL import Image,ImageDraw
from scripts.gerar_exemplos import generate

def prepare():
    if not Path("examples").exists():
        generate("examples")
    icon=Path("assets/AeroTrace.ico")
    if not icon.exists():
        icon.parent.mkdir(exist_ok=True)
        im=Image.new("RGBA",(256,256),"#173b44");d=ImageDraw.Draw(im)
        pts=[(38,187),(96,64),(153,153),(214,66)]
        d.line(pts,fill="#70c8ac",width=14,joint="curve")
        for x,y in pts:d.ellipse((x-10,y-10,x+10,y+10),fill="#fff2cd")
        im.save(icon,sizes=[(16,16),(32,32),(48,48),(128,128),(256,256)])

def fixture_v1(path):
    # Reconstitui somente a amostra histórica sintética. O hash fixo da 1.0 é a referência independente.
    from unittest.mock import patch
    from aerotrace.engine import analyze
    from aerotrace.export import audit,write_archive
    from aerotrace.storage import sha256_file
    r=analyze(Path("examples/serie_sintetica.csv"))
    original=audit(r)
    original["versao"]="1.0.0"
    original["ambiente"]={"fitdecode":"0.11.0","geos":"3.13.1","proj":"9.5.1","pyproj":"3.7.2",
        "pyshp":"2.3.1","python":"3.13.14","shapely":"2.1.2","sqlite":"3.50.4"}
    path.parent.mkdir(parents=True,exist_ok=True)
    with patch("aerotrace.export.audit",return_value=original):
        write_archive(r,path)
    if sha256_file(path)!="4cefeaafeac062ec64deb050ed8663d119a9d59e93ffe037b3a6b4c25e9cea0e":
        raise RuntimeError("A amostra reconstituída diverge do ZIP sintético histórico.")

def tests():
    fixture=Path("tests/fixtures/pacote_v1.zip")
    if not fixture.exists():fixture_v1(fixture)
    suite=unittest.defaultTestLoader.discover("tests")
    result=unittest.TextTestRunner(verbosity=2).run(suite)
    if sys.platform=="win32":
        import platform,json
        output=Path("docs/validacao-3");output.mkdir(parents=True,exist_ok=True)
        (output/"testes-windows.json").write_text(json.dumps(dict(sistema=platform.platform(),executados=result.testsRun,
            falhas=len(result.failures),erros=len(result.errors),ignorados=len(result.skipped)),indent=2),encoding="utf-8")
    return result.wasSuccessful()

if __name__=="__main__":
    prepare()
    if "--testar" in sys.argv and not tests():raise SystemExit(1)
