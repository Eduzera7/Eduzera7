"""Laboratório reprodutível, com observações artificiais geradas pelo próprio módulo."""
from datetime import datetime,timedelta,timezone
from statistics import median
from pyproj import Geod
GEOD=Geod(ellps="WGS84")
METHOD="laboratorio/3.0"
def scenario(name):
    if name not in ("Amostragem regular","Amostragem com ruído"):
        raise ValueError("Selecione um cenário de laboratório.")
    epoch=datetime(2001,1,1,23,59,tzinfo=timezone.utc)
    points=[]
    for i in range(90):
        segment=i//30
        delta=i%30
        t=epoch+timedelta(seconds=i*4+(90 if segment>=1 else 0)+(90 if segment>=2 else 0))
        noise=((i*19)%7-3)*(.000005 if name.endswith("ruído") else 0)
        x=.002+segment*.001+(delta*.000018 if segment!=1 else 0)+noise
        y=.004+noise
        points.append((i+1,t,x,y))
    return points

def study(name):
    parts=[]
    for p in scenario(name):
        if not parts or (p[1]-parts[-1][-1][1]).total_seconds()>30:
            parts.append([])
        parts[-1].append(p)
    results=[]
    for i,part in enumerate(parts,1):
        distances=[GEOD.inv(a[2],a[3],b[2],b[3])[2] for a,b in zip(part,part[1:])]
        duration=(part[-1][1]-part[0][1]).total_seconds()
        results.append(dict(cenario=name,metodo=METHOD,segmento=i,inicio_registro=part[0][0],fim_registro=part[-1][0],
           primeiro_utc=part[0][1].isoformat(),ultimo_utc=part[-1][1].isoformat(),observacoes=len(part),
           duracao_s=duration,distancia_geodesica_m=round(sum(distances),3),passo_mediano_m=round(median(distances),3),
           hipotese="Baixa variação entre amostras" if median(distances)<1 else "Deslocamento entre amostras",
           lacuna_anterior_s=None if i==1 else (part[0][1]-parts[i-2][-1][1]).total_seconds()))
    return results
