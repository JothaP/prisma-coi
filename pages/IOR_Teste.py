"""IOR V0.6.9. Acesso experimental somente a administradores autorizados."""
from datetime import timedelta
from pathlib import Path
import pandas as pd
import plotly.express as px
import streamlit as st

from auth import exigir_acesso_modulo, tem_acesso_modulo
from ior_core import (
    INICIO_BASE, FIM_BASE, FUSO, filtrar_eventos, ler_eventos_csv, eventos_abastecimento, normalizar,
    proximos, resumo_rec, coordenadas_validas, contar_rec_eventos,
)
from ior_diagnostico import distribuir, evolucao, analisar, diagnosticar
from ior_parecer import participacao, quantidade, sintetizar, tratativa, ACOES, TITULOS
from ior_dados import consultar_reclamacoes

st.set_page_config(page_title="IOR | PRISMA", layout="wide")
exigir_acesso_modulo("teste")
if st.session_state.get("perfil") != "admin":
    st.error("Nesta fase de testes, a IOR é restrita aos administradores.")
    st.stop()

if st.sidebar.button("Retornar ao Ambiente de Teste", width='stretch'):
    st.switch_page("pages/Ambiente_de_Teste_Central.py")

st.caption("PRISMA   /   Inteligência Operacional Regional   ·   V0.6.9")


@st.cache_data(ttl=300, show_spinner=False, max_entries=12)
def carregar_rec(inicio, fim, cidade):
    return consultar_reclamacoes(inicio, fim, cidade)


ARQUIVO_EVENTOS = Path(__file__).resolve().parents[1] / "dados" / "ior_eventos_historicos.csv"


@st.cache_data(ttl=300, show_spinner=False, max_entries=4)
def carregar_eventos(caminho, versao):
    # A data de modificação invalida o cache quando a base versionada muda.
    return ler_eventos_csv(Path(caminho).read_bytes())

# A base inicial cobre exclusivamente Teresina; outras cidades entram mediante carga validada.
cidade = st.sidebar.selectbox("Município", ["TERESINA"], key="ior_cidade",format_func=lambda s: s.title())
periodo = st.sidebar.date_input("Período de análise", (FIM_BASE-timedelta(days=28), FIM_BASE-timedelta(days=1)),
                              min_value=INICIO_BASE, max_value=FIM_BASE, format="DD/MM/YYYY")
if not isinstance(periodo, (tuple, list)) or len(periodo) != 2:
    st.info("Selecione as duas datas do período.")
    st.stop()
inicio, fim = periodo
if inicio > fim:
    st.warning("Selecione um período válido.")
    st.stop()
if st.sidebar.button("Atualizar consulta", width='stretch'):
    carregar_rec.clear()
    carregar_eventos.clear()
    st.session_state.ior_atualizar=True
    st.rerun()

try:
    with st.spinner("Consultando histórico de reclamações..."):
        # Catálogo fixo da carga inicial para manter reconhecimento de bairros em períodos menores.
        base = carregar_rec(INICIO_BASE, FIM_BASE, cidade)
except Exception:
    st.error("Não foi possível consultar a base histórica restrita. Tente novamente ou verifique a conexão do Supabase.")
    st.stop()

bairros = sorted(base.bairro.dropna().unique().tolist())
bairro = st.sidebar.selectbox("Bairro / localidade", [""] + bairros,
                              key="ior_bairro",format_func=lambda s: s.title() if s else "Todo o município")
dias = base.emitido_em.dt.date
rec = base[(dias >= inicio) & (dias <= fim)].copy()
if bairro:
    rec = rec[rec.bairro.eq(bairro)].copy()

st.sidebar.caption(f'Histórico de O.S. e eventos · {INICIO_BASE:%d/%m/%Y} a {FIM_BASE:%d/%m/%Y} · Último dia parcial · Sem sincronização automática')
if fim==FIM_BASE:
    st.warning('Último dia incompleto. Comparações de períodos desativadas.')
eventos = None
try:
    historico_eventos = carregar_eventos(str(ARQUIVO_EVENTOS), ARQUIVO_EVENTOS.stat().st_mtime_ns)
    eventos = eventos_abastecimento(historico_eventos)
except Exception:
    st.sidebar.error("Base histórica de eventos indisponível. Atualize a consulta ou verifique o arquivo versionado.")

e = None
e_geral = None
if eventos is not None:
    e_geral = filtrar_eventos(eventos, inicio, fim, cidade, None, bairros)
    e = e_geral
    if bairro:
        e = e_geral[e_geral.bairros_reconhecidos.map(lambda bs: normalizar(bairro) in bs)].copy()

def fmt(n):
    return f"{int(n):,}".replace(",", ".")

def tabela_eventos(d):
    if d.empty:
        st.info("Nenhum evento da base histórica corresponde ao recorte.")
        return
    view = d[["id", "inicio", "fim", "previsto", "ativo", "servico", "status", "areas"]].copy()
    horas=(d.fim-d.inicio).dt.total_seconds()/3600
    view["Duração"]=horas.where(horas>=0).map(duracao)
    view["O.S. coincidentes*"] = contar_rec_eventos(d, rec)
    for col in ["inicio", "fim", "previsto"]:
        view[col] = view[col].map(lambda x: x.strftime("%d/%m/%Y %H:%M") if pd.notna(x) else "—")
    view = view.rename(columns={"id":"Evento", "inicio":"Início", "fim":"Término real",
         "previsto":"Previsão", "ativo":"Ativo", "servico":"Serviço", "status":"Status", "areas":"Áreas informadas"})
    st.dataframe(view, hide_index=True, width='stretch')
    st.caption("* O.S. no recorte, em localidades reconhecidas e entre início e término real. Sem duração ou localidade reconhecida: indisponível. Não implica causalidade.")

import numpy as np
import plotly.graph_objects as go
from plotly.subplots import make_subplots
from ior_analise import serie, janelas, associar, medicoes

azul, ciano, roxo, vermelho = '#4779ED','#15B9B2','#A176E8','#EE6257'
semana = ['Seg','Ter','Qua','Qui','Sex','Sáb','Dom']


graficos=iter(range(100))

def mostrar(fig,h=315):
    fig.update_layout(height=h, margin=dict(l=8,r=12,t=12,b=10),
                      legend=dict(orientation='h',y=-.18),hovermode='closest')
    st.plotly_chart(fig,width='stretch',key='ior_chart_'+str(next(graficos)))


def cadastro(tipo):
    if not tem_acesso_modulo("5"):
        return None
    try:
        from cadastro_equipamentos import carregar
        return carregar(tipo)
    except Exception:
        st.warning("Cadastro indisponível.")
        return None


def recorte(df):
    return df[df.bairro.eq(bairro)] if bairro else df


n = (fim-inicio).days+1
anterior = inicio-timedelta(days=n)
comparar = anterior >= INICIO_BASE and fim < FIM_BASE
ant = base[(dias>=anterior)&(dias<inicio)]
prev = recorte(ant)
s = serie(rec,inicio,fim)
p = serie(prev,anterior,inicio-timedelta(days=1))
ev = janelas(e) if e is not None else None
from ior_territorio import calcular, celulas, ponto
from ior_focos import centros, atribuir, limite, referencia, ESCALA, ORIGEM


def posicao(k):
    return ponto(k) if focos is None else tuple(focos[k]/ESCALA+ORIGEM)


def localizar(d):
    return celulas(d) if focos is None else atribuir(d,focos)
import pydeck as pdk


@st.cache_data(ttl=300,max_entries=5,show_spinner=False)
def ler_m1(cidade,inicio,fim):
    import json,gspread
    from google.oauth2.service_account import Credentials
    from historico_pressao_supabase import combinar_modulo1
    cred=Credentials.from_service_account_info(json.loads(st.secrets['gcp_json']),scopes=['https://www.googleapis.com/auth/spreadsheets.readonly'])
    ws=gspread.authorize(cred).open_by_key('15iN3YEGyxk3l1ZKaHJJp-BvTfVHqpd7gL1GX3RbAKUU').worksheet('baixa_pressao')

    from historico_pressao_supabase import ativo
    valores,origens=combinar_modulo1(ws.get_all_values())
    dados,descartadas=campo(valores,cidade)
    return dados,descartadas,ativo(),sum(origens)


