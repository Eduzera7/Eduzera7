"""Aplicação desktop local. Cada trabalho abre a sua conexão SQLite."""
from datetime import datetime
import json
from pathlib import Path
import queue
import threading
import time
import tkinter as tk
from tkinter import ttk,filedialog,messagebox,simpledialog
from .. import VERSION
from ..model import DataError
from ..ui import EXAMPLES
from .store import database,import_file,page,review,Cancelled,encode
from .queries import quality,extent,viewport,intervals,timeline
from .temporal import normalize,zone
from .inputs import csv_header,fields
from .outputs import export
from .lab import study,scenario

PAGES=("Visão geral","Projetos","Importação de dados","Registros GPS","Mapa geográfico","Linha do tempo",
       "Pesquisa de trajetórias","Pesquisa de imobilidade","Referências geográficas","Qualidade dos dados",
       "Relatórios","Exportações","Auditoria","Configurações")
TYPES=[("Dados geográficos","*.csv *.fit *.shp *.gpkg *.gpx *.kml *.kmz *.geojson *.json *.zip"),("Todos","*.*")]
TITLES={"id":"Registro","source":"Fonte","ref":"Referência original","layer":"Camada","original":"Horário original","utc":"UTC",
        "lat":"Latitude","lon":"Longitude","issues":"Ocorrências","role":"Tipo","name":"Nome","count":"Registros","identity":"Identificador",
        "action":"Ação","details":"Detalhes","kind":"Tipo","subject":"Objeto","note":"Revisão"}

def pretty(obj):
    return json.dumps(obj,ensure_ascii=False,indent=2,default=str)

