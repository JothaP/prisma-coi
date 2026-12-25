"""IOR V0.5. Acesso experimental somente a administradores autorizados."""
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
from ior_dados import consultar_reclamacoes

st.set_page_config(page_title="IOR | PRISMA", layout="wide")
exigir_acesso_modulo("teste")
if st.session_state.get("perfil") != "admin":
    st.error("Nesta fase de testes, a IOR é restrita aos administradores.")
    st.stop()

if st.sidebar.button("Retornar ao Ambiente de Teste", width='stretch'):
    st.switch_page("pages/Ambiente_de_Teste_Central.py")

st.caption("PRISMA   /   Inteligência Operacional Regional   ·   V0.5")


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

st.sidebar.caption("01/08–25/12/2026 · Último dia parcial")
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
import pydeck as pdk


@st.cache_data(ttl=300,max_entries=5,show_spinner=False)
def ler_m1(cidade,inicio,fim):
    import json,gspread
    from google.oauth2.service_account import Credentials
    from historico_pressao_supabase import combinar_modulo1
    cred=Credentials.from_service_account_info(json.loads(st.secrets['gcp_json']),scopes=['https://www.googleapis.com/auth/spreadsheets.readonly'])
    ws=gspread.authorize(cred).open_by_key('15iN3YEGyxk3l1ZKaHJJp-BvTfVHqpd7gL1GX3RbAKUU').worksheet('baixa_pressao')

    return medicoes(combinar_modulo1(ws.get_all_values())[0],cidade,None,inicio,fim,territorial=True)


@st.cache_data(ttl=300,max_entries=6,show_spinner=False)
def territorial(dados,medidas,arquivo,de,ate):
    return calcular(dados,medidas,arquivo,de,ate)


def selecionar(zona):
    st.session_state.ior_zona=zona

    st.session_state.pop('ior_ficha',None)


def clique_mapa(key):
    objetos=st.session_state[key]['selection']['objects'].get('setores',[])
    if objetos:
        selecionar(objetos[0]['zona'])


def painel():
    global dados_setor,medidas_setor
    medidas=pd.DataFrame(columns=['latitude','longitude','dia','mca','mat','bairro'])
    medidas['dia']=pd.to_datetime(medidas.dia)
    disponivel=False
    if tem_acesso_modulo('1'):
        try:
            medidas=ler_m1(cidade,inicio,fim)
            disponivel=True
        except Exception:
            st.warning('Módulo 1 indisponível. A prioridade usa os demais indicadores. Nenhuma pressão foi presumida.')
    if disponivel and medidas.empty:
        st.caption('Sem aferições disponíveis para esta consulta.')
    with st.spinner('Localizando áreas prioritárias…'):
        z=territorial(base,medidas,eventos,inicio,fim)
    if z.empty:
        st.info('Nenhuma área atende aos critérios neste período. O resumo municipal continua disponível.')
        return None

    st.subheader(f'Teresina · {inicio:%d/%m} a {fim:%d/%m/%Y}')
    st.write(f'**{fmt(len(rec))}** O.S.   ·   **{int(z.emerge.sum()) if z.media7.notna().any() else "—"}** emergentes   ·   **{int(z.cronica.sum()) if n>=28 else "—"}** crônicas')
    modos={'Criticidade':'indice','Reclamações':'os','Baixa pressão':'baixas','Agravamento':'delta','Persistência':'dias','Emergentes':'recentes','Sem evento associado':'sem','Recuperação':'ant','Crônicas':'dias','Reincidência':'repetidas'}

    principais=['Criticidade','Reclamações','Baixa pressão','Emergentes']
    avancado=st.sidebar.toggle('Filtros avançados')
    modo=st.selectbox('Camada',list(modos) if avancado else principais,key='ior_modo',label_visibility='collapsed')
    todas=st.sidebar.toggle('Exibir todas as áreas no mapa')
    campo=modos[modo]
    filtro={'Emergentes':z.emerge,'Recuperação':z.recupera,'Crônicas':z.cronica}.get(modo,z[campo]>0)
    tab=z[filtro].sort_values([campo,'os'] if campo!='os' else ['os'],ascending=False)
    if modo=='Criticidade':
        tab=z.sort_values(['indice','os'],ascending=False)
    contexto=(inicio,fim,modo)
    if st.session_state.get('ior_contexto')!=contexto:
        selecionar(None)
        st.session_state.ior_contexto=contexto
    selecionada=st.session_state.get('ior_zona')
    if selecionada not in tab.index:
        selecionada=None

    if selecionada:
        dados_setor=z.loc[selecionada]
        medidas_setor=medidas[celulas(medidas).reindex(medidas.index).eq(selecionada)&(medidas.mca>=0)]
        return selecionada
    if tab.empty:
        st.info('Sem áreas elegíveis ou dados suficientes para esta visualização. Consulte os critérios abaixo.')
    else:
        pontos=[]
        maximo=max(1,tab[campo].max())

        visiveis=tab if todas else tab.head(20)
        for k,v in visiveis.iterrows():
            x,y=ponto(k)
            nivel=v[campo]/maximo
            cor=[0,156,135] if modo=='Recuperação' else [210,47,65] if nivel>=.75 else [238,139,40] if nivel>=.45 else [238,139,40] if nivel>=.2 else [57,129,212]
            pontos.append(dict(zona=k,x=x,y=y,cor=cor+[175],tamanho=105+95*nivel,
                borda=[10,30,60] if k==selecionada else [255,255,255],
                texto=f"{k} · {v['nome']}\n{v.perfil} · {v.os} O.S. · {v.dias} dias\n{modo} · {v[campo]:.0f}"))
        a,b=st.columns([2,1])
        with a:
            x,y=ponto(selecionada) if selecionada else (-42.80,-5.09)
            layer=pdk.Layer('ScatterplotLayer',pontos,id='setores',get_position='[x,y]',get_radius='tamanho',get_fill_color='cor',get_line_color='borda',stroked=True,line_width_min_pixels=1,radius_min_pixels=5,pickable=True,auto_highlight=True)
            key=f'ior_mapa_{inicio}_{fim}_{modo}_{selecionada}'
            st.pydeck_chart(pdk.Deck(layers=[layer],map_style="light",initial_view_state=pdk.ViewState(longitude=x,latitude=y,zoom=14 if selecionada else 10.6),tooltip={'text':'{texto}'}),key=key,on_select=lambda:clique_mapa(key),height=425)

            st.caption(f'{len(visiveis)} de {len(tab)} áreas · intensidade relativa à camada selecionada')
        with b:
            st.markdown('**Prioridades**')
            lista=tab if st.checkbox('Ver todas as áreas') else tab.head(5)
            with st.container(height=390,border=False):
                for ordem,(k,v) in enumerate(lista.iterrows(),1):
                    st.button(f"{ordem:02d}   {v['nome'][:36]}   ·   {v[campo]:.0f}",key='zona_'+k,on_click=selecionar,args=(k,),width='stretch')
                    st.caption(f'{v.perfil} · {v.os} O.S. em {v.dias} dias')
    with st.expander('Critérios experimentais e cobertura'):

        st.caption(f'{int(z.recupera.sum()) if comparar else "—"} em recuperação · {int(z.recorrente.sum()) if len(medidas) else "—"} com baixa recorrente')
        st.write('Células fixas de 400 × 400 m, independentes de bairros. Cada ponto representa o centro de uma célula. Um foco pode atravessar sua borda. Entram células com 3 matrículas, baixa pressão ou volume anterior relevante.')
        st.write('Emergente · 7 dias completos contra a média semanal dos 28 anteriores. Mínimo de 5 O.S., 3 matrículas, 2 dias, dobro da média e 3 O.S. adicionais. Crônica · O.S. em metade dos dias ou mais, com 3 matrículas e período de pelo menos 28 dias. Recuperação · queda de pelo menos 40% e 3 O.S. sobre 5 ou mais anteriores. As categorias podem se sobrepor.')
        st.write('Prioridade de 0 a 100 · baixa pressão 25%, persistência 20%, crescimento e volume territorial 15% cada, O.S. sem evento identificado e dias de baixa 10% cada, reincidência 5%. Pesos disponíveis são recalculados. Baixa abaixo de 10 mca só pontua com 5 medições em 2 dias e 3 imóveis. Recorrência exige baixa em 2 dias e 3 imóveis. As aferições refletem os atendimentos realizados.')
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
    grade=celulas(base).reindex(base.index)
    rec=rec[grade.loc[rec.index].eq(zona)]
    prev=ant[grade.loc[ant.index].eq(zona)]
    s=serie(rec,inicio,fim)
    p=serie(prev,anterior,inicio-timedelta(days=1))
    locais=set(base.loc[grade.eq(zona),'bairro'].map(normalizar))
    bairro='Setor '+zona
    if e_geral is not None:
        e=e_geral[e_geral.bairros_reconhecidos.map(lambda bs:bool(bs & locais)).astype(bool)].copy()
        ev=janelas(e)