from ior_indicadores import campo, mensal, avaliar, agrupado
@st.cache_data(ttl=300,max_entries=6,show_spinner=False)
def territorial(dados,medidas,arquivo,de,ate,dinamico):
    areas=centros(dados,medidas,ate,de) if dinamico else None
    return calcular(dados,medidas,arquivo,de,ate,areas),areas


def selecionar(zona):
    st.session_state.ior_zona=zona




def clique_mapa(key):
    objetos=st.session_state[key]['selection']['objects'].get('setores',[])
    if objetos:
        selecionar(objetos[0]['zona'])


def painel():
    global dados_setor,medidas_setor,focos
    medidas=medidas_mapa
    z,focos=territorial(base,medidas,eventos,inicio,fim,dinamico)
    if z.empty:
        st.info('Sem setores elegíveis. Consulte o município ou selecione um bairro.')
        if st.button('Consultar diagnóstico municipal'):
            st.session_state.ior_municipal=True
            st.rerun()
        return None

    modos={'Criticidade':'indice','Reclamações':'os','Baixa pressão':'baixas','Agravamento':'delta','Persistência':'dias','Emergentes':'recentes','Sem evento associado':'sem','Redução de O.S.':'ant','Crônicas':'dias','Reincidência':'repetidas'}

    ocultos=z.recorrente & z.os.le(4)
    modos['Baixa com poucas O.S.']='baixas'
    modos['Fora do padrão']='recentes'
    principais=['Criticidade','Fora do padrão','Reclamações','Baixa pressão','Emergentes','Baixa com poucas O.S.']
    avancado=st.sidebar.toggle('Filtros avançados')
    modo=st.sidebar.selectbox('Camada do radar',list(modos) if avancado else principais,key='ior_modo')
    todas=st.sidebar.toggle('Exibir todas as áreas no mapa')
    campo=modos[modo]
    filtro={'Fora do padrão':z.atipica,'Baixa com poucas O.S.':ocultos,'Emergentes':z.emerge,'Redução de O.S.':z.recupera,'Crônicas':z.cronica}.get(modo,z[campo]>0)
    tab=z[filtro].sort_values([campo,'os'] if campo!='os' else ['os'],ascending=False)
    if modo=='Criticidade':
        tab=z.sort_values(['indice','recorrente','emerge','dias','os'],ascending=False)
    contexto=(inicio,fim,modo,dinamico)
    if st.session_state.get('ior_contexto')!=contexto:
        selecionar(None)
        st.session_state.ior_contexto=contexto
    selecionada=st.session_state.get('ior_zona')
    if selecionada not in tab.index:
        selecionada=None

    if selecionada:
        dados_setor=z.loc[selecionada]
        medidas_setor=medidas[localizar(medidas).reindex(medidas.index).eq(selecionada)&(medidas.mca>=0)]
        return selecionada
    st.subheader(f'Radar de prioridades · Teresina · {inicio:%d/%m} a {fim:%d/%m/%Y}')
    for col,(rotulo,q) in zip(st.columns(4),[
        ('🔴 Prioridade alta',int((z.indice==2).sum())),
        ('🟠 Mais reclamações',int((z.delta>0).sum()) if comparar else '—'),
        ('🟡 Emergentes',int(z.emerge.sum()) if z.media7.notna().any() else '—'),
        ('🔵 Menos O.S. (≥40%)',int(z.recupera.sum()) if comparar else '—')]):
        col.metric(rotulo,q,border=True)
    st.caption(f'Histórico até {FIM_BASE:%d/%m/%Y} (dia parcial) · Sem atualização automática pelo Farol.')
    st.caption(f'{fmt(len(rec))} O.S. · {len(tab)} áreas nesta camada · Categorias podem se sobrepor. Selecione um ponto ou uma linha.')
    if dinamico:
        st.caption(f'Focos dinâmicos · {int(z.os.sum())} O.S. em áreas elegíveis · {len(rec)-int(z.os.sum())} fora dos focos elegíveis ou sem coordenadas.')
    if ocultos.any():
        st.warning(f'{quantidade(int(ocultos.sum()),"setor","setores")} com baixa recorrente e até 4 O.S. no período. Consulte a camada “Baixa com poucas O.S.”.')
    if tab.empty:
        st.info('Sem áreas elegíveis ou dados suficientes para esta visualização. Consulte os critérios abaixo.')
    else:
        pontos=[]
        maximo=max(1,tab[campo].max())

        visiveis=tab if todas else tab.head(20)
        for k,v in visiveis.iterrows():
            x,y=posicao(k)
            nivel=v[campo]/maximo
            cor=[0,156,135] if modo=='Redução de O.S.' else [210,47,65] if nivel>=.75 else [238,139,40] if nivel>=.45 else [238,139,40] if nivel>=.2 else [57,129,212]
            if modo=='Criticidade':
                cor=[210,47,65] if v.indice==2 else [238,139,40] if v.indice==1 else [57,129,212]
            pontos.append(dict(zona=k,x=x,y=y,cor=cor+[175],tamanho=105+95*nivel,
                borda=[10,30,60] if k==selecionada else [255,255,255],
                texto=f"{k} · {v['nome']}\n{v.perfil} · {v.os} O.S. · {quantidade(v.dias)}\nPrioridade · {v.nivel} · {v.tendencia}"))
        a,b=st.columns([2,1])
        with a:
            x,y=posicao(selecionada) if selecionada else (-42.80,-5.09)
            layer=pdk.Layer('ScatterplotLayer',pontos,id='setores',get_position='[x,y]',get_radius='tamanho',get_fill_color='cor',get_line_color='borda',stroked=True,line_width_min_pixels=1,radius_min_pixels=5,pickable=True,auto_highlight=True)
            key=f'ior_mapa_{dinamico}_{inicio}_{fim}_{modo}_{selecionada}'
            st.pydeck_chart(pdk.Deck(layers=[layer],map_style="light",initial_view_state=pdk.ViewState(longitude=x,latitude=y,zoom=14 if selecionada else 10.6),tooltip={'text':'{texto}'}),key=key,on_select=lambda:clique_mapa(key),height=425)

            st.caption(f'{len(visiveis)} de {len(tab)} áreas · { "Vermelho · alta / Laranja · atenção / Azul · observação" if modo=="Criticidade" else "Intensidade relativa à camada" }')
        with b:
            st.markdown('**Prioridades**')
            lista=tab if st.checkbox('Ver todas as áreas') else tab.head(5)
            with st.container(height=390,border=False):
                for ordem,(k,v) in enumerate(lista.iterrows(),1):
                    sinal='🔴' if v.indice==2 else '🟠' if v.indice==1 else '🔵'
                    med=f'{v.mediana:.1f} mca' if v.leituras else 'sem aferição'
                    st.button(f"{sinal} {ordem:02d} · {v['nome'][:36]} · {v.nivel}",key='zona_'+k,on_click=selecionar,args=(k,),width='stretch')
                    st.caption(f'{v.perfil} · {v.os} O.S. · Mediana {med} · {v.tendencia} · Confiança {v.confianca.lower()}')
    with st.expander('Critérios experimentais e cobertura'):

        st.caption(f'{int(z.recupera.sum()) if comparar else "—"} com redução de O.S. · {int(z.recorrente.sum()) if len(medidas) else "—"} com baixa recorrente')
        if dinamico:
            st.write('Centros pela densidade de O.S. do período, complementados pelo histórico anterior e aferições isoladas. Cada registro entra no centro mais próximo em até 300 m. O perímetro é mantido na comparação e pode mudar com outro corte. Não representa a rede hidráulica.')
        else:
            st.write('Células fixas de 400 × 400 m, independentes de bairros. Cada ponto representa o centro de uma célula. Um foco pode atravessar sua borda. Entram células com 3 matrículas, baixa pressão ou volume anterior relevante.')
        st.write('Fora do padrão · emergente acima dos limites em pelo menos duas referências de 28, 60 e 90 dias. Emergente · 7 dias completos contra a média semanal dos 28 anteriores. Mínimo de 5 O.S., 3 matrículas, 2 dias, dobro da média e 3 O.S. adicionais. Crônica · O.S. em metade dos dias ou mais, com 3 matrículas e período de pelo menos 28 dias. Recuperação · queda de pelo menos 40% e 3 O.S. sobre 5 ou mais anteriores. As categorias podem se sobrepor.')
        st.write('Prioridade alta quando há baixa recorrente com pelo menos 50% de aferições baixas, demanda crônica ou emergente. Também se aplica à demanda crônica e emergente simultaneamente. Os demais sinais de alta, baixa de pressão ou persistência geram atenção. Critérios experimentais.')
        st.write('Confiança de campo parcial a partir de 5 aferições em 2 dias e 3 imóveis. Baixa recorrente exige baixa em 2 dias e 3 imóveis. Demanda intermitente exige ao menos 14 dias analisados, três dias com O.S., três imóveis e duas pausas de dois dias ou mais.')
        st.caption(f'{len(rec)-len(celulas(rec))} O.S. fora da grade ou sem coordenadas válidas. Histórico até 25/12/2026 parcial. A detecção semanal termina no último dia completo selecionado.')
    if ev is not None:
        codigos=ev.ativo.map(normalizar)
        frequentes=ev[~codigos.isin(['','ATIVO NAO INFORMADO','NAO INFORMADO','N A'])].ativo.value_counts()
        with st.expander('Ativos com intervenções recorrentes no município'):
            st.dataframe(frequentes[frequentes>=2].rename_axis('Ativo').reset_index(name='Eventos'),hide_index=True)

    if st.button('Consultar diagnóstico municipal'):
        st.session_state.ior_municipal=True
        st.rerun()
    return None

