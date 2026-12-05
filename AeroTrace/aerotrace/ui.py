"""Revisão local de coleções de dados GPS."""
from collections import Counter
from dataclasses import replace
import math
from pathlib import Path
from queue import Empty, Queue
from threading import Thread
import tkinter as tk
from tkinter import filedialog, messagebox, ttk
import tkinter.font as tkfont
from tkinter import simpledialog
from .storage import sha256_file

from . import VERSION
from .export import export_package, replay
from .model import DataError, MESSAGES
from .products import export_gpkg, export_report
from .project import Selection, STATUS, import_sources, open_project, save_project, selected_rows
from .source import FORMATS
from verificar import verify

INK, MUTED, PAPER, CARD, LINE = "#172f3a", "#425f66", "#eef4f3", "#ffffff", "#c5d6d4"
RAIL, RAIL_ON, ACCENT, AMBER = "#17353e", "#315963", "#096f63", "#a05a13"
EXAMPLES = Path(__file__).resolve().parent.parent / "examples"
DATA_TYPES = [("Dados GPS", "*.fit *.gpx *.csv *.shp *.gpkg"), ("Todos os arquivos", "*")]
PROJECT_TYPES = [("Projeto AeroTrace", "*.aerotrace")]
PAGES = ("Projeto", "Visão geral", "Registros", "Qualidade", "Exportações", "Integridade")
PAGE_SIZE, PLOT_LIMIT = 200, 1800


def readable(value):
    return value.replace("T", " ").replace(".000000Z", "Z") if value else "—"


