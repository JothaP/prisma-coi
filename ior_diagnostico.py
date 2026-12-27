"""Triagem experimental da IOR. Pressões em mca, horários locais."""
from itertools import combinations
from ior_parecer import quantidade
import numpy as np
import pandas as pd
from ior_core import normalizar, numero


def distribuir(candidatos, cadastro, centro, cidade):
    if centro is None or cadastro is None:
        return []
    pos={}
    for _,r in cadastro.iterrows():
        if normalizar(r.MUNICIPIO)!=normalizar(cidade):
            continue
        x,y=numero(r.LONGITUDE),numero(r.LATITUDE)
        if x is None or y is None:
            continue
        chave=normalizar(r.IDENTIFICACAO_ATIVO)
        pos.setdefault(chave,[]).append(np.array([(x-centro.longitude.iloc[0])*110900,(y-centro.latitude.iloc[0])*110574]))
    opcoes=[]
    for c in candidatos:
        k=normalizar(c['Identificação'])
        if k and len(pos.get(k,[]))==1 and c['Distância mínima (m)']<=1000:
            opcoes.append((c,pos[k][0]))
    escolhidos=[]
    while opcoes and len(escolhidos)<3:
        def valor(item):
            v=item[1]
            distancia=np.linalg.norm(v)
            angulo=min((1-np.dot(v,w)/max(1,distancia*np.linalg.norm(w)) for _,w in escolhidos),default=0)
            return 300*angulo-distancia
        melhor=opcoes.pop(max(range(len(opcoes)),key=lambda i:valor(opcoes[i])))
        if all(np.linalg.norm(melhor[1]-w)>1 for _,w in escolhidos):
            escolhidos.append(melhor)
    return [c for c,_ in escolhidos]