dados_setor=None
medidas_setor=None
if st.session_state.pop('ior_atualizar',False):
    ler_m1.clear()
    territorial.clear()

disponivel=False
estado_m1='Módulo 1 · acesso não autorizado'
campo_periodo=pd.DataFrame(columns=['latitude','longitude','dia','mca','mat','bairro'])
campo_periodo['dia']=pd.to_datetime(campo_periodo.dia)
if tem_acesso_modulo('1'):
    try:
        tudo,invalidas,historico,arquivadas=ler_m1(cidade,inicio,fim)
        campo_periodo=tudo[tudo.dia.dt.date.between(inicio,fim)].copy()
        estado_m1='Módulo 1 · '+('planilha e histórico ativo' if historico else 'somente planilha · histórico desativado')
        disponivel=True
        with st.sidebar.expander('Cobertura do Módulo 1'):
            st.write(estado_m1)
            if len(tudo):
                st.caption(f'{len(tudo)} aferições válidas em {cidade.title()} · {tudo.dia.min():%d/%m/%Y} a {tudo.dia.max():%d/%m/%Y}')
            st.caption(f'{len(campo_periodo)} no período · {invalidas} registros da cidade sem pressão ou data válida na fonte.')
    except Exception as erro:
        estado_m1='Falha na leitura do Módulo 1 · '+type(erro).__name__+' · confira a conexão e o formato da fonte.'
medidas_mapa=campo_periodo.loc[coordenadas_validas(campo_periodo,cidade).index].copy()
if not disponivel:
    st.warning(estado_m1)
elif not bairro:
    st.caption(f'{estado_m1} · Aferições no período · {len(campo_periodo)} · Com coordenadas · {len(medidas_mapa)}')
focos=None
dinamico=not st.sidebar.toggle('Comparar com grade fixa de 400 m')
unidade='Foco' if dinamico else 'Setor'
zona=None
if not bairro:

    if not st.session_state.get('ior_municipal'):
        zona=painel()
        if not zona:
            st.stop()
else:
    st.session_state.ior_municipal=False
    st.session_state.ior_zona=None
if zona:
    grade=localizar(base).reindex(base.index)
    rec=rec[grade.loc[rec.index].eq(zona)]
    prev=ant[grade.loc[ant.index].eq(zona)]
    s=serie(rec,inicio,fim)
    p=serie(prev,anterior,inicio-timedelta(days=1))
    divisao=participacao(rec,medidas_setor)
    locais=set(divisao.index)-{'SEM BAIRRO'}
    bairro=unidade+' '+zona
    if e_geral is not None:
        e=e_geral[e_geral.bairros_reconhecidos.map(lambda bs:bool(bs & locais)).astype(bool)].copy()
        ev=janelas(e)


campo_local=medidas_setor if zona else (campo_periodo[campo_periodo.bairro.eq(normalizar(bairro))] if bairro else campo_periodo)
mapeadas=campo_local.loc[coordenadas_validas(campo_local,cidade).index]
val=campo_local.mca
baixa=campo_local[val<10]
dias_baixa=baixa.dia.dt.date.nunique()
dias_med=campo_local.dia.dt.date.nunique()
def panorama():
    st.session_state.ior_municipal=False
    selecionar(None)
    st.session_state['ior_bairro']=''

st.button('← Panorama territorial',on_click=panorama)
titulo=dados_setor['nome'] if zona else (bairro or cidade).title()
st.subheader(f'{titulo} · {inicio:%d/%m} a {fim:%d/%m/%Y}')
if zona:
    st.caption(f'{unidade} {zona} · {dados_setor.perfil} · {dados_setor.tendencia} · Prioridade territorial {dados_setor.nivel.lower()}')
    if not divisao.empty:
        if len(rec):
            st.write(' · '.join(f'**{k.title()}** {v} O.S. ({v/len(rec):.0%})' for k,v in divisao['O.S.'].items() if v))
        else:
            st.caption('Sem O.S. no setor. Referência territorial pelas aferições disponíveis.')
        with st.expander('Participação por bairro e consulta do bairro completo'):
            st.dataframe(divisao)
            st.caption('O título usa o maior volume de O.S. no período. Os eventos são dos bairros representados e podem ocorrer fora do setor.')
            def abrir_bairro(valor):
                panorama()
                st.session_state.ior_bairro=valor
            for valor in bairros:
                if normalizar(valor) in locais:
                    st.button('Consultar '+valor.title()+' por inteiro',on_click=abrir_bairro,args=(valor,),key='abrir_'+valor)
if comparar:
    st.caption(f'Comparação com {anterior:%d/%m/%Y} a {inicio-timedelta(days=1):%d/%m/%Y} · Todas as O.S. abertas, inclusive canceladas')
else:
    st.caption('Comparação indisponível por histórico anterior insuficiente ou último dia parcial (25/12).')

def foco_principal():
    """Busca a maior vizinhança de 300 m entre pontos de O.S. georreferenciadas."""
    if zona:
        x,y=posicao(zona)
        return pd.DataFrame({'latitude':[y],'longitude':[x]}),rec
    pts = coordenadas_validas(rec,cidade)
    if not bairro or len(pts)<3:
        return None, None
    xy=np.radians(pts.to_numpy(dtype=float))
    melhor=[]
    for lat,lon in np.unique(xy,axis=0):
        h=np.sin((xy[:,0]-lat)/2)**2+np.cos(lat)*np.cos(xy[:,0])*np.sin((xy[:,1]-lon)/2)**2
        ids=np.flatnonzero(h<=np.sin(300/12742000)**2)
        if len(ids)>len(melhor) and rec.loc[pts.index[ids],'matricula'].replace('',None).nunique()>=3:
            melhor=ids
            centro=pd.DataFrame({'latitude':[np.degrees(lat)],'longitude':[np.degrees(lon)]})
    if not len(melhor):
        return None,None
    return centro,rec.loc[pts.index[melhor]]


