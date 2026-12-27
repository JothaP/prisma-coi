"""Comunicação do diagnóstico experimental, sem gravação de solicitações."""
import pandas as pd
from ior_core import normalizar


def quantidade(n, singular='dia', plural='dias'):
    return f'{n} {singular if n==1 else plural}'


def participacao(os, campo):
    def nomes(d):
        return d.bairro.map(normalizar).replace('', 'SEM BAIRRO')
    a=nomes(os).value_counts()
    m=nomes(campo).value_counts()
    b=nomes(campo[campo.mca<10]).value_counts()
    t=pd.concat([a,m,b],axis=1,keys=['O.S.','Aferições','Abaixo de 10 mca']).fillna(0).astype(int)
    t=t.sort_index().sort_values(['O.S.','Aferições'],ascending=False,kind='stable')
    t.insert(1,'Participação',t['O.S.'].map(lambda x:f'{x/len(os):.0%}' if len(os) else '—'))
    return t.rename_axis('Bairro')


def nomes_setores(r,m,indice):
    def lider(df):
        if df.empty:
            return pd.Series(dtype=object)
        d=df[['zona','bairro']].copy()
        d['bairro']=d.bairro.map(normalizar).replace('','SEM BAIRRO')
        cont=d.groupby(['zona','bairro']).size().rename('q').reset_index()
        top=cont[cont.q.eq(cont.groupby('zona').q.transform('max'))]
        nomes=top.groupby('zona').bairro.first().str.title()
        return nomes.mask(top.groupby('zona').size().gt(1),'Setor com empate')
    return lider(r).reindex(indice).fillna(lider(m)).fillna('Setor sem dados atuais')


TITULOS={
    'Possível deficiência de carga recorrente':'Baixa pressão recorrente nos pontos avaliados',
    'Possível transição de pressão':'Diferença de pressão entre os loggers',
    'Baixa recorrente por horário':'Baixa pressão em horário recorrente',
    'Possível influência de intervenções':'Reclamações durante intervenções ou normalização',
    'Indícios de deterioração':'Mais reclamações e queda de pressão nos imóveis comparáveis',
    'Indícios de melhora':'Menos reclamações e melhora da pressão nos imóveis comparáveis',
    'Concentração emergente':'Nova área de atenção',
    'Dados insuficientes para indicar uma causa':'Investigação complementar necessária',
}


def sintetizar(achados,hora,info,baixas,dias,imoveis):
    rotulos=[a[1] for a in achados]
    partes=[]
    if baixas:
        partes.append(f'Baixa em {quantidade(dias)}'+(f', em {quantidade(imoveis,"imóvel","imóveis")} com matrícula identificada' if imoveis else '')+'.')
    if 'Possível transição de pressão' in rotulos:
        partes.append('Em dias distintos, um logger registrou baixa enquanto outro marcou pelo menos 10 mca na mesma janela de cinco minutos.')
    if info.get('dias',0)>=2:
        partes.append(f'Dois ou mais loggers registraram baixa conjunta em {quantidade(info["dias"])}.')
    if hora is not None:
        partes.append(f'Baixa entre {hora:02d}h e {hora+1:02d}h em pelo menos três dias.')
    if not partes or rotulos[0] in ('Possível influência de intervenções','Indícios de deterioração','Indícios de melhora'):
        partes.insert(0,achados[0][2])
    return TITULOS.get(rotulos[0],rotulos[0]),' '.join(partes)


ACOES={
    'Mapeamento de pressão':'mapear a pressão nos pontos com baixa e nos imóveis próximos',
    'Verificação dos ativos':'verificar as condições de operação dos ativos que atendem a área',
    'Verificação de registros':'conferir a posição dos registros após validar a conexão hidráulica e as cotas dos pontos',
    'Aferição pontual':'aferir a pressão no imóvel e nos vizinhos em horários equivalentes',
    'Investigação de vazamentos':'verificar em campo se há indícios de vazamento',
    'Verificação da normalização':'verificar se o abastecimento se normalizou após a intervenção',
    'Monitoramento preventivo':'acompanhar as pressões e as novas reclamações nos próximos dias',
    'Análise técnica':'avaliar a cobertura das medições e definir os pontos de investigação',
}


def tratativa(achados,hora):
    principal=achados[0][1]
    op={
        'Demanda concentrada em uma matrícula':'Aferição pontual',
        'Indícios de melhora':'Monitoramento preventivo',
        'Redução das reclamações':'Monitoramento preventivo',
        'Possível influência de intervenções':'Verificação da normalização',
        'Dados insuficientes para indicar uma causa':'Análise técnica',
    }.get(principal,'Mapeamento de pressão')
    pedido=ACOES[op]
    if op=='Mapeamento de pressão':
        if any(a[1]=='Possível transição de pressão' for a in achados):
            pedido='mapear a pressão entre os pontos com leituras divergentes e conferir cotas e conexão hidráulica'
        if hora is not None:
            pedido+=f', preferencialmente entre {hora:02d}h e {hora+1:02d}h'
    return op,pedido