def evolucao(antes,agora):
    def resumir(d):
        return [len(d),d.mat.nunique(),d.dia.dt.normalize().nunique(),d.mca.mean(),
                100*d.mca.lt(10).mean(),d.loc[d.mca<10,'mat'].nunique()]
    tabela=pd.DataFrame({'Anterior':resumir(antes),'Atual':resumir(agora)},
        index=['Aferições','Imóveis','Dias medidos','Média (mca)','Baixa (%)','Imóveis com baixa'])
    grupos=[]
    for d in (antes,agora):
        # Datas sem hora conhecida não fornecem comparabilidade horária.
        h=d[d.mat.notna() & d.dia.ne(d.dia.dt.normalize())]
        grupos.append(h.groupby(['mat',h.dia.dt.hour//2]).mca.mean())
    pares=pd.concat(grupos,axis=1,keys=['a','b']).dropna()
    qtd=pares.index.get_level_values(0).nunique()
    delta=None
    if qtd>=3 and (tabela.loc['Aferições']>=5).all() and (tabela.loc['Dias medidos']>=2).all():
        delta=(pares.b-pares.a).groupby(level=0).mean().mean()
    return tabela.round(1),qtd,delta


def analisar(series):
    janelas={}
    resumo=[]
    for nome,d in series.items():
        s=d.groupby('data').pressao.median().sort_index()
        s=s[np.isfinite(s)&s.ge(0)]
        if s.empty:
            continue
        minutos=s.index.to_series().diff().dt.total_seconds()/60
        validos=minutos.where(minutos.le(30),0)
        baixo=s.lt(10)
        anterior=baixo.shift(fill_value=False)
        duracao=validos.where(anterior,0)
        blocos=(~anterior | validos.eq(0)).cumsum()
        recuperacao=duracao.groupby(blocos).cumsum()[anterior & ~baixo & validos.gt(0)]
        resumo.append({'Logger':nome,'Min monitorados':round(validos.sum(),1),
            'Min em baixa':round(duracao.sum(),1),'Tempo em baixa (%)':round(100*duracao.sum()/validos.sum(),1) if validos.sum() else None,
            'Retorno mediano (min)':round(recuperacao.median(),1) if len(recuperacao) else None})
        janelas[nome]=s.groupby(s.index.floor('5min')).median()
    if not janelas:
        return resumo,{},None
    t=pd.DataFrame(janelas)
    b=t.lt(10)
    comuns=t.count(axis=1)>=2
    juntos=b.sum(axis=1)>=2
    contraste=b.any(axis=1)&t.ge(10).any(axis=1)&(t.max(axis=1)-t.min(axis=1)).ge(5)
    def dias(mask):
        return t.index[mask].normalize().nunique()
    pares=[]
    for x,y in combinations(t.columns,2):
        par=t[[x,y]].dropna()
        if par.empty:
            continue
        coincidem=par.lt(10).all(axis=1)
        dif=(par[x]-par[y]).abs()
        opostos=par.lt(10).any(axis=1)&par.ge(10).any(axis=1)&dif.ge(5)
        pares.append({'Par':f'{x} / {y}','Janelas':len(par),'Ambos em baixa':int(coincidem.sum()),
                      'Diferença mediana (mca)':round(dif.median(),1),'Contrastes':int(opostos.sum()),
                      'Dias de contraste':par.index[opostos].normalize().nunique()})
    info={'pares':pares,'comparaveis':int(comuns.sum()),'juntas':int(juntos.sum()),'dias':dias(juntos),
        'contraste':int(contraste.sum()),'dias_contraste':dias(contraste),
        'baixas':int(b.any(axis=1).sum()),'datas':set(t.index[juntos].date),
        'amplitude':(t.max(axis=1)-t.min(axis=1))[comuns].median()}
    freq=pd.Series(b.any(axis=1).to_numpy(),index=t.index)
    contagem=freq[freq].groupby(lambda ts:ts.hour).apply(lambda g:g.index.normalize().nunique())
    hora=int(contagem.idxmax()) if len(contagem) and contagem.max()>=3 else None
    return resumo,info,hora


def diagnosticar(campo,os,prev,coincidentes,info,hora,delta,individual,emerge,pico):
    baixa=campo[campo.mca<10]
    ampla=len(campo)>=5 and campo.mat.nunique()>=3 and campo.dia.dt.date.nunique()>=2
    recorrente=ampla and baixa.mat.nunique()>=3 and baixa.dia.dt.date.nunique()>=2
    comuns=len(set(baixa.dia.dt.date)&info.get('datas',set()))
    conjunta=info.get('dias',0)>=2
    contraste=any(p['Dias de contraste']>=2 for p in info.get('pares',[]))
    alta=prev is not None and os>prev
    divergencias=[]
    if ampla and not len(baixa) and (alta or conjunta):
        divergencias.append('A amostra de campo não apresentou baixa. Confira os horários e os locais medidos.')
    if recorrente and delta is not None and delta>=2:
        divergencias.append('A média pareada melhorou, mas a baixa ainda se repete em campo.')
    if recorrente and info and not info['baixas']:
        divergencias.append('Os loggers não registraram baixa. Verifique se cobrem os locais e horários das aferições.')
    if alta and delta is not None and delta>=2:
        divergencias.append('Apesar do aumento de O.S., a pressão subiu nos pontos comparáveis.')
    achados=[]
    def add(p,titulo,base,acao):
        achados.append((p,titulo,base,acao))
    if recorrente or conjunta:
        add(3 if recorrente and comuns>=2 and not divergencias and not contraste else 2 if not divergencias else 1,
            'Possível deficiência de carga recorrente',
            f'{quantidade(baixa.mat.nunique(),"imóvel","imóveis")} com baixa · {quantidade(info.get("dias",0))} com baixa conjunta nos loggers.',
            'Compare os pontos de campo com sensores do mesmo setor hidráulico nos horários de baixa.')
    if recorrente and os<=4:
        add(1 if divergencias else 2,'Baixa recorrente com poucas reclamações',f'{os} O.S. no recorte e baixa em {baixa.mat.nunique()} imóveis.',
            'Amplie a amostra de campo antes de descartar deficiência na área.')
    if contraste:
        add(2,'Possível transição de pressão',f'{info["contraste"]} janelas de cinco minutos com diferença de pelo menos 5 mca. Um ponto ficou abaixo de 10 mca e outro atingiu ou superou esse valor.',
            'Confira cotas, conexão hidráulica e medições simultâneas antes de investigar restrições.')
    if delta is not None and alta and delta<=-2:
        add(2,'Indícios de deterioração',f'{delta:+.1f} mca nos pontos comparáveis e aumento de O.S.','Repita as aferições nos mesmos imóveis e horários.')
    if delta is not None and prev is not None and os<prev and delta>=2:
        add(1 if recorrente or conjunta else 2,'Indícios de melhora',f'{delta:+.1f} mca nos pontos comparáveis e queda de O.S.','Verifique se a melhora se mantém antes de encerrar o acompanhamento.')
    if hora is not None:
        add(2,'Baixa recorrente por horário',f'Leituras abaixo de 10 mca entre {hora:02d}h e {hora+1:02d}h em pelo menos três dias.','Compare a pressão nessa faixa com outros horários e confira a cobertura.')
    if os>=5 and coincidentes*2>=os:
        add(1,'Possível influência de intervenções',f'{coincidentes} de {os} O.S. em janelas de intervenção ou normalização.','Verifique ativos, prazos e vínculo territorial antes de atribuir causa.')
    if individual:
        add(1,'Demanda concentrada em uma matrícula',f'{os} O.S. no mesmo imóvel.','Compare a pressão do imóvel e dos vizinhos.')
    if not (recorrente or conjunta) and (len(baixa) or info.get('baixas')):
        add(1,'Baixa pressão observada','Sem evidência suficiente de recorrência coletiva.','Repita as medições em imóveis próximos em dias distintos.')
    if emerge or alta:
        add(1,'Concentração emergente' if emerge else 'Aumento das reclamações','Demanda acima da referência.','Confira intervenções e meça a pressão no foco das reclamações.')
    if pico:
        add(1,'Faixa recorrente de abertura de O.S.',pico,'Compare medições nessa faixa com outros horários.')
    if prev is not None and os<prev:
        add(1,'Redução das reclamações','O volume caiu no período.','Confirme se a pressão se recuperou em campo.')
    if not achados:
        add(0,'Dados insuficientes para indicar uma causa','Sem padrão conclusivo.','Confira a cobertura das medições.')
    return sorted(achados,key=lambda a:-a[0])[:3],divergencias
