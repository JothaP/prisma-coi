"""IOR V0.5.1. Acesso experimental somente a administradores autorizados."""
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

st.caption("PRISMA   /   Inteligência Operacional Regional   ·   V0.5.1")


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

    from historico_pressao_supabase import ativo
    valores,origens=combinar_modulo1(ws.get_all_values())
    dados,descartadas=campo(valores,cidade)
    return dados,descartadas,ativo(),sum(origens)


from ior_indicadores import campo, mensal, avaliar, agrupado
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
    medidas=medidas_mapa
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
    st.caption(f'{estado_m1} · {len(campo_periodo)} aferições no período · {len(medidas_mapa)} georreferenciadas')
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
        if len(val):
            st.caption(f'Módulo 1 · {len(val)} aferições · média {val.mean():.1f} mca · {len(baixa)} abaixo de 10 mca')
        else:
            st.caption('Sem aferições válidas no recorte.' if disponivel else estado_m1)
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

horas=(rec.emitido_em.dt.hour//2).value_counts().sort_index().sort_values(ascending=False,kind='stable')
faixas=[f'{2*h:02d}h–{2*h+2:02d}h' for h in horas.index]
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

    if len(val):
        partes.append(f'{len(baixa)} de {len(val)} aferições abaixo de 10 mca em {dias_baixa} dias')
    if series:
        leituras=pd.concat(series.values())
        lote=leituras[leituras.data.dt.normalize().isin(picos.index)] if len(picos) else leituras
        if len(lote):
            partes.append(f'{(lote.pressao<10).sum()} de {len(lote)} leituras abaixo de 10 mca '+('nos dias de pico' if len(picos) else 'no período'))
        else:
            partes.append('Sem cobertura dos dias de pico. Verifique '+datas)

    if len(rec):
        partes.append('Pico de aberturas · '+faixas[0])
    ampla=len(val)>=5 and dias_med>=2 and campo_local.mat.nunique()>=3
    recorrente=ampla and dias_baixa>=2 and baixa.mat.nunique()>=3
    confirma=bool(series) and len(lote)>0 and lote.data.dt.date.nunique()>=2 and (lote.pressao<10).any()
    dias_comuns=set(baixa.dia.dt.date)&set(lote.loc[lote.pressao<10,'data'].dt.date) if series else set()
    confianca='Moderada' if recorrente and confirma and len(dias_comuns)>=2 else ('Parcial' if ampla or confirma else 'Preliminar')
    acao='Comparar medições em campo no horário de pico.' if len(rec) else 'Verificar a cobertura das medições.'
    if recorrente:
        acao='Priorizar mapeamento e conferir as quedas com os loggers próximos.'
    elif len(rec)>=3 and rec.matricula.fillna('').ne('').all() and rec.matricula.nunique()==1:
        acao='Verificar ramal e imóveis vizinhos antes de ampliar a investigação.'
    elif len(rec) and not series:
        acao='Conferir pressão nos dias '+datas+'.'
    if nucleo is not None and nucleo.matricula.replace('',None).nunique()>=3:
        partes.append('Há demanda em múltiplos imóveis próximos')
    if not len(rec) and not len(val) and not series:
        partes.append('Sem reclamações ou aferições válidas para caracterizar o abastecimento')
    if partes:
        st.info('**Confiança hidráulica '+confianca.lower()+'** · '+'. '.join(x.rstrip('.') for x in partes)+'. '+acao)
    pressao_resumo()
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
        if series:
            st.write(f'{len(series)} históricos · {leituras.data.dt.date.nunique()} dias com leituras')
        st.caption('Proximidade e coincidência temporal não comprovam causa. Confiança experimental conforme amostra de campo e evidências dos loggers.')
    if ev is None:
        st.warning('Histórico de eventos indisponível.')
        return

    if len(rec):
        universo=janelas(filtrar_eventos(eventos,inicio-timedelta(days=1),fim,cidade,None,bairros))
        valores,_=associar(rec,universo)
        st.markdown('**Relação das O.S. com intervenções**')
        kpis([(label,f'{q} · {q/len(rec):.1%}') for label,q in zip(['Durante','Normalização','Sem evento identificado','Inconclusivas'],valores[[3,2,0,1]])])
        st.caption(f'{valores[2]+valores[3]} de {len(rec)} O.S. coincidiram com intervenções ou normalização prevista. Cada O.S. entra uma vez.')
def mapa():
    st.subheader('Onde e quando medir?')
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
    raio=st.select_slider('Raio em metros',[250,500,750,1000,1500,2000],value=1000)
    camadas=st.multiselect('Camadas',['O.S.','Reincidências','Loggers','Poços']+(['Pressões M1'] if tem_acesso_modulo('1') else []),default=['O.S.','Loggers']+(['Pressões M1'] if len(mapeadas) else []))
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
            med=mapeadas.copy()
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
    st.pydeck_chart(pdk.Deck(layers=layers,initial_view_state=pdk.ViewState(latitude=float(centro.latitude.iloc[0] if zona else (coords if len(coords) else mapeadas).latitude.median()),longitude=float(centro.longitude.iloc[0] if zona else (coords if len(coords) else mapeadas).longitude.median()),zoom=13),tooltip={'text':'{rotulo}'}))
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
                st.caption(f'{k} · baixa em {horas_baixas.max()} dia(s) entre {hora:02d}h e {hora+1:02d}h. Avalie a cobertura das leituras antes de programar o campo.')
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
    if bairro:
        with st.expander('Mapa de campo e períodos sugeridos',key='ior_mapa_local',on_change='rerun') as bloco:
            if bloco.open:
                mapa()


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
for chave,rotulo,render in [('hist','Comportamento da demanda',demanda),('hidro','Condição hidráulica',hidraulica),('plantas','Ativos e intervenções',intervencoes)]:
    bloco=st.expander(rotulo,key='ior_bloco_'+chave,on_change='rerun')
    if bloco.open:
        with bloco:
            render()