def panorama():
    st.session_state.ior_municipal=False
    selecionar(None)
    st.session_state['ior_bairro']=''

st.button('← Panorama territorial',on_click=panorama)
titulo=dados_setor['nome'] if zona else (bairro or cidade).title()
st.subheader(f'{titulo} · {inicio:%d/%m} a {fim:%d/%m/%Y}')
if zona:
    st.caption(f'{dados_setor.perfil} · Prioridade {dados_setor.indice}/100 · Eventos abrangem os bairros associados ao setor.')
if comparar:
    st.caption(f'Comparação com {anterior:%d/%m/%Y} a {inicio-timedelta(days=1):%d/%m/%Y} · Todas as O.S. abertas, inclusive canceladas')
else:
    st.caption('Comparação indisponível por histórico anterior insuficiente ou último dia parcial (25/12).')

def foco_principal():
    """Busca a maior vizinhança de 300 m entre pontos de O.S. georreferenciadas."""
    if zona:
        x,y=ponto(zona)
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
sensores=[v for v in proximidade('loggers') if v['Distância mínima (m)']<=1000][:3]
alvo=nucleo if nucleo is not None else rec
picos=serie(alvo,inicio,fim)
picos=picos[picos>0].nlargest(3)
datas=', '.join(x.strftime('%d/%m') for x in picos.index) or 'Consultar o período das aferições'
tipos=ev.servico.replace('','Sem tipo').value_counts() if ev is not None else None
identificados=ev[~ev.ativo.map(normalizar).isin(['','ATIVO NAO INFORMADO','NAO INFORMADO','N A'])] if ev is not None else None
ranking=identificados.ativo.value_counts() if identificados is not None else None