class Desktop:
    def __init__(self,root,path=None):
        self.root=root;self.path=Path(path) if path else None
        self.busy=False;self.messages=queue.Queue();self.cancel=threading.Event()
        self.status=tk.StringVar(value="Selecione um projeto ou abra a demonstração.")
        self.filter={};self.options={};self.position=[0];self.timekeys=[None];self.box=None
        self.source_values={};self.current=PAGES[0];self.dark=False;self.references=True;self.selected=None
        self.basemap=None;self.running=False;self.task_id=0;self.on_close=False;self.zone="";self.case=tk.StringVar(value="Amostragem regular")
        self.speed=tk.StringVar(value="1"); self.detail=None
        root.title("AeroTrace 3.0 · Pesquisa geoespacial");root.geometry("1140x760");root.minsize(910,600)
        self.style=ttk.Style();self.style.theme_use("clam")
        self.split=ttk.Panedwindow(root,orient="horizontal");self.split.pack(fill="both",expand=True)
        nav=tk.Frame(self.split,bg="#173b44",width=216);self.split.add(nav,weight=0)
        tk.Label(nav,text="AeroTrace",fg="#f8f6e8",bg="#173b44",font=("Segoe UI",24,"bold"),anchor="w").pack(fill="x",padx=14,pady=(14,0))
        tk.Label(nav,text="Pesquisa geoespacial  /  3.0",fg="#b3d5cf",bg="#173b44",anchor="w").pack(fill="x",padx=16,pady=(0,12))
        self.nav={}
        for name in PAGES:
            b=tk.Label(nav,text=name,fg="white",bg="#173b44",anchor="w",padx=17,pady=4,cursor="hand2")
            b.pack(fill="x");b.bind("<Button-1>",lambda e,n=name:self.show(n));self.nav[name]=b
        pane=ttk.Frame(self.split,padding=16);self.split.add(pane,weight=1)
        self.title=ttk.Label(pane,font=("Segoe UI",23,"bold"));self.title.pack(anchor="w")
        self.project_label=ttk.Label(pane);self.project_label.pack(anchor="w",pady=(0,9))
        self.body=ttk.Frame(pane);self.body.pack(fill="both",expand=True)
        foot=ttk.Frame(pane);foot.pack(fill="x",pady=(8,0))
        self.meter=ttk.Label(foot);self.meter.pack(side="right",padx=4)
        self.last_meter=0
        self.bar=ttk.Progressbar(foot,length=90);self.bar.pack(side="right")
        self.stopbtn=ttk.Button(foot,text="Cancelar",command=self.cancel.set);self.stopbtn.pack(side="right",padx=5)
        ttk.Label(foot,textvariable=self.status,wraplength=550).pack(side="left")
        root.bind("<Control-o>",lambda e:self.open_project());root.bind("<Control-i>",lambda e:self.choose())
        root.bind("<Escape>",lambda e:self.cancel.set())
        root.protocol("WM_DELETE_WINDOW",self.close)
        self.theme();self.show(self.current);root.after(50,self.poll)
    def theme(self):
        fg,bg,field=("#e6f3f0","#172b32","#203840") if self.dark else ("#173b44","#f1f5f2","#ffffff")
        self.style.configure(".",background=bg,foreground=fg,font=("Segoe UI",10))
        self.style.configure("Treeview",fieldbackground=field,background=field,foreground=fg,rowheight=25)
        self.style.configure("Treeview.Heading",foreground=fg,background=bg)
        self.style.map("Treeview",background=[("selected","#146a6b")],foreground=[("selected","#ffffff")])
    def close(self):
        if self.busy:
            self.cancel.set();self.on_close=True;self.status.set("Encerrando após concluir a transação…")
        else:
            self.root.destroy()
    def task(self,work,done=None):
        if self.busy:
            self.status.set("Aguarde a tarefa atual ou use Cancelar.");return
        self.busy=True;self.cancel.clear();self.started=time.monotonic();self.task_id+=1
        self.status.set("Processando…");self.bar.configure(mode="indeterminate");self.bar.start(25)
        def run():
            try:
                result=work()
                self.messages.put(("ok",result,done))
            except Exception as e:
                self.messages.put(("erro",str(e),type(e).__name__))
        threading.Thread(target=run,name="AeroTrace-dados",daemon=True).start()
    def poll(self):
        if time.monotonic()-self.last_meter>2:
            from .resources import peak_mb
            try:self.meter.configure(text=f"Pico RAM {peak_mb():.0f} MiB")
            except OSError:self.meter.configure(text="RAM indisponível")
            self.last_meter=time.monotonic()
        try:
            while True:
                typ,data,arg=self.messages.get_nowait()
                if typ=="progresso":
                    n,total=arg
                    self.status.set(f"{data} · {n:,}"+(f" / {total:,}" if total else ""))
                    if total:
                        self.bar.stop();self.bar.configure(mode="determinate",value=n/total*100)
                    elif str(self.bar.cget("mode"))!="indeterminate":
                        self.bar.configure(mode="indeterminate");self.bar.start(25)
                    continue
                self.busy=False;self.bar.stop();self.bar.configure(mode="determinate",value=0)
                if self.on_close:
                    self.root.destroy();return
                if typ=="erro":
                    self.status.set(data);self.running=False
                    if arg!="Cancelled":
                        messagebox.showerror("AeroTrace",data,parent=self.root)
                else:
                    self.status.set(f"Concluído em {time.monotonic()-self.started:.2f} s")
                    if arg:
                        arg(data)
        except queue.Empty:
            pass
        self.root.after(55,self.poll)
    def progress(self,stage,n,total):
        self.messages.put(("progresso",stage,(n,total)))
    def query(self,fn,done,write=False):
        if not self.path:
            return
        path=self.path
        def run():
            with database(path,readonly=not write) as db:
                db.set_progress_handler(lambda:int(self.cancel.is_set()),10000)
                try:
                    return fn(db)
                except Exception:
                    if self.cancel.is_set():
                        raise Cancelled("Consulta cancelada.")
                    raise
        self.task(run,done)
    def toolbar(self):
        bar=ttk.Frame(self.body);bar.pack(fill="x",pady=(2,7));return bar
    def button(self,bar,text,fn):
        ttk.Button(bar,text=text,command=fn).pack(side="left",padx=(0,4))
    def info(self,text):
        ttk.Label(self.body,text=text,wraplength=780,justify="left").pack(anchor="w",pady=(5,8))
    def table(self,cols,rows,callback=None):
        frame=ttk.Frame(self.body);frame.pack(fill="both",expand=True)
        tree=ttk.Treeview(frame,columns=cols,show="headings",selectmode="browse")
        sy=ttk.Scrollbar(frame,orient="vertical",command=tree.yview);sx=ttk.Scrollbar(frame,orient="horizontal",command=tree.xview)
        tree.configure(yscrollcommand=sy.set,xscrollcommand=sx.set)
        sx.pack(side="bottom",fill="x");sy.pack(side="right",fill="y");tree.pack(fill="both",expand=True)
        for k in cols:
            tree.heading(k,text=TITLES.get(k,k.replace("_"," ").capitalize()));tree.column(k,width=160 if k in ("utc","name","subject") else 110,minwidth=60)
        for i,row in enumerate(rows):
            tree.insert("","end",iid=str(i),values=[row[k] if row[k] is not None else "—" for k in cols])
        if callback:
            tree.bind("<Double-1>",lambda e:callback(rows[int(tree.selection()[0])]) if tree.selection() else None)
        self.tree=tree
        return tree
    def textview(self,text):
        t=tk.Text(self.body,wrap="word",padx=10,pady=10,bg="#203840" if self.dark else "#ffffff",fg="#ffffff" if self.dark else "#173b44")
        t.pack(fill="both",expand=True);t.insert("1.0",text);t.configure(state="disabled")
    def show(self,name,*,keep_play=False):
        if self.busy:
            return
        if not keep_play:
            self.running=False
        self.current=name;self.title.configure(text=name)
        self.project_label.configure(text=(self.path.name if self.path else "Nenhum projeto aberto")+"   ·   Local e offline")
        for p,b in self.nav.items():
            b.configure(bg="#2c676c" if p==name else "#173b44")
        for w in self.body.winfo_children():
            w.destroy()
        if name in ("Projetos","Visão geral"):
            bar=self.toolbar()
            for title,fn in (("Novo projeto",self.new_project),("Abrir",self.open_project),("Demonstração",self.demo),("Migrar da 2.0",self.migration)):
                self.button(bar,title,fn)
            if self.path:
                self.query(lambda db:list(db.execute("SELECT id,name,role,count,identity FROM sources ORDER BY id")),
                    lambda rows:self.sources(rows))
            else:
                self.info("Para conhecer o programa, abra a demonstração. Para guardar seu trabalho, crie um projeto em uma pasta local.")
            return
        if name=="Configurações":
            bar=self.toolbar();self.button(bar,"Alternar tema",self.toggle)
            self.button(bar,"Fuso para novas fontes",self.choose_zone);self.button(bar,"Associação de campos CSV",self.mapping)
            self.info("Fuso para horários sem indicação: "+(self.zone or "indeterminado")+". Configurações de cada importação são registradas no projeto.")
            self.info("Ctrl+O abre um projeto. Ctrl+I importa fontes. Esc cancela a tarefa em andamento.")
            return
        if not self.path:
            self.info("Crie ou abra um projeto na área Projetos.");return
        if name=="Importação de dados":
            b=self.toolbar();self.button(b,"Selecionar arquivos…",self.choose);self.button(b,"Prévia e campos CSV…",self.mapping);self.button(b,"Fuso horário…",self.choose_zone)
            self.info("Selecione uma ou várias fontes locais. Cada arquivo concluído é salvo automaticamente. Se faltar o SHX, o índice será reconstruído na cópia de trabalho.")
            self.info("FIT, SHP, GPKG, CSV, GPX, KML, KMZ, GeoJSON e ZIP.")
        elif name=="Registros GPS":
            b=self.toolbar();self.button(b,"Filtrar…",self.filters);self.button(b,"← Anterior",lambda:self.turn(-1));self.button(b,"Próxima →",lambda:self.turn(1))
            self.query(lambda d:page(d,self.position[-1],**self.filter),self.records)
        elif name=="Mapa geográfico":
            b=self.toolbar();self.button(b,"Extensão total",self.fit);self.button(b,"+",lambda:self.zoom(.5));self.button(b,"−",lambda:self.zoom(2))
            self.button(b,"MBTiles…",self.choose_tiles);self.button(b,"Referências",self.toggle_refs);self.button(b,"Filtrar…",self.filters)
            def fetch(db):
                box=self.box or extent(db,**self.filter)
                from .tiles import render_tiles
                image=render_tiles(*self.basemap,box) if self.basemap else None
                return box,viewport(db,box,self.references,**self.filter),image
            self.query(fetch,self.mapview)
        elif name=="Linha do tempo":
            b=self.toolbar();self.button(b,"Filtrar…",self.filters);self.button(b,"Anterior",lambda:self.turn(-1,True));self.button(b,"Próxima",lambda:self.turn(1,True))
            self.button(b,"Reproduzir / pausar",self.play)
            ttk.Combobox(b,textvariable=self.speed,values=("1","2","4","8"),state="readonly",width=3).pack(side="left")
            self.query(lambda d:timeline(d,self.timekeys[-1],**self.filter),lambda r:self.records(r,True))
        elif name.startswith("Pesquisa"):
            b=self.toolbar()
            combo=ttk.Combobox(b,textvariable=self.case,values=("Amostragem regular","Amostragem com ruído"),state="readonly",width=23)
            combo.pack(side="left");combo.bind("<<ComboboxSelected>>",lambda e:self.show(name))
            self.button(b,"Revisar seleção",self.review_lab);self.button(b,"Exportar revisados",self.export_reviews)
            self.info("Laboratório sintético · Selecione um segmento para estudar a distância entre amostras e o efeito do ruído. Os intervalos sem registros aparecem separados.")
            self.labrows=study(self.case.get())
            cols=("segmento","inicio_registro","fim_registro","duracao_s","distancia_geodesica_m","lacuna_anterior_s") if name.endswith("trajetórias") else ("segmento","observacoes","passo_mediano_m","hipotese","lacuna_anterior_s")
            self.table(cols,self.labrows,self.labdetail)
        elif name=="Referências geográficas":
            b=self.toolbar();self.button(b,"Adicionar camada…",lambda:self.choose(True));self.button(b,"Associar manualmente…",self.associate)
            self.query(lambda d:list(d.execute("SELECT * FROM sources WHERE role='referencia'")),lambda r:self.table(("id","name","identity","options","layers"),r,self.inspect))
        elif name=="Qualidade dos dados":
            b=self.toolbar();self.button(b,"Filtrar…",self.filters)
            self.query(lambda d:{"Qualidade dos registros":quality(d,**self.filter),"Intervalos de amostragem":intervals(d,**self.filter)},self.quality_panel)
        elif name in ("Exportações","Relatórios"):
            b=self.toolbar();self.button(b,"Filtrar…",self.filters)
            for ext in (("pdf","html") if name=="Relatórios" else ("csv","xlsx","gpkg","geojson","kml","kmz","zip")):
                self.button(b,ext.upper(),lambda e=ext:self.product(e))
            self.info("Seleção atual: "+pretty(self.filter or {"período":"integral","fontes":"todas"}))
            self.info("GeoPackage preserva posições em WGS84 e atributos originais em JSON para uso no ArcGIS ou QGIS. Abra a camada registros. Registros sem posição continuam na tabela.")
        elif name=="Auditoria":
            b=self.toolbar();self.button(b,"Conferir ZIP…",self.verify_zip);self.button(b,"Reproduzir ZIP…",self.replay_zip)
            self.query(lambda d:list(d.execute("SELECT * FROM events ORDER BY id DESC LIMIT 500")),lambda r:self.table(("id","utc","action","details"),r,self.inspect))
    def quality_panel(self,obj):
        q=obj["Qualidade dos registros"];t=obj["Intervalos de amostragem"]
        self.info(f"{q['total']:,} registros   ·   {q['sem_ocorrencias']:,} sem ocorrências   ·   {q['com_ocorrencias']:,} com ocorrências")
        from ..model import MESSAGES
        rows=[{"verificação":"Posições válidas","resultado":q["com_posicao"]},
              {"verificação":"Horários em UTC","resultado":q["com_horario"]},
              {"verificação":"Lacunas acima de 300 s","resultado":t["lacunas"]},
              {"verificação":"Intervalo médio (s)","resultado":t["media_s"]},
              {"verificação":"Maior intervalo (s)","resultado":t["maximo_s"]}]
        rows.extend({"verificação":MESSAGES.get(k,k),"resultado":v} for k,v in q["ocorrencias"].items())
        rows.extend({"verificação":"Intervalos · "+k,"resultado":v} for k,v in t["distribuicao"].items())
        for col in ("latitude_min","latitude_max","longitude_min","longitude_max"):
            rows.append({"verificação":col.replace("_"," ").capitalize(),"resultado":q[col]})
        self.table(("verificação","resultado"),rows)
    def sources(self,rows):
        self.info(f"{len(rows)} fontes   ·   {sum(r['count'] for r in rows):,} registros   ·   Banco {self.path.stat().st_size/1048576:.1f} MiB")
        self.table(("id","name","role","count","identity"),rows,self.source_detail)
    def source_detail(self,row):
        self.query(lambda db:dict(db.execute("SELECT * FROM sources WHERE id=?",(row["id"],)).fetchone()),self.inspect)
    def reset(self,path):
        self.path=Path(path);self.basemap=None;self.filter={};self.selected=None;self.box=None;self.position=[0];self.timekeys=[None];self.show("Visão geral")
    def new_project(self):
        if self.busy:return
        p=filedialog.asksaveasfilename(defaultextension=".at3",filetypes=[("Projeto AeroTrace","*.at3")])
        if p:
            def create():
                with database(p,create=True):pass
                return p
            self.task(create,self.reset)
    def open_project(self):
        if self.busy:return
        p=filedialog.askopenfilename(filetypes=[("Projeto AeroTrace 3","*.at3")])
        if p:
            def check():
                with database(p,readonly=True) as db:
                    if db.execute("PRAGMA quick_check").fetchone()[0]!="ok":raise DataError("Projeto inconsistente.")
                return p
            self.task(check,self.reset)
    def demo(self):
        p=filedialog.asksaveasfilename(title="Salvar projeto de demonstração",initialfile="Demonstracao.at3",defaultextension=".at3")
        if p:
            def build():
                with database(p,create=True) as db:
                    for ext in ("csv","fit","shp","gpkg","gpx"):
                        import_file(db,next(EXAMPLES.glob("*."+ext)),cancel=self.cancel,progress=self.progress)
                return p
            self.task(build,self.reset)
    def migration(self):
        from .migrate import migrate
        old=filedialog.askopenfilename(title="Projeto original 2.0",filetypes=[("AeroTrace 2","*.aerotrace")])
        if old:
            dest=filedialog.asksaveasfilename(title="Novo projeto 3.0",defaultextension=".at3")
            if dest:self.task(lambda:(migrate(old,dest),dest)[1],self.reset)
    def choose(self,ref=False):
        if self.busy:return
        if not self.path:
            self.show("Projetos");return
        paths=filedialog.askopenfilenames(filetypes=TYPES)
        if not paths:return
        metadata={}
        if ref:
            for k in ("nome","descricao","fonte","data_atualizacao"):
                value=simpledialog.askstring("Metadados de referência",k.replace("_"," ").capitalize(),parent=self.root)
                if value is None:return
                metadata[k]=value
        def load(db):
            for p in paths:
                opts=dict(self.options.get(str(Path(p).resolve()),{}),fuso=self.zone,tipo="referencia" if ref else "observacoes")
                if metadata:opts["metadados"]=metadata
                import_file(db,p,opts,cancel=self.cancel,progress=self.progress)
        self.query(load,lambda _:self.reset(self.path),True)
    def choose_zone(self):
        val=simpledialog.askstring("Horário sem fuso","Fuso IANA, UTC ou ±HH:MM. Vazio mantém o horário indeterminado.",initialvalue=self.zone)
        if val is not None:
            try:zone(val.strip());self.zone=val.strip();self.show(self.current)
            except ValueError as e:messagebox.showerror("Fuso horário",str(e))
    def mapping(self):
        p=filedialog.askopenfilename(filetypes=[("Tabela CSV","*.csv")])
        if not p:return
        import csv,itertools
        try:
            sep,keys=csv_header(Path(p))
            with open(p,encoding="utf-8-sig",newline="") as f:sample=list(itertools.islice(csv.reader(f,delimiter=sep),5))
        except Exception as e:messagebox.showerror("Prévia",str(e));return
        top=tk.Toplevel(self.root);top.title("Prévia · "+Path(p).name)
        ttk.Label(top,text="\n".join("   |   ".join(row)[:140] for row in sample),padding=12).pack()
        controls={}
        try:defaults=fields(keys,{})
        except DataError:defaults={}
        for k in ("hora","x","y","altitude","velocidade","distancia","id","arquivo","trilha","parte"):
            row=ttk.Frame(top,padding=2);row.pack(fill="x");ttk.Label(row,text=k,width=15).pack(side="left")
            box=ttk.Combobox(row,values=("",*keys),state="readonly");box.set(defaults.get(k) or "");box.pack(side="left");controls[k]=box
        crs=tk.StringVar(value="EPSG:4326");ttk.Label(top,text="Sistema de referência de origem").pack();ttk.Entry(top,textvariable=crs).pack()
        def save():
            self.options[str(Path(p).resolve())]={"campos":{k:x.get() for k,x in controls.items() if x.get()},"crs":crs.get()}
            top.destroy();self.status.set("Associação pronta. Selecione esse CSV na importação.")
        ttk.Button(top,text="Usar na importação",command=save).pack(pady=5)
    def filters(self):
        if self.busy:return
        def display(rows):
            top=tk.Toplevel(self.root);top.title("Seleção de registros");names={"Todas":None,**{f"{r['id']} · {r['name']}":r["id"] for r in rows}}
            vals={}
            for k,label in (("source","Fonte"),("start","Desde UTC, inclusive"),("end","Até UTC, inclusive"),("record","Registro individual (ID)")):
                ttk.Label(top,text=label).pack(anchor="w",padx=12)
                if k=="source":
                    w=ttk.Combobox(top,values=list(names),state="readonly",width=40);w.set(next(key for key,v in names.items() if v==self.filter.get(k)))
                else:
                    w=ttk.Entry(top,width=42);w.insert(0,str(self.filter.get(k,"")))
                w.pack(padx=12,pady=3);vals[k]=w
            def apply():
                try:
                    out={};source=names[vals["source"].get()]
                    if source:out["source"]=source
                    for k in ("start","end"):
                        s=vals[k].get().strip()
                        if not s:continue
                        if len(s)==10:s+="T"+("00:00:00" if k=="start" else "23:59:59.999999")+"Z"
                        _,utc,err=normalize(s,zone("UTC"))
                        if err:raise ValueError("Informe data ISO ou data e hora UTC.")
                        out[k]=utc
                    if out.get("end","z")<out.get("start",""):raise ValueError("Período invertido.")
                    if vals["record"].get():out["record"]=int(vals["record"].get())
                    self.filter=out;self.position=[0];self.timekeys=[None];self.box=None;top.destroy();self.show(self.current)
                except ValueError as e:messagebox.showerror("Filtro",str(e),parent=top)
            ttk.Button(top,text="Aplicar",command=apply).pack(pady=6)
        self.query(lambda db:list(db.execute("SELECT id,name FROM sources")),display)
    def records(self,rows,chrono=False):
        self.rows=rows
        if chrono:
            self.trace=tk.Canvas(self.body,height=104,bg="#e4edeb",highlightthickness=0)
            self.trace.pack(fill="x")
            xy=[(r["lon"],r["lat"]) for r in rows if r["lat"] is not None]
            self.time_coords={}
            if xy:
                xs,ys=zip(*xy);xmin,xmax=min(xs),max(xs);ymin,ymax=min(ys),max(ys)
                for i,r in enumerate(rows):
                    if r["lat"] is None:continue
                    a=15+595*(r["lon"]-xmin)/max(xmax-xmin,1e-10);b=90-75*(r["lat"]-ymin)/max(ymax-ymin,1e-10)
                    self.time_coords[i]=(a,b);self.trace.create_oval(a-2,b-2,a+2,b+2,fill="#226777",outline="")
            self.info("Posições da página · A tabela acompanha o marcador durante a reprodução. O ritmo controla os passos de leitura.")
        self.info(f"{len(rows)} registros nesta página · Duplo clique para inspecionar os atributos.")
        self.table(("id","source","layer","utc","lat","lon","issues"),rows,self.record_detail)
        if chrono and self.running:self.step(0)
    def turn(self,delta,chrono=False):
        stack=self.timekeys if chrono else self.position
        if delta<0 and len(stack)>1:stack.pop()
        elif delta>0 and len(self.rows)==150:
            r=self.rows[-1];stack.append((r["utc"],r["id"]) if chrono else r["id"])
        else:return
        self.show(self.current)
    def play(self):
        self.running=not self.running
        if self.running:self.step(0)
    def step(self,i):
        if not self.running or self.current!="Linha do tempo":return
        if i>=len(self.rows):
            if len(self.rows)==150:
                r=self.rows[-1];self.timekeys.append((r["utc"],r["id"]));self.show(self.current,keep_play=True)
            else:self.running=False
            return
        r=self.rows[i];self.selected=r["id"];self.tree.selection_set(str(i));self.tree.see(str(i))
        self.status.set(f"Reprodução histórica · Registro {r['id']} · {r['utc']}")
        self.trace.delete("cursor")
        if i in self.time_coords:
            a,b=self.time_coords[i];self.trace.create_oval(a-6,b-6,a+6,b+6,outline="#b44027",width=3,tags="cursor")
        if i:
            prev=self.rows[i-1]
            if (r["source"],r["layer"])==(prev["source"],prev["layer"]) and (datetime.fromisoformat(r["utc"])-datetime.fromisoformat(prev["utc"])).total_seconds()>300:
                self.trace.create_text(10,10,text="Lacuna superior a 300 s",anchor="w",fill="#9a4025",tags="cursor")
        self.root.after(800//int(self.speed.get()),lambda:self.step(i+1))
    def inspect(self,row):
        top=tk.Toplevel(self.root);top.title("Inspeção");t=tk.Text(top,wrap="word",width=85,height=30);t.pack(fill="both",expand=True)
        obj=dict(row)
        for k,v in obj.items():
            if isinstance(v,str) and v[:1] in ("[","{"):
                try:obj[k]=json.loads(v)
                except ValueError:pass
        t.insert("1.0",pretty(obj));t.configure(state="disabled")
        return top
    def record_detail(self,r):
        self.selected=r["id"];top=self.inspect(r)
        if r["lat"] is not None:
            def locate():
                x,y=r["lon"],r["lat"];self.box=(x-.001,y-.001,x+.001,y+.001);top.destroy();self.show("Mapa geográfico")
            ttk.Button(top,text="Ver registro no mapa",command=locate).pack()
    def fit(self):
        self.box=None;self.show("Mapa geográfico")
    def zoom(self,factor):
        if not self.box or self.busy:return
        x,y,X,Y=self.box;cx=(x+X)/2;cy=(y+Y)/2;dx=max(1e-8,(X-x)*factor/2);dy=max(1e-8,(Y-y)*factor/2)
        self.box=(cx-dx,cy-dy,cx+dx,cy+dy);self.show("Mapa geográfico")
    def choose_tiles(self):
        from .tiles import inspect_tiles
        from .store import emit
        p=filedialog.askopenfilename(filetypes=[("Mapa raster local","*.mbtiles")])
        if not p:return
        def read_basemap(db):
            meta,signature=inspect_tiles(Path(p))
            with db:emit(db,"Mapa-base local",meta)
            return p,signature,meta["zoom"]
        def done(config):
            self.basemap=config;self.show("Mapa geográfico")
        self.query(read_basemap,done,True)
    def toggle_refs(self):
        self.references=not self.references;self.show("Mapa geográfico")
    def mapview(self,data):
        self.box,points,image=data
        self.info(f"{len(points)} símbolos de {sum(p['quantidade'] for p in points):,} posições na janela · Azul: observações · Laranja: referências · Arraste para navegar.")
        c=tk.Canvas(self.body,bg="#e4edeb",highlightthickness=0);c.pack(fill="both",expand=True)
        x,y,X,Y=self.box
        def paint(e=None):
            c.delete("all");w=max(1,c.winfo_width());h=max(1,c.winfo_height())
            if image is not None:
                from PIL import ImageTk
                c.raster=ImageTk.PhotoImage(image.resize((w,h)));c.create_image(0,0,image=c.raster,anchor="nw")
            for i in range(1,6):
                c.create_line(w*i/6,0,w*i/6,h,fill="#c9d8d5");c.create_line(0,h*i/6,w,h*i/6,fill="#c9d8d5")
            for p in points:
                a=(p["lon"]-x)/(X-x)*w;b=(Y-p["lat"])/(Y-y)*h
                if image is not None:
                    from .tiles import world_y
                    b=(world_y(p["lat"])-world_y(Y))/max(world_y(y)-world_y(Y),1e-14)*h
                color="#bc612c" if p["role"]=="referencia" else "#176777"
                c.create_oval(a-3,b-3,a+3,b+3,fill=color,outline="#173b44" if p["id"]==self.selected else "",tags=("p",str(p["id"])))
        start=[]
        def down(e):start[:]=[e.x,e.y]
        def up(e):
            if not start or self.busy:return
            dx,dy=e.x-start[0],e.y-start[1]
            if abs(dx)+abs(dy)>4:
                dx=-dx*(X-x)/max(1,c.winfo_width());dy=dy*(Y-y)/max(1,c.winfo_height());self.box=(x+dx,y+dy,X+dx,Y+dy);self.show("Mapa geográfico")
            else:
                ids=c.find_overlapping(e.x-4,e.y-4,e.x+4,e.y+4)
                for item in reversed(ids):
                    tags=c.gettags(item)
                    if "p" in tags:
                        rid=int(tags[1]);self.query(lambda d:d.execute("SELECT * FROM records WHERE id=?",(rid,)).fetchone(),self.record_detail);break
        c.bind("<Configure>",paint);c.bind("<ButtonPress-1>",down);c.bind("<ButtonRelease-1>",up)
    def labdetail(self,r):
        top=self.inspect(r);c=tk.Canvas(top,width=450,height=145,bg="#e4edeb");c.pack()
        ps=[p for p in scenario(r["cenario"]) if r["inicio_registro"]<=p[0]<=r["fim_registro"]]
        xs=[p[2] for p in ps];ys=[p[3] for p in ps]
        for x,y in zip(xs,ys):
            a=15+420*(x-min(xs))/max(max(xs)-min(xs),1e-8);b=125-105*(y-min(ys))/max(max(ys)-min(ys),1e-8)
            c.create_oval(a-2,b-2,a+2,b+2,fill="#176777",outline="")
    def review_lab(self):
        sel=self.tree.selection()
        if not sel:return
        r=self.labrows[int(sel[0])]
        note=simpledialog.askstring("Revisão do cenário",f"Segmento {r['segmento']} · Registre classificação e justificativa.")
        if note:self.query(lambda d:review(d,"segmento sintético",encode(r),note),lambda _:self.show(self.current),True)
    def export_reviews(self):
        from ..storage import new_output
        from .lab import reviewed_features
        p=filedialog.asksaveasfilename(defaultextension=".geojson",filetypes=[("Segmentos sintéticos GeoJSON","*.geojson"),("Registros JSONL","*.jsonl")])
        if p:
            def save(db):
                ext=Path(p).suffix.lower()
                if ext not in (".geojson",".jsonl"):raise DataError("Use GeoJSON ou JSONL.")
                with new_output(p,ext) as tmp,tmp.open("w",encoding="utf-8") as f:
                    if ext==".geojson":f.write('{"type":"FeatureCollection","features":[')
                    for i,obj in enumerate(reviewed_features(db)):
                        if ext==".geojson" and i:f.write(",")
                        f.write(encode(obj))
                        if ext==".jsonl":f.write("\n")
                    if ext==".geojson":f.write("]}")
            self.query(save,lambda _:self.status.set("Segmentos, amostras e revisões exportados."))
    def verify_zip(self):
        from verificar import verify
        p=filedialog.askopenfilename(filetypes=[("Pacote auditável","*.zip")])
        if p:self.task(lambda:verify(p)[0],lambda sha:self.inspect({"arquivo":Path(p).name,"SHA-256":sha}))
    def replay_zip(self):
        from verificar import verify
        from ..export import replay
        from .replay import reproduce
        p=filedialog.askopenfilename(filetypes=[("Pacote auditável","*.zip")])
        if not p:return
        def choose(manifest):
            if manifest["esquema"]=="aerotrace.pacote/3":
                folder=filedialog.askdirectory(title="Pasta com as fontes originais do pacote")
                if folder:self.task(lambda:reproduce(p,folder,cancel=self.cancel,progress=self.progress),lambda n:self.status.set(f"{n} registros reproduzidos e conferidos."))
            else:
                source=filedialog.askopenfilename(title="Fonte original correspondente ao pacote",filetypes=TYPES)
                if source:self.task(lambda:replay(source,p),lambda _:self.status.set("Pacote histórico reproduzido e conferido."))
        self.task(lambda:verify(p)[1],choose)
    def associate(self):
        r=simpledialog.askinteger("Associação manual","ID do registro observado",minvalue=1)
        if not r:return
        ref=simpledialog.askinteger("Associação manual","ID do registro na camada de referência",minvalue=1)
        if not ref:return
        note=simpledialog.askstring("Associação manual","Descreva a justificativa e a limitação.")
        if note:
            def save(db):
                for i,role in ((r,"observacoes"),(ref,"referencia")):
                    if not db.execute("SELECT 1 FROM records r JOIN sources s ON r.source=s.id WHERE r.id=? AND s.role=?",(i,role)).fetchone():
                        raise DataError("Identificador incompatível com o tipo de camada.")
                review(db,"associação manual",encode(dict(registro=r,referencia=ref)),note)
            self.query(save,lambda _:self.status.set("Associação registrada na auditoria."),True)
    def product(self,ext):
        p=filedialog.asksaveasfilename(defaultextension="."+ext,filetypes=[(ext.upper(),"*."+ext)])
        if p:
            def done(v):
                self.status.set("Arquivo salvo: "+Path(p).name+(f" · {v} planilha(s)" if ext=="xlsx" else ""))
            self.query(lambda db:export(db,p,**self.filter),done)
    def toggle(self):
        self.dark=not self.dark;self.theme();self.show(self.current)

def launch():
    root=tk.Tk();Desktop(root);root.mainloop()
