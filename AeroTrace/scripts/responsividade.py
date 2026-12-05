"""Mede atendimento do laço Tk durante uma importação real, com dados artificiais."""
import argparse
from datetime import datetime,timedelta,timezone
import json
from pathlib import Path
import tempfile
import time
import tkinter as tk
from unittest.mock import patch
from aerotrace.v3.desktop import Desktop
from aerotrace.v3.store import database

def run(n,output):
    with tempfile.TemporaryDirectory() as tmp:
        folder=Path(tmp);p=folder/"trabalho.at3";source=folder/"serie.csv"
        epoch=datetime(2001,1,1,tzinfo=timezone.utc)
        with source.open("w",encoding="utf-8") as f:
            f.write("instante,latitude,longitude,id_pt\n")
            for i in range(n):
                f.write(f"{(epoch+timedelta(seconds=i)).isoformat()},{(i%151)/10000},{(i%109)/10000},{i}\n")
        with database(p,create=True):pass
        root=tk.Tk();ui=Desktop(root,p);observed=[];errors=[]
        root.report_callback_exception=lambda t,v,tb:errors.append(str(v))
        def tick():
            observed.append(time.perf_counter());root.after(50,tick)
        try:
            while ui.busy:root.update();time.sleep(.005)
            root.after(0,tick);start=time.perf_counter()
            with patch("tkinter.filedialog.askopenfilenames",return_value=[str(source)]),patch("tkinter.messagebox.showerror",side_effect=lambda t,m,**kw:errors.append(m)):
                ui.choose()
                while ui.busy:root.update();time.sleep(.005)
            if errors:raise RuntimeError(errors)
            with database(p,readonly=True) as db:assert db.execute("SELECT sum(count) FROM sources").fetchone()[0]==n
            intervals=sorted(1000*(b-a) for a,b in zip(observed,observed[1:]))
            if len(intervals)<4:raise RuntimeError("Não houve observações suficientes do laço da interface.")
            output.write_text(json.dumps(dict(registros=n,duracao_s=round(time.perf_counter()-start,3),
                chamadas=len(observed),periodo_solicitado_ms=50,intervalo_mediano_ms=round(intervals[len(intervals)//2],2),
                intervalo_p95_ms=round(intervals[int(len(intervals)*.95)],2),maior_intervalo_ms=round(max(intervals),2)),indent=2),encoding="utf-8")
        finally:root.destroy()
if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("n",type=int);p.add_argument("saida",type=Path);a=p.parse_args();run(a.n,a.saida)