def resumo_detalhado():
    titulo='Sem comparação disponível'
    if comparar:
        titulo=('Mais reclamações' if len(rec)>len(prev) else 'Menos reclamações' if len(rec)<len(prev) else 'Mesmo volume de reclamações')
        titulo+=f' · {fmt(len(prev))} → {fmt(len(rec))} O.S.'
        if len(prev):
            titulo+=f' ({(len(rec)/len(prev)-1)*100:+.1f}%)'.replace('.',',')
    if not len(rec):
        titulo='Nenhuma reclamação no recorte'
    st.markdown('### '+titulo)
    cols=st.columns(4)
    cols[0].metric('Reclamações',fmt(len(rec)),chart_data=s.tolist() if n>1 else None,chart_type='bar',border=True)
    cols[1].metric('Dias com O.S.',f'{(s>0).sum()} de {n}',border=True)
    cols[2].metric('Matrículas distintas',fmt(resumo_rec(rec)['matriculas']),border=True)
    cols[3].metric('Eventos não cancelados',fmt(len(ev)) if ev is not None else '—',border=True)
    if len(rec):
        st.caption(f'Pico de {s.max()} O.S. em {s.idxmax():%d/%m} · {s.tail(7).sum()} nos últimos {min(7,n)} dias · Média diária de {s.mean():.1f} · {reincidentes(rec)} matrículas em dias distintos')
    a,b,c=st.columns(3)
    with a.container(border=True):
        st.caption('MAIOR CONCENTRAÇÃO' if bairro else 'MAIOR VOLUME')
        if zona:
            st.subheader(f"{len(rec)} O.S.")
            st.caption("Célula territorial de 400 m de lado")
        elif nucleo is not None:
            st.subheader(f'{len(nucleo)} O.S. · {len(nucleo)/len(rec):.0%}')
            st.write(f'{nucleo.emitido_em.dt.date.nunique()} dias em um raio de 300 m')
            st.caption("Pelo menos três matrículas distintas · ver mapa")
        elif bairro:
            st.write('Sem núcleo com três matrículas em 300 m.')
        elif len(rec):
            st.subheader(rec.bairro.value_counts().index[0].title())
            st.write(f'{rec.bairro.value_counts().iloc[0]} reclamações')
    with b.container(border=True):
        st.caption('POÇO MAIS PRÓXIMO' if pocos else 'ATIVO MAIS CITADO')
        if pocos:
            item=pocos[0]
            st.subheader(nome(item))
            st.write(f"{item['Distância mínima (m)']} m do centro do núcleo")
            if eventos is not None and normalizar(item['Identificação']):
                historico=filtrar_eventos(eventos,inicio,fim,cidade,None,bairros)
                vinculados=historico[(~historico.cancelado)&historico.ativo.map(normalizar).eq(normalizar(item['Identificação']))]
                manut=vinculados.servico.map(normalizar).str.contains('MANUTEN').sum()
                st.caption(f'{len(vinculados)} eventos pelo código no município · {manut} manutenções')
        elif ranking is not None and len(ranking) and ranking.iloc[0]>1:
            st.subheader(ranking.index[0])
            st.write(f'{ranking.iloc[0]} eventos no recorte')
        else:
            st.write('Sem ativo recorrente identificado.' if ev is not None else 'Eventos indisponíveis.')
    with c.container(border=True):
        st.caption('EVENTO MAIS FREQUENTE')
        if tipos is not None and len(tipos):
            st.markdown('**'+str(tipos.index[0])+'**')
            st.progress(float(tipos.iloc[0]/len(ev)))
            st.caption(f'{tipos.iloc[0]} de {len(ev)} eventos · {len(ev)-len(identificados)} sem ativo informado')
        else:
            st.write('Sem eventos identificados.' if ev is not None else 'Histórico indisponível.')


def reincidentes(df):
    return int((df[df.matricula.fillna('').ne('')].assign(dia=df.emitido_em.dt.date).groupby('matricula').dia.nunique()>1).sum())




def duracao(h):
    if pd.isna(h):
        return '—'
    horas,minutos=divmod(round(h*60),60)
    return f'{horas}h{minutos:02d}'


def preparar():
    esquerda,direita=st.columns([1.6,1])
    with esquerda:
        if centro is not None:
            lat,lon=centro.iloc[0][['latitude','longitude']]
            layers=[]
            locais=coordenadas_validas(alvo,cidade).round(5).drop_duplicates()
            if len(locais):
                layers.append(pdk.Layer('ScatterplotLayer',locais.to_dict('records'),get_position='[longitude,latitude]',get_radius=15,radius_min_pixels=3,get_fill_color=[29,90,218,125]))
            cad=cadastro('loggers')
            if sensores and cad is not None:
                pins=[]
                for item in sensores:
                    subset=cad[(cad.IDENTIFICACAO_ATIVO.astype(str).str.strip()==item['Identificação']) & cad.MUNICIPIO.map(normalizar).eq(cidade)]
                    if 'ID_LOGGER' in subset and item['ID de origem']:
                        subset=subset[subset.ID_LOGGER.astype(str).str.strip()==item['ID de origem']]
                    if len(subset)==1:
                        row=subset.iloc[0]
                        pins.append(dict(x=float(str(row.LONGITUDE).replace(',','.')),y=float(str(row.LATITUDE).replace(',','.')),nome=nome(item)))
                layers.append(pdk.Layer('ScatterplotLayer',pins,get_position='[x,y]',get_fill_color=[0,145,121],get_radius=40,radius_min_pixels=7))
                layers.append(pdk.Layer('TextLayer',pins,get_position='[x,y]',get_text='nome',get_pixel_offset=[0,-17],get_size=14,get_color=[12,41,73],background=True,get_background_color=[255,255,255,220]))
            st.pydeck_chart(pdk.Deck(layers=layers,map_style='light',initial_view_state=pdk.ViewState(latitude=float(lat),longitude=float(lon),zoom=12.9)),height=390)
            st.caption('Azul · locais de reclamação   /   Verde · loggers sugeridos por proximidade')
        else:
            st.info('Sem núcleo de três matrículas em 300 m. É possível prosseguir com os registros do bairro.')
    with direita:
        st.markdown('#### Preparar investigação')
        st.write(f'{len(rec)} O.S. · {len(ev) if ev is not None else "—"} eventos · {len(sensores)} loggers próximos')
        st.caption('Dias prioritários · '+datas)
        if zona:
            st.caption(f'{dados_setor.leituras} aferições de campo · {dados_setor.baixas} abaixo de 10 mca' if dados_setor.leituras else 'Sem aferições de campo disponíveis')
        if sensores:
            for item in sensores:
                st.write(f"**{nome(item)}** · {item['Distância mínima (m)']} m")
            st.code('\n'.join(nome(i) for i in sensores),language=None)
        else:
            st.caption('Sem logger elegível identificado em até 1 km.')
        st.caption('Confirme o vínculo hidráulico antes de interpretar as pressões.')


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
            st.session_state.ior_lote_id=st.session_state.get('ior_lote_id',0)+1
            st.rerun()
    except Exception:
        st.warning('Confira o formato dos históricos.')
        return dados_validos
    if falhas:
        st.warning('Parte dos arquivos não pôde ser lida.')
    ids={normalizar(v) for i in sensores for v in (nome(i),i['ID de origem']) if v}
    sugeridos=[k for k in cat if normalizar(k) in ids][:5]
    for k in st.multiselect('Confirmar equipamentos para o parecer',list(cat),default=sugeridos,max_selections=5,key='ior_ids_'+str(contexto_ficha)):
        try:
            d=extrair_historico(cat[k],None if k.startswith('Arquivo: ') else k)[0].copy()
            if d.data.dt.tz is not None:
                d['data']=d.data.dt.tz_convert(FUSO).dt.tz_localize(None)
            d=d[d.data.dt.date.between(inicio,fim)].dropna(subset=['pressao'])
            if d.empty:
                st.warning(f'{k} sem leituras no período.')
                continue
            dados_validos[k]=d
            cobertura=d.data.dt.normalize().isin(picos.index)
            st.caption(f'{k} · {len(d)} leituras · {d.data.dt.date.nunique()} dias · {d.loc[cobertura,"data"].dt.date.nunique()}/{len(picos)} dias de pico · média {d.pressao.mean():.1f} mca')
        except Exception:
            st.warning(f'Não foi possível validar {k}.')
    return dados_validos


