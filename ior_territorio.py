"""Triagem espacial da IOR. Grade fixa para comparar áreas idênticas entre períodos."""
import numpy as np
import pandas as pd
from datetime import timedelta
from ior_core import coordenadas_validas, normalizar, INICIO_BASE, FIM_BASE, filtrar_eventos
from ior_analise import associar, janelas

X=111320*np.cos(np.radians(5.09))
Y=110574


def celulas(df):
    p=coordenadas_validas(df,'TERESINA')
    ix=np.floor((p.longitude+42.80)*X/400).astype(int)
    iy=np.floor((p.latitude+5.09)*Y/400).astype(int)
    return ix.astype(str)+'/'+iy.astype(str)


def ponto(k):
    x,y=map(int,k.split('/'))
    return -42.80+(x+.5)*400/X,-5.09+(y+.5)*400/Y


def contar(df):
    return df.groupby('zona').size()


def calcular(base,med,eventos,inicio,fim,focos=None):
    from ior_focos import atribuir,classificar
    localizar=celulas if focos is None else lambda df:atribuir(df,focos)
    b=base.copy()
    b['zona']=localizar(b)
    b['dia']=b.emitido_em.dt.date
    b=b.dropna(subset=['zona'])
    b['matricula']=b.matricula.replace('',None)
    r=b[b.dia.between(inicio,fim)].copy()
    n=(fim-inicio).days+1
    antes=inicio-timedelta(days=n)
    anterior=b[b.dia.between(antes,inicio-timedelta(days=1))]
    ok=antes>=INICIO_BASE and fim<FIM_BASE
    fim7=min(fim,FIM_BASE-timedelta(days=1))
    atual=b[b.dia.between(fim7-timedelta(days=6),fim7)]
    hist=b[b.dia.between(fim7-timedelta(days=34),fim7-timedelta(days=7))]
    m=med.copy()
    m['zona']=localizar(m)
    m=m.dropna(subset=['zona'])
    m['data']=m.dia.dt.date
    m['mat']=m.mat.fillna('').astype(str).str.strip().replace('',None)
    m=m[m.mca>=0]
    baixa=m[m.mca<10]
    qual=r.groupby('zona').matricula.nunique()
    ids=qual[qual>=3].index.union(contar(baixa).index)
    if ok:
        ids=ids.union(contar(anterior).loc[lambda a:a>=5].index)
    janela=n>=7 and inicio<=fim7-timedelta(days=6) and fim7-timedelta(days=34)>=INICIO_BASE
    if janela:
        ids=ids.union(contar(hist).loc[lambda h:h>=20].index)
    z=pd.DataFrame(index=ids)
    if not len(z):
        return z
    def add(nome,conta):
        z[nome]=conta.reindex(ids,fill_value=0).astype(int)
    add('os',contar(r))
    add('dias',r.groupby('zona').dia.nunique())
    add('imoveis',qual)
    add('ant',contar(anterior))
    add('recentes',contar(atual))
    add('referencia',contar(hist))
    add('d7',atual.groupby('zona').dia.nunique())
    add('m7',atual.groupby('zona').matricula.nunique())
    add('leituras',contar(m))
    add('baixas',contar(baixa))
    add('dmed',m.groupby('zona').data.nunique())
    add('dbaixa',baixa.groupby('zona').data.nunique())
    add('imbaixo',baixa.groupby('zona').mat.nunique())
    add('zeros',contar(m[m.mca==0]))
    z['mediana']=m.groupby('zona').mca.median()
    repet=r.groupby(['zona','matricula']).dia.nunique()
    add('repetidas',(repet>1).groupby(level=0).sum())
    if eventos is not None:
        janela_ev=janelas(filtrar_eventos(eventos,inicio-timedelta(days=1),fim,'TERESINA',None,base.bairro.unique()))
        add('sem',contar(r[associar(r,janela_ev,individual=True)==0]))
    else:
        z['sem']=np.nan
    z['delta']=z.os-z.ant if ok else np.nan
    z['media7']=z.referencia/4 if janela else np.nan
    z['emerge']=janela & (z.recentes>=5)&(z.m7>=3)&(z.d7>=2)&(z.recentes>=2*z.media7)&(z.recentes>=z.media7+3)
    # Comparar uma semana inteira com a expectativa pelo dia da semana.
    desvios=[]
    for janela_ref in (28,60,90):
        primeiro=fim7-timedelta(days=6+janela_ref)
        if not janela or primeiro<INICIO_BASE:
            continue
        ref=b[b.dia.between(primeiro,fim7-timedelta(days=7))]
        dias=pd.date_range(primeiro,periods=janela_ref).weekday.value_counts()
        previsto=ref.assign(peso=1/pd.to_datetime(ref.dia).dt.weekday.map(dias)).groupby('zona').peso.sum().reindex(ids,fill_value=0)
        desvios.append((z.recentes>=previsto*2)&(z.recentes>=previsto+3))
    z['atipica']=z.emerge & (sum(desvios)>=2)
    z['cronica']=(n>=28)&(z.dias>=n*.5)&(z.imoveis>=3)
    z['recupera']=ok & (z.ant>=5)&(z.os<=z.ant*.6)&(z.delta<=-3)
    z['freq']=z.baixas/z.leituras.replace(0,np.nan)
    confiavel=(z.leituras>=5)&(z.dmed>=2)&(m.groupby('zona').mat.nunique().reindex(ids,fill_value=0)>=3)
    z['recorrente']=confiavel & (z.dbaixa>=2)&(z.imbaixo>=3)
    dias_os=r[['zona','dia']].drop_duplicates().sort_values('dia')
    gaps=pd.to_datetime(dias_os.dia).groupby(dias_os.zona).diff().dt.days
    add('pausas',contar(dias_os[gaps>=3]))
    classificar(z,confiavel,n)
    z.loc[z.atipica & ~z.recorrente & ~z.cronica,'perfil']='Alta fora do padrão histórico'
    from ior_parecer import nomes_setores
    z['nome']=nomes_setores(r,m,ids)
    return z
