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

def tests():
    suite=unittest.defaultTestLoader.discover("tests")
    if not Path("tests/fixtures/pacote_v1.zip").is_file():
        def mark(node):
            for case in node:
                if isinstance(case,unittest.TestSuite):mark(case)
                elif case.id().endswith(".test_v1_package_replays"):
                    method=getattr(type(case),case._testMethodName)
                    unittest.skip("Arquivo histórico 1.0 disponível no kit completo local.")(method)
        mark(suite)
    return unittest.TextTestRunner(verbosity=2).run(suite).wasSuccessful()

if __name__=="__main__":
    prepare()
    if "--testar" in sys.argv and not tests():raise SystemExit(1)