def executivo():
    delta=None
    if comparar:
        delta=f'{(len(rec)/len(prev)-1)*100:+.1f}%'.replace('.',',') if len(prev) else f'{len(rec)} novas'
    titulo='Demanda no período'
    if comparar:
        titulo='Aumento das reclamações' if len(rec)>len(prev) else 'Redução das reclamações' if len(rec)<len(prev) else 'Mesmo volume de reclamações'
    st.subheader(titulo)
    cards=st.columns(4)
    cards[0].metric('Reclamações',fmt(len(rec)),delta,delta_color='inverse')
    cards[1].metric('Dias com O.S.',f'{(s>0).sum()} de {n}')
    cards[2].metric('Eventos',len(ev) if ev is not None else '—')
    cards[3].metric('Ativos identificados',identificados.ativo.map(normalizar).nunique() if ev is not None else '—')
    partes=[]
    if comparar:
        partes.append(f'{len(prev)} → {len(rec)} O.S.')
    if len(rec):
        partes.append(f'Pico de {s.max()} em {s.idxmax():%d/%m}')
    if tipos is not None and len(tipos):
        partes.append(f'{tipos.index[0]} em {tipos.iloc[0]} de {len(ev)} eventos')
    if series:
        leituras=pd.concat(series.values())
        lote=leituras[leituras.data.dt.normalize().isin(picos.index)] if len(picos) else leituras
        if len(lote):
            partes.append(f'{(lote.pressao<10).sum()} de {len(lote)} leituras abaixo de 10 mca '+('nos dias de pico' if len(picos) else 'no período'))
        else:
            partes.append('Sem cobertura dos dias de pico. Verifique '+datas)
    elif len(rec):
        partes.append('Verifique a pressão em '+datas)
    if partes:
        st.info('**Parecer '+('com loggers' if series else 'preliminar')+'** · '+'. '.join(x.rstrip('.') for x in partes)+'.')
    a,b=st.columns([1.45,1])
    with a:
        st.markdown('#### Evolução das reclamações')
        fig=go.Figure(go.Bar(x=s.index,y=s.values,marker_color=azul,name='O.S.'))
        if n>=7:
            fig.add_scatter(x=s.index,y=s.rolling(7).mean(),line=dict(color=ciano,width=3),mode='lines',name='Média de 7 dias')
        mostrar(fig,215)
    with b:
        st.markdown('#### Evidências')
        st.write(f"{resumo_rec(rec)['matriculas']} matrículas · {reincidentes(rec)} com O.S. em dias distintos")
        if pocos:
            st.write(f"Poço mais próximo · **{nome(pocos[0])}** a {pocos[0]['Distância mínima (m)']} m")
        if ranking is not None and len(ranking) and ranking.iloc[0]>1:
            st.write(f'Ativo recorrente · **{ranking.index[0]}** em {ranking.iloc[0]} eventos')
        if zona and dados_setor.leituras:
            st.write(f'{dados_setor.baixas}/{dados_setor.leituras} aferições de campo abaixo de 10 mca')
        if series:
            st.write(f'{len(series)} históricos · {leituras.data.dt.date.nunique()} dias com leituras')
        st.caption('Proximidade e coincidência temporal não comprovam causa.')
    if ev is None:
        st.warning('Histórico de eventos indisponível.')
        return
    if ev.empty:
        st.caption('Nenhum evento não cancelado identificado neste recorte.')
        return
    d=identificados.copy()
    d['codigo']=d.ativo.map(normalizar)
    d['horas']=(d.fim-d.inicio).dt.total_seconds()/3600
    rank=d.groupby('codigo').agg(Ativo=('ativo','first'),Eventos=('id','nunique'),Duração=('horas',lambda v:duracao(v.sum(min_count=1))),Último=('inicio','max')).sort_values(['Eventos','Último'],ascending=False)
    rank['Último']=rank['Último'].dt.strftime('%d/%m/%y')
    horas=(ev.fim-ev.inicio).dt.total_seconds()/3600
    st.markdown('#### Intervenções no período')
    st.caption(f'Duração acumulada · {duracao(horas.sum(min_count=1))} em {horas.count()} eventos com duração válida · {ev.inicio.dt.date.nunique()} dias de início · último em {ev.inicio.max():%d/%m/%Y} · {len(ev)-len(d)} sem ativo identificado')
    esquerda,direita=st.columns(2)
    with esquerda:
        st.markdown('**Tipos de evento**')
        top=tipos.head(5).iloc[::-1]
        fig=go.Figure(go.Bar(y=top.index,x=top.values,text=top.values,textposition='outside',cliponaxis=False,orientation='h',marker_color=ciano))
        fig.update_xaxes(visible=False,range=[0,top.max()*1.2])
        mostrar(fig,210)
        with st.expander('Consultar por serviço'):
            escolha=st.selectbox('Serviço',tipos.index,format_func=lambda x:f'{x} ({tipos[x]})')
            tabela_eventos(ev[ev.servico.replace('','Sem tipo').eq(escolha)].sort_values('inicio',ascending=False))
    with direita:
        st.markdown('**Ativos com mais eventos**')
        if len(rank):
            selecao=st.dataframe(rank.head(5),hide_index=True,width='stretch',selection_mode='single-row',on_select='rerun',key='ior_top_'+str(contexto_ficha))
            if selecao.selection.rows:
                escolhido=rank.index[selecao.selection.rows[0]]
                tabela_eventos(d[d.codigo.eq(escolhido)].sort_values('inicio',ascending=False))
            with st.expander(f'Consultar os {len(rank)} ativos e seus registros'):
                st.dataframe(rank,hide_index=True)
                k=st.selectbox('Código do ativo',rank.index,format_func=lambda k:rank.loc[k,'Ativo'])
                tabela_eventos(d[d.codigo.eq(k)].sort_values('inicio',ascending=False))
        else:
            st.caption('Nenhum código de ativo identificado.')
    st.caption('Duração integral por evento. Períodos simultâneos podem se sobrepor. Eventos incluem falhas de energia e outras ocorrências.')
    if len(rec):
        janela=janelas(filtrar_eventos(eventos,inicio-timedelta(days=1),fim,cidade,None,bairros))
        valores,_=associar(rec,janela)
        st.markdown('#### Reclamações e intervenções')
        fig=go.Figure()
        for label,q,cor in zip(['Sem evento identificado','Inconclusivas','Normalização','Intervenção'],valores,[azul,'#96A2B5',ciano,roxo]):
            fig.add_bar(x=[int(q)],y=['O.S.'],orientation='h',name=f'{label} · {q}',marker_color=cor,text=[f'{q/len(rec):.0%}' if q/len(rec)>.08 else ''])
        fig.update_layout(barmode='stack')
        fig.update_xaxes(visible=False)
        mostrar(fig,145)
        st.caption(f'{valores[2]+valores[3]} de {len(rec)} O.S. coincidiram com intervenções ou normalização prevista. Cada O.S. entra uma vez.')
    with st.expander('Histórico completo e evolução mensal'):
        mensal=ev.groupby(ev.inicio.dt.strftime('%Y-%m')).size()
        mostrar(go.Figure(go.Bar(x=mensal.index,y=mensal.values,text=mensal.values,marker_color=azul)),200)
        st.caption('Por mês de início. O primeiro e o último mês podem ser parciais.')
        tabela_eventos(ev.sort_values('inicio',ascending=False))

