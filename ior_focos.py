"""Focos experimentais. Projeção local em metros para Teresina."""
from collections import defaultdict
from datetime import timedelta
import numpy as np
import pandas as pd
from ior_core import coordenadas_validas, INICIO_BASE, FIM_BASE

ESCALA=np.array([111320*np.cos(np.radians(5.09)),110574])
ORIGEM=np.array([-42.80,-5.09])
RAIO=300


def metros(df):
    c=coordenadas_validas(df,'TERESINA')
    return c.index,(c[['longitude','latitude']].to_numpy(float)-ORIGEM)*ESCALA


def centros(base,med,fim,inicio=INICIO_BASE):
    """Primeiro agrupa O.S. até o corte, depois cobre medições isoladas."""
    from hashlib import blake2s
    datas=base.emitido_em.dt.date
    _,p=metros(base[datas.between(inicio,fim)])
    _,historico=metros(base[datas<inicio])
    _,q=metros(med[med.dia.dt.date<=fim])
    saida={}
    for pontos in (p,historico,q):
        if not len(pontos):
            continue
        locais,pesos=np.unique(pontos,axis=0,return_counts=True)
        blocos=defaultdict(list)
        for i,k in enumerate(np.floor(locais/RAIO).astype(int)):
            blocos[tuple(k)].append(i)
        densidade=np.zeros(len(locais),int)
        for (x,y),ids in blocos.items():
            viz=[i for a in range(x-1,x+2) for b in range(y-1,y+2) for i in blocos.get((a,b),())]
            for start in range(0,len(ids),128):
                grupo=ids[start:start+128]
                dist=((locais[grupo,None]-locais[viz])**2).sum(axis=2)
                densidade[grupo]=(dist<=RAIO**2)@pesos[viz]
        livre=np.ones(len(locais),bool)
        def cobrir(v):
            x,y=np.floor(v/RAIO).astype(int)
            viz=[i for a in range(x-1,x+2) for b in range(y-1,y+2) for i in blocos.get((a,b),())]
            if viz:
                livre[viz]&=((locais[viz]-v)**2).sum(axis=1)>RAIO**2
        for v in saida.values():
            cobrir(v)
        for i in np.argsort(-densidade,kind='stable'):
            if livre[i]:
                v=locais[i]
                chave='F'+blake2s(v.astype('<f8').tobytes(),digest_size=6).hexdigest()
                saida[chave]=v
                cobrir(v)
    return saida


def atribuir(df,centros):
    """Cada ponto pertence ao centro mais próximo em até 300 m, sem duplicação."""
    idx,p=metros(df)
    out=pd.Series(index=idx,dtype=object)
    if centros:
        c=np.array(list(centros.values()))
        keys=np.array(list(centros))
        blocos=defaultdict(list)
        for i,(x,y) in enumerate(np.floor(c/RAIO).astype(int)):
            for a in range(x-1,x+2):
                for b in range(y-1,y+2):
                    blocos[a,b].append(i)
        grupos=defaultdict(list)
        for i,k in enumerate(np.floor(p/RAIO).astype(int)):
            grupos[tuple(k)].append(i)
        valores=np.full(len(p),None,dtype=object)
        for k,ids in grupos.items():
            viz=blocos.get(k)
            if viz:
                d=((p[ids,None]-c[viz])**2).sum(axis=2)
                valores[ids]=np.where(d.min(axis=1)<=RAIO**2,keys[viz][d.argmin(axis=1)],None)
        out=pd.Series(valores,index=idx,dtype=object)
    return out.dropna()


def limite(centros,k):
    """Recorta o círculo pelas mediatrizes dos centros próximos."""
    v=centros[k]
    ang=np.linspace(0,2*np.pi,128,endpoint=False)
    pol=RAIO*np.column_stack([np.cos(ang),np.sin(ang)])
    for u in centros.values():
        w=u-v
        if not 0<w@w<(2*RAIO)**2:
            continue
        s=pol@w-(w@w)/2
        pontos=[]
        for i,b in enumerate(pol):
            if (s[i]<=0)!=(s[i-1]<=0):
                pontos.append(b+(pol[i-1]-b)*s[i]/(s[i]-s[i-1]))
            if s[i]<=0:
                pontos.append(b)
        pol=np.array(pontos)
    return ((np.vstack([pol,pol[0]])+v)/ESCALA+ORIGEM).tolist()


def referencia(datas,inicio,fim):
    """Estima o volume esperado pela média de cada dia da semana, incluindo zeros."""
    if fim>=FIM_BASE:
        return []
    atual=pd.date_range(inicio,fim)
    cont=datas.dt.normalize().dt.tz_localize(None).value_counts()
    linhas=[]
    for n in (28,60,90):
        if inicio-timedelta(days=n)<INICIO_BASE:
            continue
        dias=pd.date_range(inicio-timedelta(days=n),periods=n)
        v=cont.reindex(dias,fill_value=0)
        esp=v.groupby(dias.weekday).mean().reindex(atual.weekday).sum()
        linhas.append({'Referência':f'{n} dias','Média diária':round(v.mean(),2),
                       'Mediana diária':float(v.median()),'O.S. esperadas':round(esp,1)})
    return linhas


def classificar(z,confiavel,n):
    # Escala ordinal. Falta de medição não redistribui pesos.
    alta=(z.recorrente & ((z.freq>=.5)|z.emerge|z.cronica)) | (z.emerge & z.cronica)
    atencao=z.emerge | z.cronica | z.baixas.gt(0) | z.delta.gt(0)
    z['nivel']=np.select([alta,atencao],['Alta','Atenção'],default='Observação')
    z['indice']=np.select([alta,atencao],[2,1],default=0)
    z['confianca']=np.where(confiavel,'Parcial','Preliminar')
    z['tendencia']=np.select([z.delta.isna(),z.delta.gt(0),z.delta.lt(0)],
        ['Sem comparação','Mais O.S.','Menos O.S.'],default='Estável')
    z['perfil']=np.select([z.emerge&z.recorrente,z.cronica&z.delta.gt(0),z.cronica,
        z.recorrente&z.os.le(4),z.recorrente,z.emerge,z.recupera,
        (n>=14)&z.dias.ge(3)&z.dias.lt(n*.5)&z.imoveis.ge(3)&z.pausas.ge(2),
        z.delta.gt(0),~confiavel],
        ['Emergente com baixa recorrente','Demanda crônica em alta','Demanda crônica',
         'Baixa com poucas O.S.','Baixa recorrente','Emergente','Redução de O.S.',
         'Demanda intermitente','Demanda em alta','Dados hidráulicos insuficientes'],default='Em observação')