def proximidade(tipo):
    if centro is None:
        return []
    cad=cadastro(tipo)
    if cad is None:
        return []
    return proximos(cad,centro,cidade).to_dict('records')


def nome(item):
    return item['Identificação'] or item['ID de origem'] or 'Sem identificação'


centro,nucleo=foco_principal()
pocos=proximidade('pocos')
sensores=distribuir(proximidade('loggers'),cadastro('loggers'),centro,cidade) if centro is not None else []
passado=campo_periodo.iloc[:0]
if disponivel and comparar:
    passado=tudo[tudo.dia.dt.date.between(anterior,inicio-timedelta(days=1))]
    if zona:
        passado=passado.loc[localizar(passado).reindex(passado.index).eq(zona)]
    elif bairro:
        passado=passado[passado.bairro.eq(normalizar(bairro))]
comparativo,pareados,variacao=evolucao(passado,campo_local)
alvo=nucleo if nucleo is not None else rec
picos=serie(alvo,inicio,fim)
picos=picos[picos>0].nlargest(3)
datas=', '.join(x.strftime('%d/%m') for x in picos.index) or 'Consultar o período das aferições'
tipos=ev.servico.replace('','Sem tipo').value_counts() if ev is not None else None
identificados=ev[~ev.ativo.map(normalizar).isin(['','ATIVO NAO INFORMADO','NAO INFORMADO','N A'])] if ev is not None else None
ranking=identificados.ativo.value_counts() if identificados is not None else None

def reincidentes(df):
    return int((df[df.matricula.fillna('').ne('')].assign(dia=df.emitido_em.dt.date).groupby('matricula').dia.nunique()>1).sum())




def duracao(h):
    if pd.isna(h):
        return '—'
    horas,minutos=divmod(round(h*60),60)
    return f'{horas}h{minutos:02d}'


def importar():
    dados_validos={}
    if not tem_acesso_modulo('4'):
        return dados_validos
    arquivos=st.file_uploader('Históricos de pressão · opcionais',type=['xlsx','xls','csv'],accept_multiple_files=True,key='ior_lote_'+str(st.session_state.get('prisma_usuario_id',''))+str(st.session_state.get('ior_lote_id',0)))
    lote_key='ior_catalogo_'+str(st.session_state.get('prisma_usuario_id',''))
    if not arquivos and not st.session_state.get(lote_key):
        return dados_validos
    try:
        from logger_lote_core import catalogar_historicos
        from logger_comportamento_core import extrair_historico
        if arquivos:
            assinatura=tuple(a.file_id for a in arquivos)
            if st.session_state.get(lote_key,{}).get('arquivos')!=assinatura:
                st.session_state[lote_key]={'arquivos':assinatura,'dados':catalogar_historicos([(a.name,a.getvalue()) for a in arquivos])}
        cat,_,falhas=st.session_state[lote_key]['dados']
        st.caption(f'{len(cat)} históricos disponíveis na sessão. Novo lote substitui o anterior.')
        if st.button('Limpar lote da sessão'):
            st.session_state.pop(lote_key,None)
            st.session_state.pop('ior_aplicado',None)
            st.session_state.ior_lote_id=st.session_state.get('ior_lote_id',0)+1
            st.rerun()
    except Exception:
        st.warning('Confira o formato dos históricos.')
        return dados_validos
    if falhas:
        st.warning('Parte dos arquivos não pôde ser lida.')
    ids={normalizar(v) for i in sensores for v in (nome(i),i['ID de origem']) if v}
    sugeridos=[k for k in cat if normalizar(k) in ids][:5]
    if series:
        sugeridos=[k for k in series if k in cat]
    for k in st.multiselect('Confirmar equipamentos para o parecer',list(cat),default=sugeridos,max_selections=5,key='ior_ids_'+str(contexto_ficha)):
        try:
            d=extrair_historico(cat[k],None if k.startswith('Arquivo: ') else k)[0].copy()
            if d.data.dt.tz is not None:
                d['data']=d.data.dt.tz_convert(FUSO).dt.tz_localize(None)
            d=d[d.data.dt.date.between(inicio,fim) & d.pressao.ge(0) & np.isfinite(d.pressao)]
            if d.empty:
                st.warning(f'{k} sem leituras no período.')
                continue
            dados_validos[k]=d
            cobertura=d.data.dt.normalize().isin(picos.index)
            st.caption(f'{k} · {len(d)} leituras · {quantidade(d.data.dt.date.nunique())} · {d.loc[cobertura,"data"].dt.date.nunique()}/{len(picos)} dias de pico · média {d.pressao.mean():.1f} mca')
        except Exception:
            st.warning(f'Não foi possível validar {k}.')
    return dados_validos


contexto_ficha=(st.session_state.get('prisma_usuario_id'),bairro,inicio,fim)
pode_logger=bool(bairro and tem_acesso_modulo('4'))
if not pode_logger or st.session_state.get('ior_aplicado',{}).get('contexto')!=contexto_ficha:
    st.session_state.pop('ior_aplicado',None)
series=st.session_state.get('ior_aplicado',{}).get('series',{})


def fechar_logger():
    st.session_state.pop('ior_janela_logger',None)


@st.dialog('Analisar loggers',width='large',on_dismiss=fechar_logger)
def janela_loggers():
    investigar()
    novos=importar()
    if st.button('Aplicar ao diagnóstico',type='primary',disabled=not novos):
        fechar_logger()
        st.session_state.ior_aplicado={'contexto':contexto_ficha,'series':novos}
        st.rerun()
    if series and st.button('Retirar leituras do parecer'):
        fechar_logger()
        st.session_state.pop('ior_aplicado',None)
        st.rerun()


def texto_copiavel(texto):
    st.caption('Use o ícone de copiar no canto superior direito do texto. Nenhuma solicitação será enviada.')
    st.code(texto,language=None,wrap_lines=True)


@st.dialog('Copiar diagnóstico')
def janela_copia(texto):
    texto_copiavel(texto)


def fechar_acao():
    st.session_state.pop('ior_janela_acao',None)


@st.dialog('Ação sugerida',width='large',on_dismiss=fechar_acao)
def janela_acao(texto,achados,hora,nivel):
    op,pedido=tratativa(achados,hora)
    st.caption(f'{nivel} · Recomendação para avaliação do COI')
    st.subheader(op)
    st.write(pedido[0].upper()+pedido[1:]+'.')
    st.caption('Motivo · '+TITULOS.get(achados[0][1],achados[0][1]))
    escolha=st.selectbox('Tratativa para a solicitação',[op]+[k for k in ACOES if k!=op],format_func=lambda k:k+' · recomendada' if k==op else k)
    if escolha!=op:
        st.warning('Alternativa manual. A análise não confirma a necessidade desta intervenção.')
        pedido=ACOES[escolha]
    st.markdown('**Copiar solicitação**')
    texto_copiavel(texto+'\n\nSolicito à equipe responsável '+pedido+'.')