contexto_ficha=(st.session_state.get('prisma_usuario_id'),bairro,inicio,fim)
if st.session_state.get('ior_contexto_ficha')!=contexto_ficha:
    st.session_state.ior_contexto_ficha=contexto_ficha
    st.session_state.pop('ior_ficha',None)
if not st.session_state.get('ior_ficha'):
    if bairro:
        preparar()
    series=importar()
    if st.button('Gerar diagnóstico',type='primary',disabled=not bool(series)):
        st.session_state.ior_ficha={'series':series}
        st.rerun()
    if st.button('Continuar sem loggers',type='secondary' if series else 'primary'):
        st.session_state.ior_ficha={'series':{}}
        st.rerun()
    st.stop()
series=st.session_state.ior_ficha['series'] if tem_acesso_modulo('4') else {}
if st.button('Revisar loggers'):
    st.session_state.pop('ior_ficha',None)
    st.rerun()
executivo()
with st.expander('Fundamentação e indicadores detalhados'):
    resumo_detalhado()
    if zona:
        v=dados_setor
        local=medidas_setor
        if pd.notna(v.media7):
            st.caption(f'{v.recentes} O.S. nos 7 dias completos · referência de {v.media7:.1f} por semana nos 28 dias anteriores')
        if v.leituras:
            st.info(f'{v.baixas} de {v.leituras} aferições abaixo de 10 mca ({v.freq:.0%}) · {v.zeros} zeros · mediana {v.mediana:.1f} mca · baixa em {v.dbaixa} de {v.dmed} dias aferidos e {v.imbaixo} imóveis identificados.')
            if not v.recorrente:
                st.caption('Recorrência hidráulica não demonstrada com a amostra disponível.')

            st.dataframe(local.groupby(local.dia.dt.strftime('%Y-%m')).mca.agg(['count','mean','median','min','max']).round(2))
        else:
            st.caption('Sem medições de campo válidas.')
    for k,d in series.items():
        st.write(f'{k} · {len(d)} leituras · média {d.pressao.mean():.1f} mca · mínima {d.pressao.min():.1f} mca · {(d.pressao==0).sum()} zeros')
