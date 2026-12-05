"""Consultas limitadas de tela e estatísticas sobre a seleção integral."""
from datetime import datetime
import math
from .store import selection

def quality(db,**filters):
    where,args=selection(**filters)
    cur=db.execute(f"""SELECT count(*) total,count(utc) com_horario,count(lat) com_posicao,
        count(CASE WHEN lat IS NOT NULL AND utc IS NOT NULL THEN 1 END) com_posicao_e_utc,
        count(CASE WHEN issues='' THEN 1 END) sem_ocorrencias,min(utc) primeiro_utc,max(utc) ultimo_utc,
        min(lat) latitude_min,max(lat) latitude_max,min(lon) longitude_min,max(lon) longitude_max
        FROM records r WHERE {where}""",args)
    result=dict(cur.fetchone())
    codes={}
    for issues,count in db.execute(f"SELECT issues,count(*) FROM records r WHERE {where} AND issues<>'' GROUP BY issues",args):
        for issue in issues.split("|"):
            codes[issue]=codes.get(issue,0)+count
    return {**result,"com_ocorrencias":result["total"]-result["sem_ocorrencias"],"ocorrencias":codes}

def intervals(db,threshold=300,**filters):
    where,args=selection(**filters)
    previous=None
    buckets=[0]*5
    largest=count=gaps=elapsed=0
    for source,layer,utc in db.execute(f"SELECT source,layer,utc FROM records r WHERE {where} AND utc IS NOT NULL ORDER BY source,layer,utc,id",args):
        dt=datetime.fromisoformat(utc)
        if previous and previous[:2]==(source,layer):
            delta=(dt-previous[2]).total_seconds()
            largest=max(delta,largest);elapsed+=delta;count+=1
            buckets[0 if delta==0 else 1 if delta<=1 else 2 if delta<=10 else 3 if delta<=60 else 4]+=1
            gaps+=delta>threshold
        previous=(source,layer,dt)
    return dict(intervalos=count,media_s=elapsed/count if count else None,maximo_s=largest if count else None,
                lacunas=gaps,limiar_s=threshold,distribuicao=dict(zip(("0 s","até 1 s","1–10 s","10–60 s","acima de 60 s"),buckets)))

def extent(db,**filters):
    q=quality_extent(db,**filters)
    if q[0] is None:
        return (-1,-1,1,1)
    x,y,X,Y=q
    dx=max((X-x)*.08,.0001);dy=max((Y-y)*.08,.0001)
    return x-dx,y-dy,X+dx,Y+dy

def quality_extent(db,**filters):
    where,args=selection(**filters)
    return tuple(db.execute(f"SELECT min(lon),min(lat),max(lon),max(lat) FROM records r WHERE {where}",args).fetchone())

def viewport(db,box,show_refs=True,**filters):
    x,y,X,Y=box
    where,args=selection(**filters)
    role="" if show_refs else " AND s.role='observacoes'"
    # Um representante observado por célula e categoria. A contagem abrange a janela inteira.
    sql=f"""SELECT min(r.id) id,r.lon,r.lat,s.role,count(*) quantidade FROM spatial b
       JOIN records r ON r.id=b.id JOIN sources s ON s.id=r.source
       WHERE b.maxx>=? AND b.minx<=? AND b.maxy>=? AND b.miny<=?
       AND r.lon BETWEEN ? AND ? AND r.lat BETWEEN ? AND ? AND {where}{role}
       GROUP BY CAST((r.lon-?)/? AS INTEGER),CAST((r.lat-?)/? AS INTEGER),s.role ORDER BY id"""
    return list(db.execute(sql,(x,X,y,Y,x,X,y,Y,*args,x,max((X-x)/60,1e-14),y,max((Y-y)/36,1e-14))))

def timeline(db,after=None,limit=150,**filters):
    where,args=selection(**filters)
    seek=""
    if after:
        seek=" AND (utc,id)>(?,?)";args.extend(after)
    return list(db.execute(f"SELECT r.* FROM records r WHERE {where} AND utc IS NOT NULL{seek} ORDER BY utc,id LIMIT ?",(*args,limit)))
