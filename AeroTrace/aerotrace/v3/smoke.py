"""Aceitação pelo ponto de entrada do executável distribuído."""
import json
from pathlib import Path
import platform
import tempfile
import time
import tkinter as tk
from unittest.mock import patch
from .desktop import Desktop,PAGES
from .store import database
from .. import VERSION
from verificar import verify

def run(report):
    import sys
    def offline(event,args):
        if event in {"socket.connect","socket.getaddrinfo","socket.gethostbyname","socket.sendto"}:
            raise RuntimeError("O autoteste bloqueia tentativas de rede.")
    sys.addaudithook(offline)
    root=tk.Tk()
    errors=[]
    root.report_callback_exception=lambda t,v,tb:errors.append(str(v))
    with tempfile.TemporaryDirectory() as tmp:
        folder=Path(tmp);p=folder/"Pesquisa sintética.at3";ui=Desktop(root)
        def idle():
            end=time.monotonic()+80
            while ui.busy and time.monotonic()<end:
                root.update();time.sleep(.01)
            root.update()
            if ui.busy or errors:raise RuntimeError(" | ".join(errors) or "Tempo de resposta excedido.")
        try:
            with patch("tkinter.messagebox.showerror",side_effect=lambda t,m,**k:errors.append(str(m))):
                with patch("tkinter.filedialog.asksaveasfilename",return_value=str(p)):
                    ui.demo();idle()
                with database(p,readonly=True) as db:
                    counts=[r[0] for r in db.execute("SELECT count FROM sources ORDER BY id")]
                    assert counts==[72,3,4,5,6],counts
                for name in PAGES:
                    ui.show(name);idle()
                for ext in ("csv","gpkg","html","pdf","xlsx","geojson","kml","kmz","zip"):
                    out=folder/("Produto."+ext)
                    with patch("tkinter.filedialog.asksaveasfilename",return_value=str(out)):
                        ui.product(ext);idle()
                    assert out.stat().st_size>0
                verify(folder/"Produto.zip")
                ui.show("Pesquisa de trajetórias");idle();ui.tree.selection_set("0")
                with patch("tkinter.simpledialog.askstring",return_value="Classificação sintética revisada"):
                    ui.review_lab();idle()
                with database(p,readonly=True) as db:
                    assert db.execute("SELECT count(*) FROM reviews").fetchone()[0]==1
                ui.toggle();idle()
                result=dict(aplicativo=VERSION,sistema=platform.platform(),arquitetura=platform.machine(),
                        janela_tk=root.tk.call("info","patchlevel"),paginas=list(PAGES),rede_python="bloqueada durante o autoteste",
                        ensaios=counts,registros_conjunto=sum(counts),exportacoes=9,revisoes=1)
                Path(report).write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding="utf-8")
        finally:
            root.destroy()