def evolucao():
    def variacao(a,b):
        if comparar:
            return (f'{100*(a-b)/b:+.1f}%'.replace('.',',') if b else f'{a-b:+} O.S.').replace('+0.0%', '0%')

    def reincidentes(df):
        return int((df[df.matricula.fillna('').ne('')].assign(dia=df.emitido_em.dt.date).groupby('matricula').dia.nunique()>1).sum())

    cols=st.columns(5)
    for col,(nome,v,antes,formato) in zip(cols,[
        ('Reclamações',len(rec),len(prev),fmt),('Dias com O.S.',int((s>0).sum()),int((p>0).sum()),lambda x:f'{x}/{n}'),
        ('Média diária',s.mean(),p.mean(),lambda x:f'{x:.1f}'.replace('.',',')),
        ('Pico diário',int(s.max()),int(p.max()),fmt),('Matrículas distintas',rec.matricula.replace('',None).nunique(),prev.matricula.replace('',None).nunique(),fmt)]):
        col.metric(nome,formato(v),variacao(v,antes) if antes else (f'{v-antes:+g}' if comparar else None),delta_color='inverse',border=True)
    st.subheader('A demanda está aumentando?')
    ref = p.mean() if comparar else s.mean()
    limite = max(1,(p if comparar else s).quantile(.95))
    fig=go.Figure(go.Bar(x=s.index,y=s.values,name='O.S. diárias',marker_color=np.where(s>limite,vermelho,azul).tolist()))
    if n>=7:
        fig.add_scatter(x=s.index,y=s.rolling(7).mean(),mode='lines',line=dict(color=ciano,width=3),name='Média de 7 dias')
    fig.add_scatter(x=s.index,y=[ref]*n,mode='lines',line=dict(dash='dot',color='#999999'),name='Média anterior' if comparar else 'Média do recorte')
    if bairro and ev is not None:
        fig.update_xaxes(type='date')
        for row in ev.dropna(subset=['fim']).itertuples():
            fig.add_vrect(x0=max(row.inicio.tz_localize(None),s.index.min()),x1=min(row.fim.tz_localize(None),s.index.max()+pd.Timedelta(days=1)),fillcolor=roxo,opacity=.16,line_width=0)
    mostrar(fig)
    st.caption('Vermelho acima do percentil 95 da referência, com mínimo de 2 O.S. por dia. Faixas roxas indicam intervenções com término registrado no bairro.')
    if not bairro:
        st.subheader('Onde a demanda mudou?')
        tab=pd.concat([rec.bairro.value_counts().rename('Atual'),ant.bairro.value_counts().rename('Anterior')],axis=1).fillna(0).astype(int)
        if ev is not None:
            tab['Eventos']=pd.Series([b for bs in ev.bairros_reconhecidos for b in bs],dtype=str).value_counts().reindex(tab.index,fill_value=0)
            st.caption(f'{len(ev)} eventos de abastecimento não cancelados · {sum(~ev.bairros_reconhecidos.map(bool))} sem localidade reconhecida')
        if comparar:
            tab['Variação em O.S.']=tab.Atual-tab.Anterior
        else:
            tab=tab.drop(columns='Anterior')
        ordem=st.radio('Ordenar por',list(tab.columns),horizontal=True,index=len(tab.columns)-1 if comparar else 0)
        top=tab.nlargest(12,ordem).iloc[::-1]
        mostrar(go.Figure(go.Bar(x=top[ordem],y=top.index,orientation='h',marker_color=azul,text=top[ordem])),400)
        with st.expander('Todas as localidades'):
            st.dataframe(tab.sort_values(ordem,ascending=False))
    else:
        st.subheader('Quando as reclamações se concentram?')
        calendario=pd.DataFrame({'dia':s.index,'q':s.values})
        calendario['semana']=(s.index-pd.to_timedelta(s.index.weekday,unit='D'))
        calendario['ds']=s.index.weekday
        matriz=calendario.pivot(index='semana',columns='ds',values='q').reindex(columns=range(7))
        horas=pd.crosstab(rec.emitido_em.dt.weekday,rec.emitido_em.dt.hour).reindex(index=range(7),columns=range(24),fill_value=0)
        for col,titulo,z,x,y in [(st.columns(1)[0],'O.S. por dia · semanas iniciadas em',matriz,semana,matriz.index.strftime('%d/%m')),
                                 (st.columns(1)[0],'O.S. por hora de abertura',horas,list(range(24)),semana)]:
            with col:
                st.caption(titulo)
                mapa=go.Figure(go.Heatmap(z=z.to_numpy(),x=x,y=y,zmin=0,zmax=max(1,z.max().max()),colorscale=['#E1EBF6','#25B9B2','#F1AE42',vermelho],hoverongaps=False,texttemplate='%{z:.0f}',showscale=False))
                mapa.update_yaxes(autorange='reversed',type='category')
                mostrar(mapa,max(235,len(z)*30+50))
        st.caption('Células vazias ficam fora do período. As cores são relativas ao maior valor de cada quadro. Abertura da O.S. pode ocorrer após o início da falha.')

def intervencoes():
    if tipos is not None:
        st.dataframe(tipos.rename_axis('Serviço').reset_index(name='Eventos'),hide_index=True)
    if ev is not None and len(rec):
        st.subheader('Quais reclamações coincidem com eventos?')
        janela = janelas(filtrar_eventos(eventos,inicio-timedelta(days=1),fim,cidade,None,bairros))
        valores,_=associar(rec,janela)
        fig=go.Figure()
        for label,q,cor in zip(['Sem evento identificado','Inconclusiva','Normalização prevista','Intervenção'],valores,[azul,'#939DAA',ciano,roxo]):
            fig.add_bar(x=[int(q)],y=['O.S.'],orientation='h',name=f'{label} · {q}',marker_color=cor,text=[f'{q/len(rec):.0%}' if q/len(rec)>.06 else ''])
        fig.update_layout(barmode='stack')
        fig.update_xaxes(visible=False)
        mostrar(fig,180)
        st.caption('Cada O.S. conta uma vez. Intervenção prevalece sobre normalização prevista. Sem área reconhecida, a coincidência temporal é inconclusiva. Sem término, avalia-se a incerteza até o fim do dia de início. A associação não comprova causa.')
    with st.expander('Situação das O.S. e reincidência'):
        st.write(f"{resumo_rec(rec)['reincidentes']} matrículas com duas ou mais O.S. · {reincidentes(rec)} em dias diferentes")
        st.dataframe(rec.status.value_counts())