horas=(rec.emitido_em.dt.hour//2).value_counts().sort_index().sort_values(ascending=False,kind='stable')
faixas=[f'{2*h:02d}h–{2*h+2:02d}h' for h in horas.index]
def executivo():
    delta=None
    if comparar:
        delta=f'{(len(rec)/len(prev)-1)*100:+.1f}%'.replace('.',',') if len(prev) else f'{len(rec)} novas'
    if len(rec) and ev is not None:
        universo=janelas(filtrar_eventos(eventos,inicio-timedelta(days=1),fim,cidade,None,bairros))
        valores,_=associar(rec,universo)
        coincidentes=int(valores[3]+valores[2])
    else:
        coincidentes=0
    ampla=len(val)>=5 and dias_med>=2 and campo_local.mat.nunique()>=3
    recorrente=ampla and dias_baixa>=2 and baixa.mat.nunique()>=3
    individual=len(rec)>=3 and rec.matricula.fillna('').ne('').all() and rec.matricula.nunique()==1
    alta=comparar and len(rec)>len(prev)
    leituras=pd.concat(series.values()) if series else None
    comuns=set()
    apoio=''
    if series:
        lote=leituras[leituras.data.dt.normalize().isin(picos.index)] if len(picos) else leituras
        comuns=set(baixa.dia.dt.date)&set(lote.loc[lote.pressao<10,'data'].dt.date)
        apoio=(f'{int((lote.pressao<10).sum())} de {len(lote)} leituras abaixo de 10 mca '+('nos dias de pico.' if len(picos) else 'no período.')) if len(lote) else 'Os loggers não cobrem os dias de pico.'
    confianca='Moderada' if recorrente and len(comuns)>=2 else ('Parcial' if ampla or (series and lote.data.dt.date.nunique()>=2 and (lote.pressao<10).any()) else 'Preliminar')
    prioridade=dados_setor.nivel if zona else ('Alta' if recorrente and len(baixa)*2>=len(val) else 'Atenção' if recorrente or alta or len(baixa) else 'Observação')
    if not bairro:
        prioridade='Observação'
    alerta={'Alta':st.error,'Atenção':st.warning,'Observação':st.info}[prioridade]
    evidencia=f'Aferições abaixo de 10 mca em campo · {len(baixa)} de {len(val)}.' if len(val) else 'Sem aferições de campo válidas disponíveis.'
    resumo_log,info,hora=analisar(series)
    pico=faixas[0] if len(rec)>=10 and horas.iloc[0]/len(rec)>=.4 and rec.loc[(rec.emitido_em.dt.hour//2).eq(horas.index[0]),'emitido_em'].dt.date.nunique()>=3 else None
    achados,ressalvas=diagnosticar(campo_local,len(rec),len(prev) if comparar else None,coincidentes,info,hora,variacao,individual,bool(zona and dados_setor.emerge),pico)
    if ressalvas and confianca=='Moderada':
        confianca='Parcial'
    forca=['Inconclusiva','Fraca','Moderada','Forte']
    hipotese,sintese=sintetizar(achados,hora,info,len(baixa),dias_baixa,baixa.mat.nunique())
    if not bairro:
        hipotese='Panorama municipal'
        sintese='Selecione um setor no radar para investigar a situação local.'
    if info and info['baixas'] and prioridade=='Observação':
        prioridade='Atenção'
        alerta=st.warning
    volume=f'As reclamações passaram de {len(prev)} para {len(rec)}.' if comparar else f'{len(rec)} O.S. no período.'
    nivel='Prioridade alta' if prioridade=='Alta' else prioridade
    alerta(f'**{nivel.upper()} · {hipotese}**  \n{sintese}')
    cobertura='Sem loggers aplicados.'
    if series:
        cobertura=f'Campo e loggers registraram baixa em {quantidade(len(comuns))} em comum. Os horários podem diferir.' if comuns else 'Sem baixa em comum identificada nos dias avaliados.'
        if not len(lote):
            cobertura='Sem leituras nos dias de pico.'
    st.caption(f'Confiança hidráulica · {confianca} · {cobertura}')
    if bairro:
        if not zona:
            tendencia='Comparação indisponível' if not comparar else 'Mais reclamações' if alta else 'Menos reclamações' if len(rec)<len(prev) else 'Volume estável'
            st.caption('Tendência · '+tendencia)
        historico_local=base[grade.eq(zona)] if zona else recorte(base)
        refs=referencia(historico_local.emitido_em,inicio,fim)
        if refs:
            esperado=refs[-1]['O.S. esperadas']
            st.write(f'**{len(rec)} O.S.** no período · **{esperado:.1f} esperadas** pelo padrão dos {refs[-1]["Referência"]} anteriores, com ajuste por dia da semana.')
        else:
            st.caption('Referência histórica indisponível para período parcial ou com menos de 28 dias anteriores.')
    for aviso in ressalvas:
        st.warning(aviso)
    cards=st.columns(4)
    cards[0].metric('Reclamações',fmt(len(rec)),delta,delta_color='inverse',border=True)
    cards[1].metric('Média de campo',f'{val.mean():.1f} mca'.replace('.',',') if len(val) else '—',border=True)
    cards[2].metric('Abaixo de 10 mca',f'{len(baixa)/len(val):.0%}' if len(val) else '—',border=True)
    cards[3].metric('Dias com O.S.',f'{(s>0).sum()} de {n}',border=True)
    local=f'{unidade} {zona} ({dados_setor["nome"]})' if zona else (bairro or cidade).title()
    if zona and len(divisao)>1:
        local+=' · '+', '.join(f'{k.title()} ({v} O.S.)' for k,v in divisao['O.S.'].items())
    texto=f'{local} · {inicio:%d/%m/%Y} a {fim:%d/%m/%Y} · {nivel}. {hipotese}. {volume} {sintese} {evidencia} {apoio} Confiança hidráulica {confianca.lower()}. {cobertura}'
    if bairro and refs:
        texto+=f' Referência de demanda · {esperado:.1f} O.S. esperadas no período.'
    if ressalvas:
        texto+=' '+' '.join(ressalvas)
    if zona:
        texto+=' Eventos dos bairros podem ocorrer fora do setor.'
    botoes=st.columns(3 if pode_logger else 2)
    if pode_logger:
        rotulo='Analisar loggers'
        if series:
            rotulo='Revisar loggers' if len(picos) and not set(picos.index).issubset(set(leituras.data.dt.normalize())) else quantidade(len(series),'logger analisado','loggers analisados')
        if botoes[0].button(rotulo,type='primary',width='stretch'):
            fechar_acao()
            st.session_state.ior_janela_logger=contexto_ficha
        if st.session_state.get('ior_janela_logger')==contexto_ficha:
            janela_loggers()
    if botoes[-2].button('Ação sugerida',width='stretch',disabled=not bairro,help='Selecione um bairro ou setor para direcionar a tratativa.'):
        st.session_state.ior_janela_acao=contexto_ficha
    if botoes[-1].button('Copiar diagnóstico',width='stretch'):
        fechar_acao()
        janela_copia(texto)
    elif st.session_state.get('ior_janela_acao')==contexto_ficha and bairro:
        janela_acao(texto,achados,hora,nivel)
    if bairro:
        with st.expander('Consultar evidências, pressões e hipóteses'):
            if refs:
                st.dataframe(pd.DataFrame(refs),hide_index=True)
                st.caption('Dias sem O.S. contam como zero na base histórica. Referência de demanda, sem inferência sobre a pressão da rede.')
            if len(baixa):
                st.caption(f'Última baixa em campo · {baixa.dia.max():%d/%m/%Y}')
            st.write(evidencia+' '+apoio)
            st.caption('Amostra de atendimentos. Baixa no mesmo dia não comprova simultaneidade.')
            for peso,titulo_hip,base_hip,_ in achados:
                st.markdown(f'**{TITULOS.get(titulo_hip,titulo_hip)} · {forca[peso]}**')
                st.write(base_hip)
            st.caption('Triagem experimental. A força das evidências não é uma probabilidade. Proximidade e coincidência temporal não estabelecem causa.')
            st.markdown('**Evolução da pressão de campo**')
            if comparar and disponivel:
                st.dataframe(comparativo)
                def faixas_campo(df):
                    d=df[df.dia.ne(df.dia.dt.normalize())]
                    return d.groupby(d.dia.dt.hour//2).mca.agg(['size','median'])
                horas_campo=pd.concat([faixas_campo(passado),faixas_campo(campo_local)],axis=1)
                horas_campo.columns=['Aferições anteriores','Mediana anterior','Aferições atuais','Mediana atual']
                horas_campo=horas_campo.sort_index()
                if len(horas_campo):
                    horas_campo.index=[f'{2*h:02d}h–{2*h+2:02d}h' for h in horas_campo.index]
                    st.caption('Medianas por horário em mca · somente aferições com horário diferente de 00h. As amostras podem incluir imóveis diferentes.')
                    st.dataframe(horas_campo.round(1))
                st.write(f'{pareados} imóveis com medições em faixas de duas horas comuns aos dois períodos. '+(f'Variação média pareada de {variacao:+.1f} mca.' if variacao is not None else 'Sem cobertura suficiente para concluir tendência.'))
                st.caption('Exige 5 aferições em 2 dias por período e 3 imóveis pareados. Horários 00:00 são tratados como incertos. Variação a partir de 2 mca com mudança compatível nas O.S. gera indício.')
            else:
                st.caption('Comparação indisponível para a cobertura atual.')
            if resumo_log:
                st.markdown('**Comportamento conjunto dos loggers**')
                st.dataframe(pd.DataFrame(resumo_log),hide_index=True)
                st.caption('Duração estimada pela última leitura até a próxima, com intervalo máximo de 30 minutos. Retorno contado da primeira baixa observada até 10 mca ou mais.')
                if info['comparaveis']:
                    st.write(f"{info['juntas']} de {info['comparaveis']} janelas comparáveis com baixa em dois ou mais sensores. Diferença mediana entre extremos de {info['amplitude']:.1f} mca.")
                    st.dataframe(pd.DataFrame(info['pares']),hide_index=True)
                    st.caption('Mediana por sensor em janelas fixas de 5 minutos. A composição pode variar. Não comprova simultaneidade exata nem ligação hidráulica.')
                else:
                    st.info('Sem dois sensores com leituras na mesma janela de 5 minutos.')
    if bairro:
        mapa()
    st.divider()
    a,b=st.columns([1.45,1])
    with a:
        st.markdown('#### Evolução das reclamações')
        fig=go.Figure(go.Bar(x=s.index,y=s.values,marker_color=azul,name='O.S.'))
        if n>=7:
            fig.add_scatter(x=s.index,y=s.rolling(7).mean(),line=dict(color=ciano,width=3),mode='lines',name='Média de 7 dias')
        mostrar(fig,215)
    with b:
        st.markdown('#### Quando a demanda se concentra?')
        if len(rec):
            st.write(f'**{faixas[0]}** · {horas.iloc[0]/len(rec):.0%} das aberturas · maior volume diário em {s.idxmax():%d/%m} ({s.max()} O.S.)')
        else:
            st.caption('Sem aberturas no período.')
        st.write(f"{resumo_rec(rec)['matriculas']} matrículas · {reincidentes(rec)} com O.S. em dias distintos")
        st.markdown('#### Ativos e intervenções')
        if zona:
            st.caption('Eventos dos bairros representados. A localização no setor não está confirmada.')
        if ev is not None:
            st.write(f'{len(ev)} eventos · {identificados.ativo.map(normalizar).nunique()} ativos identificados')
            if len(tipos):
                st.caption(f'Tipo mais frequente · {tipos.index[0]} ({tipos.iloc[0]})')
        if pocos:
            st.write(f"Poço mais próximo · **{nome(pocos[0])}** a {pocos[0]['Distância mínima (m)']} m")
        if ranking is not None and len(ranking) and ranking.iloc[0]>1:
            st.write(f'Ativo recorrente · **{ranking.index[0]}** em {ranking.iloc[0]} eventos')
        if series:
            st.write(f'{len(series)} históricos · {quantidade(leituras.data.dt.date.nunique())} com leituras')
        st.caption('Proximidade e coincidência temporal não comprovam causa. Confiança experimental conforme amostra de campo e evidências dos loggers.')
    if ev is None:
        st.warning('Histórico de eventos indisponível.')
        return

    if len(rec):
        st.markdown('**Relação das O.S. com intervenções**')
        kpis([(label,f'{q} · {q/len(rec):.1%}') for label,q in zip(['Durante','Normalização','Sem evento identificado','Inconclusivas'],valores[[3,2,0,1]])])
        st.caption(f'{coincidentes} de {len(rec)} O.S. ({coincidentes/len(rec):.0%}) coincidiram com intervenções ou normalização prevista. Cada O.S. entra uma vez.')
def mapa():
    st.markdown('#### Onde se concentram as evidências?')
    if nucleo is not None and len(rec):
        st.write(f'**{len(nucleo)} O.S. no {unidade.lower()}**' if zona else f'**{len(nucleo)} de {len(rec)} O.S. ({len(nucleo)/len(rec):.0%})** em um raio de 300 m.')
    elif not zona:
        st.caption('Sem núcleo de três matrículas em 300 m. O mapa mostra os pontos disponíveis.')
    if not bairro or (rec.empty and not zona and mapeadas.empty):
        st.info('Selecione um bairro com reclamações no período.')
        return
    import pydeck as pdk
    coords=coordenadas_validas(rec,cidade)
    if coords.empty and not zona and len(mapeadas):
        coords=mapeadas.iloc[0:0].copy()
    if coords.empty and not zona and mapeadas.empty:
        st.info('Sem coordenadas válidas no recorte.')
        return
    with st.expander('Ajustar camadas e raio dos equipamentos'):
        raio=st.select_slider('Raio em metros',[250,500,750,1000,1500,2000],value=1000)
        camadas=st.multiselect('Camadas',['O.S.','Reincidências','Loggers','Poços']+(['Pressões < 10','Pressões ≥ 10'] if tem_acesso_modulo('1') else []),default=['O.S.','Loggers','Poços']+(['Pressões < 10'] if len(mapeadas) else []))
    layers=[]
    def camada(df,cor,tamanho):
        if len(df):
            layers.append(pdk.Layer('ScatterplotLayer',df[['longitude','latitude','rotulo']].to_dict('records'),get_position='[longitude, latitude]',get_fill_color=cor,get_radius=tamanho,radius_min_pixels=4,pickable=True))
    coords=coords.copy()
    coords['rotulo']='Reclamação'
    if 'O.S.' in camadas:
        camada(coords,[38,96,225,160],15)
    if 'Reincidências' in camadas:
        repetidas=rec[rec.matricula.fillna('').ne('')].groupby('matricula').emitido_em.agg(lambda x:x.dt.date.nunique())
        pontos=coords.loc[rec.loc[coords.index].matricula.isin(repetidas[repetidas>1].index)].copy()
        pontos['rotulo']='Reincidência em dias distintos'
        camada(pontos,[236,84,68],23)
    if 'Pressões < 10' in camadas or 'Pressões ≥ 10' in camadas:
        try:
            med=mapeadas.copy()
            med['rotulo']=med.dia.dt.strftime('%d/%m/%Y')+' · '+med.mca.astype(str)+' mca'
            if 'Pressões < 10' in camadas:
                camada(med[med.mca<10],[249,155,20],27)
            if 'Pressões ≥ 10' in camadas:
                camada(med[med.mca>=10],[0,145,105],24)
            st.caption(f'Abaixo de 10 mca no mapa · {int((med.mca<10).sum())} · Sem localização · {len(val)-len(med)}')
        except Exception:
            st.warning('Medições do Módulo 1 indisponíveis nesta consulta.')
    lista=None
    for tipo,nome,cor in [('pocos','Poços',[150,83,211]),('loggers','Loggers',[0,140,180])]:
        if nome not in camadas and tipo=='pocos':
            continue
        cad=cadastro(tipo)
        if cad is None:
            continue
        cand=proximos(cad,centro if centro is not None else rec,cidade,raio)
        perto=cand[cand['Reclamações no raio']>0]
        if tipo=='loggers':
            lista=perto.sort_values('Reclamações no raio',ascending=False,kind='stable')
        if nome in camadas:
            if tipo=='loggers' and centro is not None:
                perto=perto[perto['Identificação'].isin([i['Identificação'] for i in sensores])]
            else:
                perto=perto.sort_values('Distância mínima (m)').head(3 if tipo=='loggers' else 1)
            pts=cad[cad.IDENTIFICACAO_ATIVO.isin(perto['Identificação']) & cad.MUNICIPIO.map(normalizar).eq(cidade)].copy()
            pts['rotulo']=nome+' · '+pts.IDENTIFICACAO_ATIVO.astype(str)
            pts=pts.rename(columns={'LATITUDE':'latitude','LONGITUDE':'longitude'})
            for c in ['latitude','longitude']:
                pts[c]=pd.to_numeric(pts[c].astype(str).str.replace(',','.',regex=False),errors='coerce')
            camada(pts.dropna(subset=['latitude','longitude']),cor,39)
    if zona and focos is not None:
        layers.insert(0,pdk.Layer('PolygonLayer',[{'poligono':limite(focos,zona)}],get_polygon='poligono',get_fill_color=[10,140,180,24],get_line_color=[10,140,180,210],stroked=True,line_width_min_pixels=2))
    if centro is not None and not zona:
        ponto=centro.assign(rotulo=f'Núcleo principal · {len(nucleo)} O.S. em 300 m')
        layers.append(pdk.Layer('ScatterplotLayer',ponto.to_dict('records'),get_position='[longitude, latitude]',get_fill_color=[0,155,192,45],get_line_color=[0,155,192],stroked=True,line_width_min_pixels=2,get_radius=300,pickable=True))
    ref=centro if centro is not None else (coords if len(coords) else mapeadas)
    view=pdk.ViewState(latitude=float(ref.latitude.median()),longitude=float(ref.longitude.median()),zoom=14 if centro is not None else 13)
    st.pydeck_chart(pdk.Deck(layers=layers,initial_view_state=view,tooltip={'text':'{rotulo}'}),height=320)
    st.caption('Até 3 loggers de referência e o poço mais próximo · Azul · O.S.  /  Laranja · abaixo de 10 mca  /  Turquesa · logger  /  Roxo · poço  /  Verde · 10 mca ou mais (opcional)  /  Vermelho · reincidência (opcional)')
    if lista is not None and len(lista):
        with st.expander('Consultar loggers no raio escolhido'):
            st.dataframe(lista.drop(columns='Reclamações no raio') if centro is not None else lista,hide_index=True)

def investigar():
    st.write('**A pressão cai nos dias de maior demanda?** Compare as leituras com as aferições de campo e com dias de referência.')
    if sensores:
        st.caption('Até três loggers em 1 km, priorizando o mais próximo e direções distintas quando disponíveis. Confirme o vínculo hidráulico antes de usar as leituras.')
        st.code('\n'.join(nome(i) for i in sensores),language=None)
        st.caption(' · '.join(f"{nome(i)} a {i['Distância mínima (m)']} m" for i in sensores))
    else:
        st.caption('Sem logger sugerido. Verifique a localização e o cadastro.')
    if not len(picos):
        st.caption('Sem aberturas no período para sugerir datas.')
        return
    st.caption('Dias com mais aberturas no foco ou, na ausência de foco, no recorte selecionado. O horário de abertura pode diferir do início da falha.')
    for dia,q in picos.items():
        aberturas=alvo[alvo.emitido_em.dt.date.eq(dia.date())].emitido_em
        hora=int(aberturas.dt.hour.value_counts().idxmax())
        t=dia+pd.Timedelta(hours=hora)
        st.write(f'**{dia:%d/%m} · {q} O.S.** · Pico de abertura às {hora:02d}h · Exportar de {t-pd.Timedelta(hours=2):%d/%m %Hh} até {t+pd.Timedelta(hours=3):%d/%m %Hh}')
    st.caption('Janela de duas horas antes e duas depois da hora de pico. Compare as leituras nas curvas de pressão.')
    if tem_acesso_modulo('4') and st.toggle('Abrir Análise de Comportamento de Logger'):
        from m8_comportamento_logger import exibir_comportamento
        exibir_comportamento()

def kpis(pares):
    for col,(label,value) in zip(st.columns(len(pares)),pares):
        col.caption(label)
        col.markdown(f'**{value}**')


def pressao_resumo():
    if not disponivel:
        st.caption(estado_m1)
    elif campo_local.empty:
        st.caption('Módulo 1 carregado · nenhuma aferição válida neste recorte.')
    else:
        st.markdown('**Pressão de campo · Módulo 1**')
        kpis([('Aferições',len(campo_local)),('Média',f'{val.mean():.1f} mca'),('Mediana',f'{val.median():.1f} mca'),('Abaixo de 10 mca',f'{len(baixa)} ({len(baixa)/len(val):.0%})')])
        st.caption(f'{campo_local.dia.min():%d/%m/%Y} a {campo_local.dia.max():%d/%m/%Y} · {estado_m1} · {len(mapeadas)} pontos com coordenadas válidas')


def demanda():
    if len(rec):
        turno=(rec.emitido_em.dt.hour//6).value_counts().reindex(range(4),fill_value=0)
        kpis([(t,f'{q} · {q/len(rec):.0%}') for t,q in zip(['00–06h','06–12h','12–18h','18–24h'],turno)])
        sequencia=int((s>0).groupby(s.eq(0).cumsum()).sum().max())
        kpis([('Aberturas por dia',f'{s.mean():.1f}'),('Maior sequência',f'{sequencia} dias'),('Dia predominante',semana[int(rec.emitido_em.dt.weekday.mode().iloc[0])]),('2ª faixa de pico',faixas[1] if len(faixas)>1 else '—')])
        st.caption('Faixas fixas de duas horas de abertura. Em empate, aparece a primeira faixa. O horário da falha pode ser anterior.')
        st.write(f"{resumo_rec(rec)['reincidentes']} matrículas com mais de uma O.S. · {reincidentes(rec)} em dias distintos")
    tabela=mensal(rec,campo_local,ev,inicio,fim)
    st.markdown('**Histórico mensal**')
    completos=tabela[~tabela['Mês'].str.endswith('*')]
    if len(completos):
        kpis([('Mais O.S. · meses completos',completos.loc[completos['O.S.'].idxmax(),'Mês'] if completos['O.S.'].max()>0 else '—'),('Mais eventos',completos.loc[completos.Eventos.idxmax(),'Mês'] if ev is not None and completos.Eventos.max()>0 else '—'),('Última variação mensal',completos.iloc[-1]['Variação O.S.'])])
    st.dataframe(tabela,hide_index=True,width='stretch')
    st.caption('* Período parcial. Variação somente entre meses completos consecutivos. Eventos pelo início. Média de pressão em campo.')
    if not bairro:
        tab=pd.concat([rec.bairro.value_counts().rename('Atual'),ant.bairro.value_counts().rename('Anterior')],axis=1).fillna(0).astype(int)
        if comparar:
            tab['Diferença']=tab.Atual-tab.Anterior
        else:
            tab=tab.drop(columns='Anterior')
        st.dataframe(tab.sort_values('Atual',ascending=False))
    with st.expander('Situação das O.S. e aberturas por hora'):
        st.dataframe(rec.status.value_counts())
        if len(rec):
            st.dataframe(pd.crosstab(rec.emitido_em.dt.weekday.map(dict(enumerate(semana))),rec.emitido_em.dt.hour).reindex(index=semana,columns=range(24),fill_value=0))


def hidraulica():
    if len(val):
        pressao_resumo()
        kpis([('Mínima',f'{val.min():.1f} mca'),('Máxima',f'{val.max():.1f} mca'),('Zero',f'{(val==0).sum()} · {(val==0).mean():.0%}'),('Dias com baixa',f'{dias_baixa}/{dias_med}')])
        st.write(f'{baixa.mat.nunique()} matrículas identificadas com baixa pressão em {campo_local.mat.nunique()} aferidas.')
        st.caption('Confiança parcial exige 5 aferições em 2 dias e 3 imóveis ou cobertura de pelo menos 2 dias de pico com leitura baixa nos loggers. Moderada exige baixa em 3 imóveis e em pelo menos 2 dias em comum com os loggers. Coincidência diária não comprova simultaneidade.')
        st.caption('Medições de atendimentos em campo. O percentual representa a amostra observada, sem estimar toda a rede.')
        g=campo_local.groupby(campo_local.dia.dt.strftime('%Y-%m')).mca
        st.dataframe(g.agg(['count','mean','median','min','max']).rename(columns={'count':'Aferições','mean':'Média','median':'Mediana','min':'Mínima','max':'Máxima'}).round(2))
        with st.expander('Aferições individuais · mca'):
            st.dataframe(campo_local[['dia','bairro','mca']].sort_values('dia',ascending=False),hide_index=True)
    else:
        pressao_resumo()
    if series:
        for k,d in series.items():
            criticas=d[d.pressao<10]
            if len(criticas):
                horas_baixas=criticas.groupby(criticas.data.dt.hour).data.agg(lambda t:t.dt.date.nunique())
                hora=int(horas_baixas.idxmax())
                st.caption(f'{k} · baixa em {quantidade(horas_baixas.max())} entre {hora:02d}h e {hora+1:02d}h. Avalie a cobertura das leituras antes de programar o campo.')
            st.markdown(f'**{k}**')
            kpis([('Leituras',len(d)),('Média',f'{d.pressao.mean():.1f} mca'),('Mínima',f'{d.pressao.min():.1f} mca'),('Abaixo de 10',f'{(d.pressao<10).mean():.0%}'),('Zeros',int((d.pressao==0).sum()))])
        fig=go.Figure()
        for k,d in series.items():
            ordenado=d.sort_values('data')
            cortes=ordenado.data.diff()>pd.Timedelta(minutes=30)
            x=[]; y=[]
            for i,t,q in zip(cortes,ordenado.data,ordenado.pressao):
                if i:
                    x.append(None); y.append(None)
                x.append(t); y.append(q)
            fig.add_scatter(x=x,y=y,mode='lines+markers',marker_size=3,name=k)
        fig.add_hline(y=10,line_dash='dot',line_color=vermelho)
        fig.update_yaxes(title='mca')
        mostrar(fig,325)
        st.caption('Linha pontilhada em 10 mca. Intervalos acima de 30 minutos interrompem a curva.')

def intervencoes():
    if ev is None:
        st.warning('Eventos indisponíveis.')
        return
    if ev.empty:
        st.caption('Sem intervenções não canceladas neste recorte.')
    else:
        universo=janelas(filtrar_eventos(eventos,inicio-timedelta(days=1),fim,cidade,None,bairros))
        d=ev.join(avaliar(ev,rec,inicio,fim,universo),on='id')
        d['horas']=(d.fim-d.inicio).dt.total_seconds()/3600
        d['Serviço']=d.servico.replace('','Sem tipo')
        d['Ativo']=d.ativo.map(normalizar)
        d=d.sort_values('inicio',ascending=False)
        kpis([('Eventos',len(d)),('Soma das durações',duracao(d.horas.sum(min_count=1))),('Dias de início',d.inicio.dt.date.nunique()),('Último início',d.inicio.max().strftime('%d/%m/%Y'))])
        st.caption(f'{d.horas.count()} durações válidas · {len(d)-len(identificados)} sem ativo identificado. Horas integrais, sujeitas a sobreposição.')
        def resumo_grupo(frame,col):
            tab=agrupado(frame,col)
            tab['Duração']=tab.pop('Horas').map(duracao)
            tab['Último']=tab['Último'].dt.strftime('%d/%m/%y')
            return tab
        st.markdown('**Tipos de evento**')
        st.dataframe(resumo_grupo(d,'Serviço'),hide_index=True,width='stretch')
        filtro=st.selectbox('Detalhar serviço',list(tipos.index),index=None,placeholder='Selecione para ver os registros')
        if filtro:
            tabela_eventos(d[d['Serviço'].eq(filtro)])
        if len(identificados):
            ativos=d[d.id.isin(identificados.id)]
            rank=resumo_grupo(ativos,'Ativo')
            nomes=ativos.set_index('Ativo').ativo.to_dict()
            rank['Ativo']=rank.Ativo.map(nomes)
            st.markdown('**Ativos com mais eventos**')
            todos=len(rank)>5 and st.toggle(f'Mostrar os {len(rank)} ativos')
            st.dataframe(rank if todos else rank.head(5),hide_index=True,width='stretch')
            st.caption('O.S. únicas durante as intervenções de cada linha. Uma mesma O.S. pode aparecer em grupos diferentes.')
            cod=st.selectbox('Consultar ativo',rank.Ativo.tolist(),index=None,placeholder='Selecione para abrir a ficha')
            if cod:
                sub=ativos[ativos.Ativo.eq(normalizar(cod))]
                intervalo=sub.inicio.sort_values().diff().dt.total_seconds().mean()/86400
                kpis([('Motivo principal',sub['Serviço'].mode().iloc[0]),('Duração média',duracao(sub.horas.mean())),('Maior duração',duracao(sub.horas.max())),('Intervalo médio',f'{intervalo:.1f} dias' if pd.notna(intervalo) else '—')])
                tabela_eventos(sub)
        st.markdown('**Demanda após a normalização prevista**')
        kpis([(nome,int(d.Comportamento.eq(nome).sum())) for nome in ['Redução','Estável','Aumento','Inconclusiva']])
        st.caption('Compara 3 h antes do início e 3 h após o prazo de normalização. Exige ao menos 3 O.S. somadas nas duas janelas, cobertura completa e ausência de sobreposição identificada. Não comprova recuperação hidráulica.')
        st.caption('Apenas janelas com demanda suficiente recebem classificação. A falta de término de outro evento é tratada como incerteza por 24 h.')
        op=st.selectbox('Conferir intervenção',d.id.tolist(),format_func=lambda k:str(k)+' · '+d.loc[d.id.eq(k),'Serviço'].iloc[0])
        linha=d[d.id.eq(op)].iloc[0]
        kpis([(k,'—' if pd.isna(linha[k]) else int(linha[k])) for k in ['Antes','Durante','Normalização','Depois']])
        st.caption(linha.Comportamento+' · '+(linha.Ressalva or 'janelas comparáveis')+' · Fim previsto da normalização '+(linha.ate.strftime('%d/%m %H:%M') if pd.notna(linha.ate) else 'indisponível'))
        tabela_eventos(d[d.id.eq(op)])
    if pocos and ev is not None and normalizar(pocos[0]['Identificação']):
        hist=filtrar_eventos(eventos,inicio,fim,cidade,None,bairros)
        ligados=hist[(~hist.cancelado)&hist.ativo.map(normalizar).eq(normalizar(pocos[0]['Identificação']))]
        st.caption(f"Poço mais próximo · {nome(pocos[0])} · {len(ligados)} eventos pelo código no município · {ligados.servico.map(normalizar).str.contains('MANUTEN').sum()} manutenções")
    if bairro and st.toggle('Consultar poços próximos'):
        cad=cadastro('pocos')
        if cad is not None:
            st.dataframe(proximos(cad,rec,cidade,st.slider('Raio (m)',250,2000,750,250)),hide_index=True)
    with st.expander('Histórico completo de eventos'):
        tabela_eventos((e if st.checkbox('Incluir cancelados') else ev).sort_values('inicio',ascending=False))


executivo()
st.markdown('#### Consultar evidências e histórico detalhado')
for chave,rotulo,render in [('hist','Comportamento da demanda',demanda),('hidro','Condição hidráulica',hidraulica),('plantas','Ativos e intervenções',intervencoes)]:
    bloco=st.expander(rotulo,key='ior_bloco_'+chave,on_change='rerun')
    if bloco.open:
        with bloco:
            render()