class Workbench:
    def __init__(self, root):
        self.root = root
        root.title("AeroTrace 2.0 · Revisão de dados GPS")
        root.geometry("1160x740")
        root.minsize(910, 630)
        self.font = tkfont.nametofont("TkDefaultFont").actual("family")
        self.items = ()
        self.selection = Selection()
        self.rows = []
        self.total = self.positions = self.flagged = 0
        self.counts = Counter()
        self.exported = None
        self.page_index = 0
        self.busy = self.closing = False
        self.events = Queue()
        self.status = tk.StringVar(value="Pronto")
        self.nav = {}
        self.after_plot = None
        self.build_frame()
        self.show("Projeto")
        root.bind("<Control-o>", lambda _: self.choose_source())
        root.bind("<Control-s>", lambda _: self.choose_save())
        root.protocol("WM_DELETE_WINDOW", self.close)
        root.after(100, self.poll)

    def label(self, parent, value, size=11, color=INK, bold=False, **kw):
        opts = dict(bg=parent.cget("bg"), fg=color, anchor="w", justify="left",
                    font=(self.font, size, "bold" if bold else "normal"))
        opts.update(kw)
        return tk.Label(parent, text=value, **opts)

    def button(self, parent, text, command, primary=False):
        return ttk.Button(parent, text=text, command=command, style="Primary.TButton" if primary else "TButton")

    def build_frame(self):
        style = ttk.Style(self.root)
        style.theme_use("clam")
        style.configure("TButton", font=(self.font, 10), padding=(12, 8), background=CARD, foreground=INK)
        style.configure("Primary.TButton", background=ACCENT, foreground="white", borderwidth=0)
        style.map("Primary.TButton", background=[("active", "#00564d")], foreground=[("disabled", MUTED)])
        for name, color in (("Nav", RAIL), ("Selected", RAIL_ON)):
            style.configure(name+".TButton", background=color, foreground="white", anchor="w",
                            borderwidth=0, padding=(12, 10), font=(self.font, 11))
            style.map(name+".TButton", background=[("active", RAIL_ON)])
        style.configure("Treeview", rowheight=29, background=CARD, fieldbackground=CARD, foreground=INK)
        style.configure("Treeview.Heading", padding=(4, 8), background="#e0eae8", foreground=INK)
        rail = tk.Frame(self.root, bg=RAIL, width=164)
        rail.pack(side="left", fill="y")
        rail.pack_propagate(False)
        self.label(rail, "AeroTrace", 22, "white", True).pack(anchor="w", padx=16, pady=(23, 24))
        for name in PAGES:
            b = ttk.Button(rail, text=name, style="Nav.TButton", command=lambda n=name: self.show(n))
            b.pack(fill="x", padx=7, pady=2)
            self.nav[name] = b
        self.label(rail, "Versão "+VERSION, 10, "#bfdbd3").pack(side="bottom", padx=18, pady=16, anchor="w")
        main = tk.Frame(self.root, bg=PAPER)
        main.pack(fill="both", expand=True)
        bar = tk.Frame(main, bg=CARD, padx=16, pady=10)
        bar.pack(fill="x")
        self.context = self.label(bar, "Projeto local", 12, INK, True)
        self.context.pack(side="left", fill="x", expand=True)
        self.open_button = self.button(bar, "Adicionar arquivos", self.choose_source, True)
        self.open_button.pack(side="right")
        self.filters_button = self.button(bar, "Filtrar registros", self.filter_dialog)
        self.filters_button.pack(side="right", padx=6)
        footer = tk.Frame(main, bg=CARD, padx=15, pady=5)
        footer.pack(side="bottom", fill="x")
        self.label(footer, "", 10, MUTED, textvariable=self.status).pack(anchor="w")
        self.body = tk.Frame(main, bg=PAPER, padx=18, pady=14)
        self.body.pack(fill="both", expand=True)

    def close(self):
        if self.busy:
            self.closing = True
            self.status.set("Encerrando após concluir a operação…")
        else:
            self.root.destroy()

    def controls(self):
        self.open_button.configure(state="disabled" if self.busy else "normal")
        self.filters_button.configure(state="normal" if self.items and not self.busy else "disabled")

    def work(self, status, action, callback):
        if self.busy:
            return
        self.busy = True
        self.status.set(status)
        self.controls()

        def execute():
            try:
                self.events.put((callback, action(), None))
            except Exception as exc:
                self.events.put((callback, None, str(exc)))
        Thread(target=execute, daemon=True).start()

    def poll(self):
        try:
            callback, value, error = self.events.get_nowait()
        except Empty:
            pass
        else:
            self.busy = False
            if self.closing:
                self.root.destroy()
                return
            if error is not None:
                self.status.set("A operação falhou.")
                messagebox.showerror("AeroTrace · Falha", error, parent=self.root)
            else:
                callback(value)
            self.controls()
        self.root.after(100, self.poll)

    def show(self, page):
        if self.after_plot is not None:
            self.root.after_cancel(self.after_plot)
            self.after_plot = None
        self.page = page
        for w in self.body.winfo_children():
            w.destroy()
        for name, b in self.nav.items():
            b.configure(style="Selected.TButton" if name == page else "Nav.TButton")
        self.controls()
        if not self.items and page != "Integridade":
            self.welcome()
            return
        self.label(self.body, page, 23, bold=True).pack(anchor="w", pady=(1, 8))
        if self.items and page in ("Visão geral", "Registros", "Qualidade", "Exportações"):
            self.label(self.body, self.scope_text(), 10, MUTED, wraplength=740).pack(anchor="w", pady=(0, 7))
        {"Projeto": self.project_page, "Visão geral": self.overview, "Registros": self.records_page,
         "Qualidade": self.quality, "Exportações": self.exports, "Integridade": self.integrity}[page]()

    def scope_text(self):
        chosen = next((s.result.main for s in self.items if s.key == self.selection.source), "Todas as fontes")
        text = f"{chosen}   ·   {self.selection.status}   ·   {len(self.rows)} de {self.total} registros"
        if self.selection.start or self.selection.end:
            text += f"   ·   UTC {self.selection.start or '…'} a {self.selection.end or '…'}"
        return text

    def welcome(self):
        pane = tk.Frame(self.body, bg=CARD, padx=26, pady=32)
        pane.pack(fill="both", expand=True)
        self.label(pane, "Abra seu projeto de GPS", 26, bold=True).pack(anchor="w", pady=(7, 9))
        self.label(pane, "Reúna arquivos locais, confira os registros e leve os pontos para o seu mapa.",
                   12, MUTED, wraplength=560).pack(anchor="w")
        self.label(pane, "FIT   /   GPX   /   SHP   /   CSV   /   GPKG",
                   11, ACCENT, True).pack(anchor="w", pady=(25, 12))
        actions = tk.Frame(pane, bg=CARD)
        actions.pack(anchor="w")
        self.button(actions, "Explorar exemplos sintéticos", self.demo, True).pack(side="left")
        self.button(actions, "Abrir projeto salvo", self.choose_project).pack(side="left", padx=8)

    def choose_source(self):
        if self.busy:
            return
        paths = filedialog.askopenfilenames(
            parent=self.root, title="Adicionar uma ou mais fontes", filetypes=DATA_TYPES)
        if paths:
            self.load(paths)

    def demo(self):
        self.load(sorted(p for p in EXAMPLES.iterdir() if p.suffix.lower() in FORMATS))

    def load(self, paths):
        previous = self.items
        self.work("Lendo e conferindo os arquivos…", lambda: import_sources(paths, previous),
                  lambda items: self.present(items, self.selection, f"{len(items)-len(previous)} nova(s) fonte(s)"))

    def present(self, items, selection, message):
        self.items = items
        self.exported = None
        self.apply(selection)
        self.status.set(message)
        self.context.configure(text=f"Projeto local   /   {len(items)} fonte(s)")
        self.show("Projeto")

    def apply(self, selection):
        self.selection = selection
        self.rows = list(selected_rows(self.items, selection))
        self.total = sum(len(s.result.records) for s in self.items)
        self.positions = sum(r.lat is not None for s, r in self.rows)
        self.flagged = sum(bool(r.issues) for s, r in self.rows)
        self.counts = Counter(c for s, r in self.rows for c in r.issues)
        self.page_index = 0

    def choose_save(self):
        if self.busy or not self.items:
            return
        path = filedialog.asksaveasfilename(parent=self.root, title="Salvar nova cópia do projeto",
                                            filetypes=PROJECT_TYPES, defaultextension=".aerotrace", initialfile="Revisao.aerotrace")
        if path:
            items, selection = self.items, self.selection
            self.work("Salvando projeto…", lambda: save_project(items, selection, path),
                      lambda _: self.status.set("Projeto salvo em "+str(path)))

    def choose_project(self):
        if self.busy:
            return
        path = filedialog.askopenfilename(
            parent=self.root, title="Abrir projeto e conferir as fontes", filetypes=PROJECT_TYPES)
        if path:
            self.work("Reabrindo e conferindo cada fonte…", lambda: open_project(path),
                      lambda pair: self.present(*pair, "Projeto reaberto e componentes conferidos"))

    def filter_dialog(self):
        if self.busy or not self.items:
            return
        dialog = tk.Toplevel(self.root)
        dialog.title("Filtrar registros")
        dialog.transient(self.root)
        dialog.configure(bg=PAPER, padx=18, pady=15)
        labels = ["Todas as fontes"] + [f"{i} · {s.result.main}" for i, s in enumerate(self.items, 1)]
        keys = [""] + [s.key for s in self.items]
        source = tk.StringVar(value=labels[keys.index(self.selection.source)])
        status = tk.StringVar(value=self.selection.status)
        start = tk.StringVar(value=self.selection.start)
        end = tk.StringVar(value=self.selection.end)
        for i, (name, var, options) in enumerate((("Fonte", source, labels), ("Qualidade", status, STATUS),
                                                  ("De (dia UTC)", start, None), ("Até (dia UTC)", end, None))):
            self.label(dialog, name).grid(row=i, column=0, sticky="w", pady=6, padx=(0, 10))
            field = ttk.Combobox(dialog, textvariable=var, values=options, state="readonly",
                                 width=34) if options else ttk.Entry(dialog, textvariable=var)
            field.grid(row=i, column=1, sticky="ew", pady=4)
        self.label(dialog, "Datas opcionais em DD/MM/AAAA. Os limites incluem o dia inteiro.", 10, MUTED).grid(
            row=4, column=0, columnspan=2, sticky="w", pady=6)

        def finish(clear=False):
            try:
                selection = Selection() if clear else Selection(
                    keys[labels.index(source.get())], status.get(), start.get(), end.get())
            except ValueError as exc:
                messagebox.showerror("Confira o filtro", str(exc), parent=dialog)
                return
            self.apply(selection)
            dialog.destroy()
            self.show("Registros")
        actions = tk.Frame(dialog, bg=PAPER)
        actions.grid(row=5, column=0, columnspan=2, sticky="e", pady=5)
        self.button(actions, "Limpar filtros", lambda: finish(True)).pack(side="left", padx=5)
        self.button(actions, "Aplicar", finish, True).pack(side="left")
        dialog.bind("<Escape>", lambda _: dialog.destroy())
        dialog.bind("<Return>", lambda _: finish())
        dialog.grab_set()

    def project_page(self):
        bar = tk.Frame(self.body, bg=PAPER)
        bar.pack(fill="x", pady=(0, 9))
        self.button(bar, "Salvar projeto", self.choose_save, True).pack(side="left")
        self.button(bar, "Abrir projeto", self.choose_project).pack(side="left", padx=5)
        self.button(bar, "Novo projeto", self.new_project).pack(side="right")
        self.label(self.body, f"{len(self.items)} fontes   ·   {self.total} registros no conjunto",
                   12, MUTED).pack(anchor="w", pady=(0, 8))
        bottom = tk.Frame(self.body, bg=PAPER)
        bottom.pack(side="bottom", fill="x", pady=(6, 0))
        tree = self.table(self.body, (("name", "Fonte", 240), ("format", "Formato", 68), ("n", "Registros", 78),
                                      ("pos", "Posições", 78), ("q", "Com ocorrências", 120)))
        for s in self.items:
            counts = s.result.summary()
            tree.insert("", "end", iid=s.key, values=(s.result.main, s.path.suffix[1:].upper(), counts["registros"],
                        counts["posicoes_validas"], counts["registros_com_ocorrencias"]))

        def inspect_source(_=None):
            if tree.selection():
                self.apply(Selection(source=tree.selection()[0]))
                self.show("Registros")
        tree.bind("<Double-1>", inspect_source)
        tree.bind("<Return>", inspect_source)
        if self.items:
            tree.selection_set(self.items[0].key)
        self.button(bottom, "Ver registros da fonte", inspect_source).pack(side="left")
        self.button(bottom, "Ver todo o conjunto", self.show_all).pack(side="left", padx=6)

        def remove_selected():
            if self.busy or not tree.selection():
                return
            key = tree.selection()[0]
            kept = tuple(s for s in self.items if s.key != key)
            selection = replace(self.selection, source="") if self.selection.source == key else self.selection
            self.present(kept, selection, "Fonte removida da lista do projeto")
        self.button(bottom, "Remover da lista", remove_selected).pack(side="right")

    def new_project(self):
        if self.busy:
            return
        if messagebox.askyesno("Novo projeto", "Fechar a seleção atual e iniciar outro projeto?", parent=self.root):
            self.present((), Selection(), "Pronto para adicionar fontes")

    def show_all(self):
        self.apply(Selection())
        self.show("Visão geral")

    def overview(self):
        cards = tk.Frame(self.body, bg=PAPER)
        cards.pack(fill="x")
        for i, (label, n) in enumerate((("Registros", len(self.rows)), ("Posições válidas", self.positions), ("Com ocorrências", self.flagged))):
            cards.columnconfigure(i, weight=1, uniform="kpi")
            card = tk.Frame(cards, bg=CARD, padx=12, pady=8)
            card.grid(row=0, column=i, sticky="nsew", padx=(6 if i else 0, 0))
            self.label(card, label, 10, MUTED).pack(anchor="w")
            self.label(card, str(n), 21, AMBER if i == 2 else INK, True).pack(anchor="w")
        box = tk.Frame(self.body, bg=CARD, padx=12, pady=9)
        box.pack(fill="both", expand=True, pady=(9, 0))
        self.label(box, "Posições fornecidas", 15, bold=True).pack(anchor="w")
        self.label(box, "Longitude × latitude em graus · clique em um ponto para ler o registro", 10, MUTED).pack(anchor="w")
        self.canvas = tk.Canvas(box, background=CARD, highlightthickness=0, height=150)
        self.canvas.pack(fill="both", expand=True)
        self.canvas.bind("<Configure>", self.schedule_plot)
        self.canvas.bind("<Button-1>", self.pick_point)
        self.plot_note = self.label(box, "", 10, MUTED)
        self.plot_note.pack(anchor="w")

    def schedule_plot(self, _event):
        if self.after_plot is not None:
            self.root.after_cancel(self.after_plot)
        self.after_plot = self.root.after_idle(self.plot)

    def plot(self):
        self.after_plot = None
        c = self.canvas
        c.delete("all")
        pts = [(i, r) for i, (_, r) in enumerate(self.rows) if r.lat is not None]
        if not pts:
            c.create_text(16, 40, anchor="w", fill=MUTED, text="Nenhuma posição válida para exibir.")
            self.plot_note.configure(text="0 posições")
            return
        w, h = c.winfo_width(), c.winfo_height()
        if w < 130 or h < 90:
            return
        left, right, top, bottom = 80, w - 35, 18, h - 30

        def limits(values):
            low, high = min(values), max(values)
            pad = max((high - low) * 0.06, 0.000001)
            return low - pad, high + pad
        west, east = limits([r.lon for _, r in pts])
        south, north = limits([r.lat for _, r in pts])
        for i in range(5):
            f = i / 4
            x, y = left + f * (right - left), bottom - f * (bottom - top)
            c.create_line(x, top, x, bottom, fill=LINE, dash=(2, 4))
            c.create_line(left, y, right, y, fill=LINE, dash=(2, 4))
            c.create_text(x, bottom + 14, fill=MUTED, text=f"{west+f*(east-west):.5f}")
            c.create_text(left - 7, y, fill=MUTED, anchor="e", text=f"{south+f*(north-south):.5f}")
        stride = math.ceil(len(pts) / PLOT_LIMIT)
        sample = pts[::stride]
        for index, r in sample:
            x = left + (r.lon - west) * (right - left) / (east - west)
            y = bottom - (r.lat - south) * (bottom - top) / (north - south)
            color = AMBER if r.issues else ACCENT
            c.create_oval(x-3, y-3, x+3, y+3, fill=color, outline="", tags=(f"r{index}", "ponto"))
        self.plot_note.configure(
            text=f"{len(sample)} de {len(pts)} posições válidas exibidas   ·   Âmbar indica ocorrência")

    def table(self, parent, columns):
        frame = ttk.Frame(parent)
        frame.pack(fill="both", expand=True)
        tree = ttk.Treeview(frame, columns=[key for key, _, _ in columns],
                            show="headings", selectmode="browse", height=5)
        for key, title, size in columns:
            tree.heading(key, text=title, anchor="w")
            tree.column(key, width=size, minwidth=42, stretch=True)
        vs = ttk.Scrollbar(frame, orient="vertical", command=tree.yview)
        hs = ttk.Scrollbar(frame, orient="horizontal", command=tree.xview)
        tree.configure(yscrollcommand=vs.set, xscrollcommand=hs.set)
        tree.grid(row=0, column=0, sticky="nsew")
        vs.grid(row=0, column=1, sticky="ns")
        hs.grid(row=1, column=0, sticky="ew")
        frame.rowconfigure(0, weight=1)
        frame.columnconfigure(0, weight=1)
        return tree

    def pick_point(self, event):
        for item in reversed(self.canvas.find_overlapping(event.x-3, event.y-3, event.x+3, event.y+3)):
            tags = self.canvas.gettags(item)
            if "ponto" in tags:
                self.inspect(*self.rows[int(tags[0][1:])])
                break

    def inspect(self, source, r):
        issues = "\n".join(MESSAGES[c] for c in r.issues) or "Sem ocorrências"
        messagebox.showinfo(f"Registro {r.index}", f"{source.result.main}\n{r.layer} · {r.ref}\n\n"
                            f"Horário na fonte: {r.source_time or '—'}\nUTC: {readable(r.utc)}\n"
                            f"Latitude: {r.lat if r.lat is not None else '—'}\nLongitude: {r.lon if r.lon is not None else '—'}\n\n"
                            f"{issues}", parent=self.root)

    def records_page(self):
        pager = tk.Frame(self.body, bg=PAPER)
        pager.pack(side="bottom", fill="x", pady=(6, 0))
        pages = max(1, math.ceil(len(self.rows)/PAGE_SIZE))
        self.label(pager, f"Página {self.page_index+1} de {pages}", 10, MUTED).pack(side="left")

        def move(delta):
            self.page_index += delta
            self.show("Registros")
        for label, delta, enabled in (("Seguinte", 1, self.page_index+1 < pages), ("Anterior", -1, self.page_index > 0)):
            b = self.button(pager, label, lambda d=delta: move(d))
            b.configure(state="normal" if enabled else "disabled")
            b.pack(side="right", padx=2)
        tree = self.table(self.body, (("n", "Nº", 43), ("src", "Fonte", 160), ("ref", "Origem", 140),
                                      ("time", "Horário UTC", 158), ("lat", "Latitude", 78), ("lon", "Longitude", 78), ("q", "Qualidade", 130)))
        offset = self.page_index * PAGE_SIZE
        for i, (s, r) in enumerate(self.rows[offset:offset+PAGE_SIZE], offset):
            coords = ["—" if v is None else f"{v:.7f}" for v in (r.lat, r.lon)]
            tree.insert("", "end", iid=str(i), values=(r.index, s.result.main, f"{r.layer} / {r.ref}",
                        readable(r.utc), *coords, ", ".join(r.issues) or "Sem ocorrências"))

        def details(_):
            if tree.selection():
                self.inspect(*self.rows[int(tree.selection()[0])])
        tree.bind("<Double-1>", details)
        tree.bind("<Return>", details)
        if not self.rows:
            self.status.set("Nenhum registro atende ao filtro. Use Filtrar registros para alterar a seleção.")

    def quality(self):
        actions = tk.Frame(self.body, bg=PAPER)
        actions.pack(side="bottom", fill="x", pady=(6, 0))
        tree = self.table(self.body, (("code", "Código", 160), ("rule", "Verificação", 320), ("q", "Registros", 75)))
        for key, label in MESSAGES.items():
            tree.insert("", "end", iid=key, values=(key, label, self.counts[key]))

        def by_code(_=None):
            if tree.selection():
                self.drill(tree.selection()[0])
        tree.bind("<Double-1>", by_code)
        tree.bind("<Return>", by_code)
        self.button(actions, "Ver todas as ocorrências", lambda: self.drill("Com ocorrências")).pack(side="left")
        self.button(actions, "Revisar código selecionado", by_code).pack(side="left", padx=6)

    def drill(self, status):
        self.apply(replace(self.selection, status=status))
        self.show("Registros")

    def exports(self):
        def panel(title, desc):
            pane = tk.Frame(self.body, bg=CARD, padx=12, pady=8)
            pane.pack(fill="x", pady=(0, 7))
            self.label(pane, title, 14, bold=True).pack(anchor="w")
            self.label(pane, desc, 10, MUTED, wraplength=665).pack(anchor="w", pady=(2, 4))
            bar = tk.Frame(pane, bg=CARD)
            bar.pack(anchor="w")
            return bar
        geo = panel("Mapa para ArcGIS ou QGIS",
                    "GeoPackage com os registros filtrados, as posições fornecidas e o inventário das fontes.")
        self.button(geo, "Salvar mapa .gpkg", lambda: self.product("gpkg"), True).pack(side="left")
        html = panel("Relatório para impressão",
                     "Resumo da seleção, contagens de qualidade e SHA-256. Abra o HTML no navegador para imprimir.")
        self.button(html, "Salvar relatório .html", lambda: self.product("html")).pack(side="left")
        audit = panel("Pacote integral de auditoria",
                      "Inclui todos os registros da fonte escolhida, o CSV, o JSONL e o manifesto de integridade.")
        combo = ttk.Combobox(audit, state="readonly", width=31, values=[
                             f"{i} · {s.result.main}" for i, s in enumerate(self.items, 1)])
        combo.current(next((i for i, s in enumerate(self.items) if s.key == self.selection.source), 0))
        combo.pack(side="left", padx=(0, 5))
        self.button(audit, "Salvar pacote .zip", lambda: self.product(
            "zip", self.items[combo.current()])).pack(side="left")

    def product(self, kind, source=None):
        if self.busy or not self.items:
            return
        names = {"gpkg": "Mapa de registros", "html": "Relatório de revisão", "zip": "Pacote integral"}
        label = names[kind]
        path = filedialog.asksaveasfilename(parent=self.root, title="Salvar "+label.lower(), defaultextension="."+kind,
                                            initialfile=label+"."+kind, filetypes=[(label, "*."+kind)])
        if not path:
            return
        items, selection = self.items, self.selection

        def write():
            if kind == "zip":
                return export_package(source.result, path)
            writer = export_gpkg if kind == "gpkg" else export_report
            return writer(items, selection, path)
        self.work("Gerando "+label.lower()+"…", write, lambda digest: self.did_export(path, digest))

    def did_export(self, path, digest):
        self.exported = (Path(path), digest)
        self.status.set("Arquivo salvo em "+str(path))
        self.show("Integridade")

    def integrity(self):
        actions = tk.Frame(self.body, bg=PAPER)
        actions.pack(side="bottom", fill="x", pady=(5, 0))
        self.button(actions, "Conferir pacote ZIP", self.choose_verify).pack(side="left")
        self.button(actions, "Reproduzir análise do ZIP", self.choose_replay).pack(side="left", padx=6)
        self.button(actions, "Comparar SHA-256", self.compare_digest).pack(side="left")
        if self.exported:
            path, digest = self.exported
            last = tk.Frame(self.body, bg=CARD, padx=10, pady=5)
            last.pack(side="bottom", fill="x")
            self.label(last, "Última exportação · "+path.name, 11, bold=True).pack(anchor="w")
            self.label(last, digest, 10, MUTED).pack(anchor="w")
            self.button(last, "Copiar SHA-256 da exportação", lambda: self.copy(digest)).pack(anchor="w")
        if self.items:
            self.label(self.body, "Componentes originais do projeto", 13, bold=True).pack(anchor="w", pady=(0, 5))
            copybar = tk.Frame(self.body, bg=PAPER)
            copybar.pack(side="bottom", fill="x", pady=4)
            tree = self.table(self.body, (("name", "Fonte", 150), ("file", "Componente", 160),
                              ("size", "Bytes", 60), ("sha", "SHA-256", 430)))
            for s in self.items:
                for f in s.result.sources:
                    tree.insert("", "end", values=(s.result.main, f["nome"], f["bytes"], f["sha256"]))

            def copy_selected():
                if tree.selection():
                    self.copy(tree.item(tree.selection()[0], "values")[3])
            self.button(copybar, "Copiar SHA-256 do componente", copy_selected).pack(side="left")

    def copy(self, value):
        self.root.clipboard_clear()
        self.root.clipboard_append(value)
        self.status.set("SHA-256 copiado")

    def compare_digest(self):
        if self.busy:
            return
        path = filedialog.askopenfilename(parent=self.root, title="Conferir SHA-256 de um arquivo local")
        if not path:
            return
        expected = simpledialog.askstring(
            "SHA-256 de referência", "Cole o SHA-256 guardado separadamente.", parent=self.root)
        if expected is None:
            return
        expected = expected.strip().lower()
        if len(expected) != 64 or any(c not in "0123456789abcdef" for c in expected):
            messagebox.showerror("Referência inválida",
                                 "O SHA-256 deve ter 64 caracteres hexadecimais.", parent=self.root)
            return

        def confirm(value):
            if value == expected:
                self.status.set("SHA-256 coincide com a referência")
            else:
                self.status.set("SHA-256 divergente")
                messagebox.showerror("Resumos diferentes",
                                     "O arquivo difere da referência informada.", parent=self.root)
        self.work("Calculando SHA-256…", lambda: sha256_file(path), confirm)

    def choose_verify(self):
        if self.busy:
            return
        path = filedialog.askopenfilename(parent=self.root, title="Conferir pacote exportado",
                                          filetypes=[("Pacote ZIP", "*.zip")])
        if path:
            self.work("Conferindo os resumos do pacote…", lambda: verify(path)[0],
                      lambda digest: self.verified(path, digest))

    def verified(self, path, digest):
        self.status.set("Inventário e resumos internos conferidos")
        messagebox.showinfo("Verificação de integridade", f"{Path(path).name}\n\nSHA-256 do pacote\n{digest}",
                            parent=self.root)

    def choose_replay(self):
        if self.busy:
            return
        package = filedialog.askopenfilename(parent=self.root, title="Reproduzir · selecione a exportação",
                                             filetypes=[("Pacote ZIP", "*.zip")])
        if not package:
            return
        source = filedialog.askopenfilename(parent=self.root, title="Reproduzir · selecione a fonte original",
                                            filetypes=DATA_TYPES)
        if source:
            self.work("Recalculando os produtos a partir da fonte…", lambda: replay(source, package),
                      self.reproduced)

    def reproduced(self, same_environment):
        self.status.set("Reprodução concluída")
        versions = "As versões dos ambientes coincidem." if same_environment else "As versões dos ambientes diferem."
        messagebox.showinfo("Reprodução da análise", "Os componentes de origem, a receita e os produtos "
                            f"analíticos conferem.\n\n{versions}", parent=self.root)


def launch():
    root = tk.Tk()
    Workbench(root)
    root.mainloop()