def ativos():
    if bairro and st.toggle('Consultar poços próximos'):
        cad=cadastro('pocos')
        if cad is not None:
            st.dataframe(proximos(cad,rec,cidade,st.slider('Raio (m)',250,2000,750,250)),hide_index=True)
    if ev is None:
        st.warning('Eventos indisponíveis.')
        return
    d=ev.copy()
    d['codigo']=d.ativo.map(normalizar)
    ausente=d.codigo.isin(['','ATIVO NAO INFORMADO','NAO INFORMADO','N A'])
    st.caption(f'{len(d)} eventos · {ausente.sum()} sem identificação, fora do ranking · {d.fim.isna().sum()} sem duração válida')
    d=d[~ausente].copy()
    if d.empty:
        st.info('Sem ativos identificados no recorte.')
        return
    d['OS']=associar(rec,d)[1]
    d['horas']=(d.fim-d.inicio).dt.total_seconds()/3600
    rank=d.groupby('codigo').agg(Ativo=('ativo','first'),Eventos=('id','size'),Dias=('inicio',lambda v:v.dt.date.nunique()),
        Horas=('horas',lambda v:v.sum(min_count=1)),Coincidências=('OS',lambda v:v.sum(min_count=1)),Durações=('horas','count')).round(2)
    rank['Coincidências']=pd.to_numeric(rank['Coincidências'],errors='coerce').astype(float)
    cad=cadastro('pocos')
    if cad is not None:
        rank['Cadastro de poços']=np.where(rank.index.isin(cad.IDENTIFICACAO_ATIVO.map(normalizar)),'Sim','Sem correspondência')
    ordem=st.radio('Comparar ativos por',['Eventos','Dias','Horas','Coincidências'],horizontal=True)
    top=rank.dropna(subset=[ordem]).nlargest(12,ordem).iloc[::-1]
    if top.empty:
        st.info('Sem valores válidos para este indicador.')
    else:
        mostrar(go.Figure(go.Bar(y=top.Ativo,x=top[ordem],orientation='h',text=top[ordem],marker_color=roxo)),365)
    st.subheader('Frequência e duração acumulada')
    m=rank.dropna(subset=['Horas']).copy()
    if len(m):
        m['peso']=m.Coincidências.fillna(0)+1
        x,y=m.Eventos.median(),m.Horas.median()
        m['Perfil']=np.select([(m.Eventos>x)&(m.Horas>y),m.Eventos>x,m.Horas>y],['Ambas acima','Mais frequente','Maior duração'],default='Até a mediana')
        fig=px.scatter(m,x='Eventos',y='Horas',size='peso',color='Perfil',hover_name='Ativo',hover_data={'peso':False,'Coincidências':True,'Durações':True},color_discrete_map={'Ambas acima':vermelho,'Mais frequente':'#F4A449','Maior duração':roxo,'Até a mediana':azul})
        fig.add_vline(x=x,line_dash='dot',line_color='#999999')
        fig.add_hline(y=y,line_dash='dot',line_color='#999999')
        mostrar(fig,410)
    st.caption('Linhas indicam medianas do recorte. Bolhas maiores representam mais coincidências. Tamanho mínimo inclui ausência de dados. Horas somam intervenções completas com término válido. Sobreposições podem repetir O.S. e horas.')
    with st.expander('Tabela de ativos'):
        st.dataframe(rank.sort_values(ordem,ascending=False),hide_index=True)
    escolha=st.selectbox('Detalhar ativo',rank.sort_values(ordem,ascending=False).index,format_func=lambda k:rank.loc[k,'Ativo'])
    sel=d[d.codigo.eq(escolha)].sort_values('inicio')
    intervalo=sel.inicio.diff().dt.total_seconds().mean()/86400
    st.caption(f"Último início em {sel.inicio.max():%d/%m/%Y}" + (f" · Intervalo médio de {intervalo:.1f} dias" if pd.notna(intervalo) else ''))
    mensal=sel.groupby(sel.inicio.dt.strftime('%Y-%m')).size()
    mostrar(go.Figure(go.Bar(x=mensal.index,y=mensal.values,text=mensal.values,marker_color=azul)),210)
    st.dataframe(sel.servico.value_counts())
    with st.expander('Intervenções e áreas informadas'):
        tabela_eventos(sel.iloc[::-1])


def tempo():
    st.subheader('Reclamações, intervenções e pressão')
    fig=make_subplots(rows=2+len(series),cols=1,shared_xaxes=True,vertical_spacing=.06)
    fig.add_bar(x=s.index+pd.Timedelta(hours=12),y=s.values,width=80000000,marker_color=azul,name='O.S. diárias',row=1,col=1)
    fig.update_yaxes(title_text='O.S.',row=1,col=1)
    if ev is not None:
        tr=ev.sort_values('inicio')
        if not len(tr):
            st.caption('Nenhuma intervenção identificada para o recorte.')
        if len(tr)>20:
            st.caption('Faixas dos 20 eventos mais recentes. Reduza o período ou selecione um bairro para detalhar.')
        for i,row in enumerate(tr.tail(20).itertuples()):
            ini=row.inicio.tz_localize(None)
            label=f'{i+1} · {row.ativo or "Sem código"}'
            for a,b,cor,nome in [(ini,row.fim,roxo,'Intervenção'),(row.fim,row.ate,ciano,'Normalização prevista')]:
                if pd.isna(a):
                    continue
                a=pd.Timestamp(a).tz_localize(None)
                b=pd.Timestamp(b).tz_localize(None) if pd.notna(b) else a
                fig.add_scatter(x=[a,b],y=[label,label],mode='lines+markers',line=dict(color=cor,width=7),marker=dict(size=5),name=nome,hovertemplate='%{x|%d/%m %H:%M} · %{y}<extra>'+nome+'</extra>',row=2,col=1)
    for j,(k,z) in enumerate(series.items(),3):
        z=z.sort_values('data')
        # Marcadores evitam unir leituras separadas por falhas de comunicação.
        fig.add_scatter(x=z.data,y=z.pressao,mode='markers',marker=dict(color=ciano,size=4),name=k,row=j,col=1)
        fig.update_yaxes(title_text=f'{k} · mca',row=j,col=1)
    fig.update_xaxes(type='date',range=[s.index[0],s.index[-1]+pd.Timedelta(days=1)])
    fig.update_layout(showlegend=False)
    st.caption('Azul · total diário de O.S. | Roxo · intervenção | Verde-água · prazo de normalização. Ponto isolado indica início sem duração conhecida ou duração zero.')
    mostrar(fig,490+len(series)*195+(min(20,len(ev))*16 if ev is not None else 0))
    if e is not None:
        with st.expander('Consultar todos os eventos'):
            tabela_eventos((e if st.checkbox('Incluir cancelados') else ev).sort_values('inicio',ascending=False))


