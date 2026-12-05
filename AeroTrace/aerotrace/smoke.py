"""Aceitação pelo mesmo ponto de entrada do aplicativo empacotado."""
import json
from pathlib import Path
import platform
import sqlite3
import tempfile
import time
import tkinter as tk
from tkinter import ttk
from unittest.mock import patch

from . import VERSION
from .project import Selection
from .ui import Workbench, EXAMPLES, PAGES
from verificar import verify


def idle(root, ui):
    deadline = time.monotonic()+35
    while ui.busy and time.monotonic() < deadline:
        root.update()
        time.sleep(0.01)
    root.update()
    if ui.busy:
        raise RuntimeError("Tempo esgotado durante o trabalho da janela.")


def widgets(parent):
    for child in parent.winfo_children():
        yield child
        yield from widgets(child)


def run(report):
    root = tk.Tk()
    errors = []
    root.report_callback_exception = lambda kind, value, trace: errors.append(str(value))
    try:
        ui = Workbench(root)
        root.update()
        formats = ("csv", "fit", "shp", "gpkg", "gpx")
        paths = [next(EXAMPLES.glob("*."+ext)) for ext in formats]
        with patch("aerotrace.ui.messagebox.showerror", side_effect=lambda title, msg, **kw: errors.append(str(msg))):
            with patch("aerotrace.ui.filedialog.askopenfilenames", return_value=paths):
                ui.choose_source()
                idle(root, ui)
            expected = [72, 3, 4, 5, 6]
            if [len(s.result.records) for s in ui.items] != expected or ui.positions != 89:
                raise RuntimeError("A importação múltipla retornou contagens divergentes.")
            checks = [{"formato": ext, "registros": count} for ext, count in zip(formats, expected)]
            for page in PAGES:
                ui.show(page)
                root.update()
                if page == "Visão geral" and len(ui.canvas.find_withtag("ponto")) != 89:
                    raise RuntimeError("Gráfico de posições incompleto.")
            ui.filter_dialog()
            dialog = next(w for w in root.winfo_children() if isinstance(w, tk.Toplevel))
            options = [w for w in widgets(dialog) if isinstance(w, ttk.Combobox)]
            options[1].set("Com ocorrências")
            next(w for w in widgets(dialog) if isinstance(w, ttk.Button) and w.cget("text") == "Aplicar").invoke()
            root.update()
            tree = next(w for w in widgets(ui.body) if isinstance(w, ttk.Treeview))
            if [int(tree.item(i, "values")[0]) for i in tree.get_children()] != [19, 30, 41, 56]:
                raise RuntimeError("O filtro não apresentou os quatro registros esperados.")
            with tempfile.TemporaryDirectory() as tmp:
                folder = Path(tmp)
                project = folder/"Revisão.aerotrace"
                with patch("aerotrace.ui.filedialog.asksaveasfilename", return_value=str(project)):
                    ui.choose_save()
                    idle(root, ui)
                ui.apply(Selection())
                with patch("aerotrace.ui.filedialog.askopenfilename", return_value=str(project)):
                    ui.choose_project()
                    idle(root, ui)
                if len(ui.rows) != 4:
                    raise RuntimeError("O projeto não restaurou o filtro.")
                for ext in ("gpkg", "html", "zip"):
                    output = folder/("Seleção."+ext)
                    with patch("aerotrace.ui.filedialog.asksaveasfilename", return_value=str(output)):
                        ui.product(ext, ui.items[0])
                        idle(root, ui)
                    if not output.is_file() or ui.exported[0] != output:
                        raise RuntimeError("Exportação da janela falhou em "+ext)
                db = sqlite3.connect(folder/"Seleção.gpkg")
                try:
                    if db.execute("SELECT COUNT(*),COUNT(geom) FROM registros").fetchone() != (4, 3):
                        raise RuntimeError("Contagem do mapa filtrado divergente.")
                finally:
                    db.close()
                verify(folder/"Seleção.zip")
                with patch("aerotrace.ui.filedialog.askopenfilename", side_effect=[folder/"Seleção.zip", paths[0]]), \
                        patch("aerotrace.ui.messagebox.showinfo") as info:
                    ui.choose_replay()
                    idle(root, ui)
                    if not info.called or ui.status.get() != "Reprodução concluída":
                        raise RuntimeError("Falha na reprodução do ZIP.")
        if errors:
            raise RuntimeError(" / ".join(errors))
        data = {"aplicativo": VERSION, "sistema": platform.platform(), "janela_tk": root.tk.call("info", "patchlevel"),
                "paginas": list(PAGES), "ensaios": checks, "registros_conjunto": 90, "posicoes_conjunto": 89,
                "registros_filtro": 4, "posicoes_filtro": 3, "produtos": ["projeto", "GPKG", "HTML", "ZIP"]}
        with Path(report).open("x", encoding="utf-8") as file:
            json.dump(data, file, ensure_ascii=False, indent=2)
    finally:
        root.destroy()
