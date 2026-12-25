"""Indicadores da ficha regional. Datas locais e intervalos semiabertos."""
import pandas as pd
import numpy as np
from ior_core import normalizar, datas_periodo, FIM_BASE


def campo(valores,cidade):
    aliases={'DATA':'dia','MUNICIPIO':'cidade','BAIRRO':'bairro','LATITUDE':'latitude','LAT':'latitude',
             'LONGITUDE':'longitude','LON':'longitude','LONG':'longitude','PRESSAO MCA':'mca',
             'MCA':'mca','PRESSAO':'mca','MATRICULA':'mat','MAT':'mat'}
    if not valores:
        raise ValueError('Cabeçalho ausente')
    pos={aliases[normalizar(c)]:i for i,c in enumerate(valores[0]) if normalizar(c) in aliases}
    if not {'dia','mca','bairro','cidade'}<=set(pos):
        raise ValueError('Colunas do M1 incompatíveis')
    nomes=['dia','cidade','bairro','latitude','longitude','mca','mat']
    d=pd.DataFrame([[row[pos[c]] if c in pos and pos[c]<len(row) else '' for c in nomes] for row in valores[1:]],columns=nomes)
    d=d[d.cidade.map(normalizar).replace('','TERESINA').eq(normalizar(cidade))].copy()
    d['bairro']=d.bairro.map(normalizar)
    d['mat']=d.mat.fillna('').astype(str).str.strip().replace('',None)
    raw=d.dia.astype(str).str.strip()
    iso=raw.str.match(r'^\d{4}[-/]')
    d['dia']=pd.to_datetime(raw.where(~iso),format='mixed',dayfirst=True,errors='coerce').fillna(
        pd.to_datetime(raw.where(iso),format='mixed',yearfirst=True,errors='coerce'))
    for c in ['latitude','longitude','mca']:
        d[c]=pd.to_numeric(d[c].astype(str).str.replace(',','.',regex=False).str.strip(),errors='coerce')
    valid=d.dia.notna() & d.mca.ge(0) & np.isfinite(d.mca)
    return d.loc[valid].reset_index(drop=True),int((~valid).sum())


def mensal(r,m,e,inicio,fim):
    linhas=[]
    for mes in pd.period_range(inicio,fim,freq='M'):
        a=max(inicio,mes.start_time.date())
        b=min(fim,mes.end_time.date())
        parcial=a.day!=1 or b!=mes.end_time.date() or b==FIM_BASE
        t=r.emitido_em.dt.date.between(a,b)
        v=m.loc[m.dia.dt.date.between(a,b),'mca']
        qtd=int(e.inicio.dt.date.between(a,b).sum()) if e is not None else None
        linhas.append([mes.strftime('%m/%Y')+(' *' if parcial else ''),int(t.sum()),qtd,len(v),v.mean(),parcial])
    out=pd.DataFrame(linhas,columns=['Mês','O.S.','Eventos','Aferições','Média (mca)','parcial'])
    out['Média (mca)']=out['Média (mca)'].round(2)
    ant=out['O.S.'].shift()
    out['Variação O.S.']=(100*(out['O.S.']/ant-1)).where((ant>0)&~out.parcial&~out.parcial.shift(fill_value=True)).map(lambda x:'—' if pd.isna(x) else f'{x:+.1f}%')
    return out.drop(columns='parcial')


def avaliar(ev,r,inicio,fim,universo):
    # Considere somente comparações com área, horário e cobertura verificáveis.
    a,b=datas_periodo(inicio,fim)
    if fim==FIM_BASE:
        b=min(b,b-pd.Timedelta(days=1))
    janela=pd.Timedelta(hours=3)
    grupo=r.bairro.map(normalizar)
    tempos=r.emitido_em
    detalhes=[]
    todos=list(universo.itertuples())
    for v in ev.itertuples():
        areas=v.bairros_reconhecidos
        inicio_pre=v.inicio-janela
        fim_pos=v.ate+janela
        antes=durante=norm=depois=None
        motivo=''
        ids=set()
        if not areas:
            motivo='Área não reconhecida'
        elif pd.isna(v.fim):
            motivo='Término ausente ou inválido'
        else:
            t=tempos[grupo.isin(areas)]
            ids=set(t[t.between(v.inicio,v.fim)].index)
            durante=len(ids)
            if inicio_pre>=a:
                antes=int(((t>=inicio_pre)&(t<v.inicio)).sum())
            if pd.isna(v.ate):
                motivo='Prazo ausente ou ambíguo'
            else:
                if v.ate<b and v.fim>=a:
                    norm=int(((t>v.fim)&(t<=v.ate)).sum())
                if fim_pos<=b and v.ate>=a:
                    depois=int(((t>v.ate)&(t<=fim_pos)).sum())
                if antes is None or depois is None:
                    motivo='Janela incompleta'
                elif any(u.id!=v.id and (not u.bairros_reconhecidos or areas & u.bairros_reconhecidos)
                         and u.inicio<fim_pos and (u.ate if pd.notna(u.ate) else (u.fim+pd.Timedelta(days=1) if pd.notna(u.fim) else u.inicio+pd.Timedelta(days=1)))>=inicio_pre for u in todos):
                    motivo='Possível sobreposição'
                elif antes+depois<3:
                    motivo='Menos de 3 O.S. nas janelas'
        perfil='Inconclusiva' if motivo else ('Redução' if depois<antes else 'Aumento' if depois>antes else 'Estável')
        detalhes.append([v.id,antes,durante,norm,depois,perfil,motivo,ids])
    return pd.DataFrame(detalhes,columns=['id','Antes','Durante','Normalização','Depois','Comportamento','Ressalva','ids']).set_index('id')


def agrupado(d,col):
    linhas=[]
    for nome,g in d.groupby(col):
        horas=g.horas.sum(min_count=1)
        ids=set().union(*g.ids)
        linhas.append([nome,len(g),horas,len(ids) if g.Durante.notna().any() else None,g.inicio.max()])
    return pd.DataFrame(linhas,columns=[col,'Eventos','Horas','O.S. distintas','Último']).sort_values(['Eventos','Último'],ascending=False)