def mapa():
    st.subheader('Onde e quando medir?')
    if not bairro or (rec.empty and not zona):
        st.info('Selecione um bairro com reclamações no período.')
        return
    import pydeck as pdk
    coords=coordenadas_validas(rec,cidade)
    if coords.empty and not zona:
        st.info('Sem coordenadas válidas no recorte.')
        return
    raio=st.select_slider('Raio em metros',[250,500,750,1000,1500,2000],value=1000)
    camadas=st.multiselect('Camadas',['O.S.','Reincidências','Loggers','Poços']+(['Pressões M1'] if tem_acesso_modulo('1') else []),default=['O.S.','Reincidências','Loggers'])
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
    if 'Pressões M1' in camadas:
        try:
            med=ler_m1(cidade,inicio,fim).copy()
            if zona:
                med=med[celulas(med).reindex(med.index).eq(zona)].copy()
            else:
                med=med[med.bairro.map(normalizar).eq(normalizar(bairro))].copy()
            med['rotulo']=med.dia.dt.strftime('%d/%m/%Y')+' · '+med.mca.astype(str)+' mca'
            camada(med,[249,175,30],27)
            st.caption(f'{len(med)} medições georreferenciadas do Módulo 1.')
        except Exception:
            st.warning('Medições do Módulo 1 indisponíveis nesta consulta.')
    lista=None
    for tipo,nome,cor in [('pocos','Poços',[150,83,211]),('loggers','Loggers',[0,183,157])]:
        if nome not in camadas and tipo=='pocos':
            continue
        cad=cadastro(tipo)
        if cad is None:
            continue
        cand=proximos(cad,centro if zona and rec.empty else rec,cidade,raio)
        perto=cand[cand['Reclamações no raio']>0]
        if tipo=='loggers':
            lista=perto.sort_values('Reclamações no raio',ascending=False,kind='stable')
        if nome in camadas:
            pts=cad[cad.IDENTIFICACAO_ATIVO.isin(perto['Identificação']) & cad.MUNICIPIO.map(normalizar).eq(cidade)].copy()
            pts['rotulo']=nome+' · '+pts.IDENTIFICACAO_ATIVO.astype(str)
            pts=pts.rename(columns={'LATITUDE':'latitude','LONGITUDE':'longitude'})
            for c in ['latitude','longitude']:
                pts[c]=pd.to_numeric(pts[c].astype(str).str.replace(',','.',regex=False),errors='coerce')
            camada(pts.dropna(subset=['latitude','longitude']),cor,39)
    if centro is not None and not zona:
        ponto=centro.assign(rotulo=f'Núcleo principal · {len(nucleo)} O.S. em 300 m')
        layers.append(pdk.Layer('ScatterplotLayer',ponto.to_dict('records'),get_position='[longitude, latitude]',get_fill_color=[0,155,192,45],get_line_color=[0,155,192],stroked=True,line_width_min_pixels=2,get_radius=300,pickable=True))
    st.pydeck_chart(pdk.Deck(layers=layers,initial_view_state=pdk.ViewState(latitude=float(centro.latitude.iloc[0] if zona else coords.latitude.median()),longitude=float(centro.longitude.iloc[0] if zona else coords.longitude.median()),zoom=13),tooltip={'text':'{rotulo}'}))
    st.caption('Azul · O.S. | Vermelho · reincidência | Verde · logger | Roxo · poço | Amarelo · pressão. Proximidade geográfica não comprova conexão hidráulica.')
    if lista is not None:
        if rec.empty:
            lista=lista.drop(columns='Reclamações no raio')
            st.caption('Distância ao centro da célula sem O.S.')
        else:
            st.write(f'**{len(lista)} loggers no raio**, ordenados por cobertura de O.S.')
        st.dataframe(lista,hide_index=True)
    st.subheader('Períodos sugeridos para exportação')
    st.caption('Referência da janela · núcleo principal quando identificado, ou todo o bairro.')
    for dia,q in picos.items():
        aberturas=alvo[alvo.emitido_em.dt.date.eq(dia.date())].emitido_em
        hora=int(aberturas.dt.hour.value_counts().idxmax())
        t=dia+pd.Timedelta(hours=hora)
        st.write(f'**{dia:%d/%m} · {q} O.S.** · Pico de abertura às {hora:02d}h · Exportar de {t-pd.Timedelta(hours=2):%d/%m %Hh} até {t+pd.Timedelta(hours=3):%d/%m %Hh}')
    st.caption('Janela de duas horas antes e duas depois da hora de pico. Compare as leituras na Linha do tempo.')
    if tem_acesso_modulo('4') and st.toggle('Abrir Análise de Comportamento de Logger'):
        from m8_comportamento_logger import exibir_comportamento
        exibir_comportamento()

for chave,rotulo,render in [
    ('hist','Evolução histórica e horários de pico',evolucao),
    ('geo','Mapa da concentração, equipamentos e pressões de campo',mapa),
    ('plantas','Ativos e histórico de manutenções',ativos),
    ('eventos','Tipos de evento e coincidência com reclamações',intervencoes),
    ('linha','Linha do tempo e detalhes das intervenções',tempo)]:
    if chave=='geo' and not bairro:
        continue
    painel=st.expander(rotulo,key='ior_bloco_'+chave,on_change='rerun')
    if painel.open:
        with painel:
            render()
