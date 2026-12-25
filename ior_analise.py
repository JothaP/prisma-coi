from pathlib import Path
import pandas as pd
import numpy as np
from ior_core import normalizar, FUSO, coordenadas_validas


def janelas(e):
    prazos = pd.read_csv(Path(__file__).parent/'dados/ior_prazos.csv', dtype={'id':str}).set_index('id').minutos
    e = e.loc[~e.cancelado].copy()
    e['fim'] = e.fim.where(e.fim >= e.inicio)
    e['ate'] = e.fim + pd.to_timedelta(e.id.map(prazos), unit='m')
    return e


def associar(r, eventos, individual=False):
    # Cada O.S. entra uma vez. Intervalos confirmados têm precedência.
    classe = np.zeros(len(r), dtype=int)
    contagens = []
    grupos = r.bairro.map(normalizar).groupby(r.bairro.map(normalizar)).indices
    t = r.emitido_em
    for ev in eventos.itertuples():
        area = ev.bairros_reconhecidos
        fim = ev.fim
        limite = ev.ate if pd.notna(ev.ate) else fim
        if not area or pd.isna(fim):
            inc = (t >= ev.inicio) & ((t <= limite) if pd.notna(limite) else (t.dt.date == ev.inicio.date()))
            if area:
                inc &= r.bairro.isin(area)
            classe[inc & (classe == 0)] = 1
            contagens.append(None)
            continue
        pos = [grupos[b] for b in area if b in grupos]
        idx = np.concatenate(pos) if pos else np.array([],dtype=int)
        tempos = t.iloc[idx]
        durante = tempos.between(ev.inicio, fim).to_numpy()
        classe[idx[durante]] = 3
        contagens.append(int(durante.sum()))
        if pd.notna(ev.ate):
            norm = idx[((tempos > fim) & (tempos <= ev.ate)).to_numpy()]
            classe[norm] = np.maximum(classe[norm], 2)
        else:
            inc = idx[((tempos > fim) & (tempos.dt.date == fim.date())).to_numpy()]
            classe[inc] = np.maximum(classe[inc], 1)
    if individual:
        return classe
    return np.bincount(classe, minlength=4), pd.Series(contagens,index=eventos.index,dtype='Int64')


def serie(r, inicio, fim):
    dias = pd.date_range(inicio,fim)
    return r.groupby(r.emitido_em.dt.tz_localize(None).dt.normalize()).size().reindex(dias,fill_value=0)


def medicoes(valores,cidade,bairro,inicio,fim,territorial=False):
    df = pd.DataFrame([list(row[:9])+['']*(9-len(row[:9])) for row in valores[1:]],
                      columns=['id','dia','cidade','bairro','latitude','longitude','mca','obs','mat'])
    df = df[df.cidade.map(normalizar).eq(normalizar(cidade))]
    if bairro:
        df = df[df.bairro.map(normalizar).eq(normalizar(bairro))]
    df = df.copy()
    df['dia'] = pd.to_datetime(df.dia,format='mixed',dayfirst=True,errors='coerce')
    for c in ['latitude','longitude','mca']:
        df[c] = pd.to_numeric(df[c].astype(str).str.replace(',','.',regex=False),errors='coerce')
    df = df[df.dia.dt.date.between(inicio,fim) & df.mca.notna()]
    if territorial:
        return df.loc[coordenadas_validas(df,cidade).index,['latitude','longitude','dia','mca','bairro','mat']]
    return df.loc[coordenadas_validas(df,cidade).index,['latitude','longitude','dia','mca']]
