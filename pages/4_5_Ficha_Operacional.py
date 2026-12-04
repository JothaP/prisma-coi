"""PRISMA COI | Módulo 4.5 — Ficha operacional."""
import json
import hashlib
from datetime import date, datetime
import tempfile
import pyarrow as pa
from pathlib import Path
import pandas as pd
import streamlit as st
from auth import exigir_acesso_modulo, pode_executar_acao, exigir_acao
from prisma_backend import ErroPRISMA
from ficha_operacional_core import (
    STATUS_OPTIONS, AREA_OPTIONS, SUPPLY_OPTIONS, ValidationError,
    normalize_project, new_project, find_record, upsert_record, delete_record,
    sorted_records, generate_pdf, key as bairro_key, hoje_operacional, formatar_instante, historico_registro,
)
from ficha_operacional_bairros import listar_bairros_teresina
from ficha_operacional_economias import consultar_economias, normalizar_bairro
from ficha_operacional_integracoes_ui import cadastro_equivalencias, indicadores, seletor_ativos
from ficha_operacional_territorio import salvar_equivalencia
from ficha_operacional_backend import (
    listar_projetos, abrir_projeto, listar_historico, abrir_revisao, gravar_projeto, listar_snapshots,
)

st.set_page_config(page_title="Ficha operacional | PRISMA",page_icon="📋",layout="wide")
exigir_acesso_modulo("4")
st.markdown("""
<style>
[data-testid="stSidebarNav"]{display:none}
.fo-hero{position:relative;isolation:isolate;overflow:hidden;background:linear-gradient(110deg,#0027BD 0%,#2758C5 58%,#9DEEE7 100%);padding:25px 32px;border-radius:18px;color:white;margin-bottom:20px;box-shadow:0 8px 25px #0027bd16}
.fo-hero:after{content:"";position:absolute;z-index:-1;right:-125px;top:-170px;width:430px;height:430px;border:26px solid #ffffff30;border-radius:50%;box-shadow:0 0 0 30px #ffffff15,0 0 0 60px #ffffff20}
.fo-hero h1{color:white;font-size:2rem;margin:5px 0}
.fo-hero p{color:white;margin:0}
</style><div class="fo-hero"><p>CONTROLE OPERACIONAL · MÓDULO 4.5</p>
<h1>Ficha operacional</h1><p>Acompanhamento de Pontos Críticos | Abastecimento de Água</p></div>
""",unsafe_allow_html=True)

S=st.session_state
actor=S.get("prisma_usuario_id")
if S.get("fo_actor") != actor:
    for k in list(S):
        if k.startswith("fo_"): del S[k]
    S["fo_actor"]=actor

_permissoes = {}
def allowed(action):
    if action not in _permissoes:
        _permissoes[action] = pode_executar_acao("4",action)
    return _permissoes[action]

def notice(error):
    st.error(str(error))

def select_row(row, aviso=""):
    S["fo_row"]=row
    S["fo_projeto_atual"]=row["id"]
    S["fo_notice"]=aviso or "Alterações salvas no Supabase."
    S.pop("fo_pdf",None)
    S.pop("fo_record_history",None)
    S.pop("fo_project_history",None)
    if S.get("fo_selected_project_before_save") != row["id"]:
        S["fo_selector_serial"]=S.get("fo_selector_serial",0)+1
    st.rerun()

def save(payload,action,current=None,focus=None):
    try:
        row,aviso=gravar_projeto(payload,action,current)
        S["fo_selected_project_before_save"]=current["id"] if current else None
        if focus:
            collection,rid=focus
            S["fo_pending_focus"]=(row["id"],collection,rid)
            if action in ("criar","excluir"):
                counter="fo_new_"+row["id"]+"_"+collection
                S[counter]=S.get(counter,0)+1
        select_row(row,aviso)
    except (ValidationError,ErroPRISMA) as error:
        notice(error)

def data_obj(value):
    return datetime.strptime(value,"%d/%m/%Y").date() if value else None

def data_str(value):
    return value.strftime("%d/%m/%Y") if value is not None and not pd.isna(value) else ""

def calendario(label,value,key,novo=False,disabled=False):
    base=data_obj(value) or (hoje_operacional() if novo else None)
    a,b=st.columns([3,1],vertical_alignment="bottom")
    with a:
        dt=st.date_input(label,value=base,min_value=min(base or date(1900,1,1),date(1900,1,1)),
            max_value=max(base or date(2100,12,31),date(2100,12,31)),
            format="DD/MM/YYYY",key=key,disabled=disabled)
    with b:
        st.button("Hoje",key=key+"_today",disabled=disabled,
            on_click=lambda: S.__setitem__(key,hoje_operacional()),use_container_width=True)
    return data_str(dt)

def record_key(prefix,collection,record,rid):
    # Uma gravação no outro processo não reinicializa este formulário.
    stamp=hashlib.sha256(json.dumps(record,sort_keys=True,ensure_ascii=False).encode()).hexdigest()[:16]
    if not rid: stamp+=str(S.get("fo_new_"+S["fo_projeto_atual"]+"_"+collection,0))
    reset_key=prefix+"_"+collection+"_reset_"+(rid or "novo")
    return prefix+"_"+collection+"_"+(rid or "novo")+"_"+stamp+"_"+str(S.get(reset_key,0))

def cancelar_edicao(prefix,collection,rid,can):
    reset_key=prefix+"_"+collection+"_reset_"+(rid or "novo")
    st.button("Descartar alterações não salvas",key=reset_key+"_btn",disabled=not can,
        on_click=lambda: S.__setitem__(reset_key,S.get(reset_key,0)+1))

def selecionar_registro(prefix,collection,registros,rotulo,novo):
    names={r["id"]:r for r in registros}
    options=[""]+list(names)
    selkey=prefix+"_"+collection+"_selection"
    focus=S.get("fo_pending_focus")
    if focus and focus[0]==S["fo_projeto_atual"] and focus[1]==collection:
        S[selkey]=focus[2] if focus[2] in options else ""
        S.pop("fo_pending_focus",None)
    if S.get(selkey) not in options:
        S[selkey]=options[1] if len(options)>1 else ""
    section="resumo" if collection=="resumos" else "detalhes"
    def label(rid):
        if not rid: return novo
        r=names[rid]
        return r["bairro"]+" · "+(r[section]["data_atualizacao"] or "sem data")
    a,b=st.columns([4,1],vertical_alignment="bottom")
    with a:
        selected=st.selectbox(rotulo,options,key=selkey,format_func=label,
            help="Pesquise pelo nome de qualquer bairro ou selecione a opção de novo registro.")
    with b:
        st.button(novo,key=selkey+"_new",disabled=not allowed("criar"),
            on_click=lambda: S.__setitem__(selkey,""),use_container_width=True)
    return selected

HISTORY_LABELS={"status":"Status","atividades":"Atividades","data_atualizacao":"Data de atualização",
    "localidades":"Localidades","area_abrangencia":"Área de abrangência","economias_ativas":"Economias ativas",
    "tipo_abastecimento":"Tipo de abastecimento","reclamacoes_dia":"Reclamações do dia",
    "reclamacoes_mensais":"Reclamações mensais","pressao_media":"Pressão média",
    "pressao_minima":"Menor pressão","pressao_maxima":"Maior pressão",
    "periodo_afericoes":"Período das aferições","ativos":"Ativos","observacoes":"Observações"}

def apresentar_registro_historico(registro,collection):
    section="resumo" if collection=="resumos" else "detalhes"
    payload=registro[section]
    campos=[]
    for field,value in payload.items():
        if field=="ativos": continue
        if isinstance(value,list): value="\n".join("• "+str(x) for x in value)
        campos.append({"Campo":HISTORY_LABELS.get(field,field),"Informação":"—" if value is None or value=="" else str(value)})
    st.dataframe(pd.DataFrame(campos),hide_index=True,use_container_width=True)
    if section=="detalhes":
        st.markdown("**Ativos na região**")
        st.dataframe(pd.DataFrame(payload["ativos"],columns=["ativo","verificado","data_verificacao"]).rename(
            columns={"ativo":"Ativo","verificado":"Verificação","data_verificacao":"Data da verificação"}),
            hide_index=True,use_container_width=True)

def mostrar_historico_registro(row,rid,collection,k):
    if not rid: return
    with st.expander("Histórico de atualizações deste registro"):
        token=(row["id"],row["revisao"],collection,rid)
        if st.button("Consultar atualizações",key=k+"_load_history"):
            try:
                entries=historico_registro(listar_snapshots(row["id"],row["revisao"]),rid,collection)
                S["fo_record_history"]=(token,entries)
            except (ErroPRISMA,ValidationError) as e: notice(e)
        saved=S.get("fo_record_history")
        if not saved or saved[0]!=token: return
        entries=saved[1]
        if not entries:
            st.caption("Não há atualizações registradas."); return
        st.dataframe(pd.DataFrame([{"Revisão":e["revisao"],"Gravado em":formatar_instante(e["registrado_em"]),
            "Ação":e["acao"],"Data operacional":e["data_atualizacao"],
            "Campos alterados":", ".join(HISTORY_LABELS.get(c,c) for c in e["campos"])} for e in entries]),
            hide_index=True,use_container_width=True)
        ver=st.selectbox("Consultar dados da revisão",[e["revisao"] for e in entries],key=k+"_history_rev")
        record=next(e["registro"] for e in entries if e["revisao"]==ver)
        if record is None: st.caption("Registro removido nesta revisão.")
        else:
            st.caption(record["bairro"]+" — somente leitura")
            apresentar_registro_historico(record,collection)


def choose(label,options,value,key):
    opts=list(options)
    return st.selectbox(label,opts,index=opts.index(value) if value in opts else None,
                        placeholder="Não informado",key=key)

def records_frame(p):
    return pd.DataFrame([{"Bairros":r["bairro"],"Status":r["resumo"]["status"],
        "Atividades":"\n".join("• "+a for a in r["resumo"]["atividades"]),
        "Atualização":r["resumo"]["data_atualizacao"]} for r in sorted_records(p["resumos"])],
        columns=["Bairros","Status","Atividades","Atualização"])

def pdf_bytes(p,emissao):
    with tempfile.TemporaryDirectory(prefix="prisma_ficha_") as d:
        path=generate_pdf(p,Path(d)/"ficha_operacional.pdf",emissao=emissao)
        return Path(path).read_bytes()

def pdf_area(p,k):
    if not allowed("relatorios"):
        st.caption("Seu perfil não possui permissão para gerar relatórios.")
        return
    emissao=hoje_operacional()
    st.caption("Competência automática da capa: "+data_str(emissao))
    token=(k,emissao.isoformat())
    if st.button("Gerar e pré-visualizar PDF",key=k+"_generate",type="primary"):
        exigir_acao("4","relatorios")
        try:
            S["fo_pdf"]=(token,pdf_bytes(p,emissao))
            S.pop(k+"_page",None)
        except Exception:
            st.error("Não foi possível gerar o PDF. Verifique os dados da ficha.")
    saved=S.get("fo_pdf")
    if saved and saved[0]==token:
        data=saved[1]
        if allowed("exportar"):
            st.download_button("Baixar PDF consolidado",data,
                               file_name="acompanhamento_pontos_criticos_"+emissao.isoformat()+".pdf",
                               mime="application/pdf",key=k+"_dl")
        import fitz
        with fitz.open(stream=data,filetype="pdf") as doc:
            page=st.number_input("Página da pré-visualização",min_value=1,max_value=len(doc),
                                 value=1,step=1,key=k+"_page")
            st.image(doc[int(page)-1].get_pixmap(matrix=fitz.Matrix(1.45,1.45),alpha=False).tobytes("png"),
                     caption=f"Página {page} de {len(doc)}",use_container_width=True)

def selecionar_bairros(registro, chave, pode, descricao, catalogo, disponivel):
    anteriores=registro.get("bairros", [registro["bairro"]] if registro["bairro"] else [])
    por_chave={bairro_key(n):n for n in catalogo}
    # Manter grafia e nomes de registros existentes, inclusive os não cadastrados hoje.
    for n in anteriores:
        por_chave[bairro_key(n)]=n
    padrao=[por_chave[bairro_key(n)] for n in anteriores]
    selecionados=st.multiselect(
        "Bairros (Obrigatório)",options=sorted(por_chave.values(),key=bairro_key),
        default=padrao,placeholder="Selecione um ou mais bairros",
        key=chave+"_bairros",disabled=not pode or not disponivel,help=descricao)
    if disponivel:
        legados=[n for n in anteriores if bairro_key(n) not in {bairro_key(x) for x in catalogo}]
        if legados: st.caption("Nomes existentes fora do cadastro atual foram preservados.")
    return selecionados if disponivel else anteriores

with st.sidebar:
    st.markdown("### Ficha operacional")
    if st.button("Voltar às Ferramentas Operacionais",use_container_width=True):
        st.switch_page("pages/4_Ferramentas_Operacionais.py")
    if st.button("Retornar ao Menu Principal",use_container_width=True):
        st.switch_page("app.py")
    st.divider()
    if st.button("Novo projeto",disabled=not allowed("criar"),use_container_width=True):
        save(new_project(),"criar")
    with st.expander("Carregar rascunho JSON"):
        upload=st.file_uploader("Arquivo JSON",type=["json"],key="fo_import_file",
                               disabled=not (allowed("importar") and allowed("criar")))
        st.caption("Cria um projeto independente. Nenhum projeto existente será substituído.")
        if st.button("Importar como novo projeto",disabled=upload is None or not (allowed("importar") and allowed("criar"))):
            try:
                if upload.size>10*1024*1024:
                    raise ValidationError("Arquivo superior a 10 MB.")
                p=normalize_project(json.loads(upload.getvalue().decode("utf-8-sig")))
                save(p,"importar")
            except (UnicodeError,json.JSONDecodeError,ValidationError) as e:
                notice(e)

try:
    projetos=listar_projetos()
except ErroPRISMA as e:
    notice(e)
    st.stop()
if S.get("fo_notice"):
    st.info(S.pop("fo_notice"))
if not projetos:
    st.info("Nenhum projeto cadastrado. Crie um projeto ou importe um rascunho JSON.")
    st.stop()

ids=[r["id"] for r in projetos]
meta={r["id"]:r for r in projetos}
def projeto_label(pid):
    r=meta[pid]
    return (r.get("data_relatorio") or "Sem data geral")+" · "+pid[:8]+(" · DEMONSTRAÇÃO" if str(r.get("demonstracao")).lower()=="true" else "")
current=S.get("fo_projeto_atual")
if current not in ids: current=ids[0]
with st.sidebar:
    pid=st.selectbox("Projetos salvos",ids,index=ids.index(current),format_func=projeto_label,key="fo_projeto_selector_"+str(S.get("fo_selector_serial",0)))
    reload=st.button("Recarregar do Supabase",use_container_width=True)
try:
    if reload or S.get("fo_row",{}).get("id")!=pid:
        S["fo_row"]=abrir_projeto(pid)
        S["fo_projeto_atual"]=pid
        S.pop("fo_pdf",None)
        S.pop("fo_record_history",None)
        S.pop("fo_project_history",None)
        S["fo_load_serial"]=S.get("fo_load_serial",0)+1
    row=S["fo_row"]
    p=normalize_project(row["dados"])
except (ErroPRISMA,ValidationError) as e:
    notice(e)
    st.stop()
prefix="fo_"+actor+"_"+pid+"_"+str(S.get("fo_load_serial",0))
revprefix=prefix+"_rev_"+str(row["revisao"])
st.caption("Projeto "+pid[:8]+" · Revisão "+str(row["revisao"])+" · Armazenado no Supabase")
if int(meta[pid]["revisao"]) != int(row["revisao"]):
    st.warning("Há uma versão mais recente no banco. Recarregue antes de salvar.")
if p["demonstracao"]:
    st.warning("DADOS DE DEMONSTRAÇÃO — não operacionais.")
with st.sidebar:
    if allowed("exportar"):
        st.download_button("Salvar rascunho JSON",json.dumps(p,ensure_ascii=False,indent=2),
                           file_name="acompanhamento_pontos_criticos.json",mime="application/json",
                           key=prefix+"_json",use_container_width=True)
    with st.expander("Dados gerais do relatório"):
        st.caption("Competência da capa: "+data_str(hoje_operacional())+" (automática na geração)")
        dt=calendario("Data geral do relatório",p["data_relatorio"],prefix+"_meta_date_"+(p["data_relatorio"] or "sem"),disabled=not allowed("editar"))
        if st.button("Salvar dados gerais",disabled=not allowed("editar"),key=prefix+"_meta"):
            save({**p,"data_relatorio":dt},"editar",row)

tab_summary,tab_detail,tab_history,tab_pdf=st.tabs(["Resumo Geral","Ficha Detalhada","Histórico","Relatório PDF"])
resumos=p["resumos"]
records=p["fichas"]
summary_names={r["id"]:r["bairro"] for r in resumos}
names={r["id"]:r["bairro"] for r in records}
# Uma única consulta ao mesmo catálogo do Módulo 5, compartilhada pelas duas abas.
try:
    catalogo=listar_bairros_teresina()
    catalogo_ok=bool(catalogo)
    if not catalogo_ok:
        st.warning("Cadastro de bairros de Teresina vazio. Consulte o Módulo 5.")
except Exception:
    catalogo=[]
    catalogo_ok=False
    st.warning("Cadastro de bairros temporariamente indisponível. Registros existentes podem ser editados sem alterar bairros.")
st.caption("Resumo Geral e Ficha Detalhada são independentes. Selecione um registro existente para editar ou escolha Novo. Salve antes de trocar de registro ou projeto.")
with tab_summary:
    st.subheader("Panorama das áreas em acompanhamento")
    st.caption("Cadastre acompanhamentos diretamente, sem precisar criar fichas detalhadas.")
    cols=st.columns(4)
    cols[0].metric("Total de acompanhamentos",len(resumos))
    for col,status in zip(cols[1:],STATUS_OPTIONS):
        col.metric(status,sum(r["resumo"]["status"]==status for r in resumos))
    filtros=st.columns([2,1])
    with filtros[0]: busca=st.text_input("Pesquisar acompanhamentos por bairro",key=prefix+"_summary_search")
    with filtros[1]: status_filter=st.multiselect("Filtrar status",STATUS_OPTIONS,key=prefix+"_summary_filter")
    visiveis=[r for r in resumos if (not busca or bairro_key(busca) in bairro_key(r["bairro"]))
               and (not status_filter or r["resumo"]["status"] in status_filter)]
    st.dataframe(records_frame({"resumos":visiveis}),hide_index=True,use_container_width=True)
    sid=selecionar_registro(prefix,"resumos",sorted_records(resumos),"Editar acompanhamento","➕ Novo acompanhamento")
    r=find_record(p,sid,"resumos") if sid else {"bairro":"","bairros":[],"resumo":{"status":"Pendente","atividades":[],"data_atualizacao":""}}
    sr=r["resumo"]
    sk=record_key(prefix,"resumos",r,sid)
    can_summary=allowed("editar" if sid else "criar")
    with st.container(border=True):
        st.markdown("**Editando: "+r["bairro"]+"**" if sid else "**Novo acompanhamento**")
        summary_bairros=selecionar_bairros(r,sk,can_summary,"Bairros deste acompanhamento, independentes das fichas detalhadas.",catalogo,catalogo_ok)
        status=choose("Status",STATUS_OPTIONS,sr["status"],sk+"_status")
        dt=calendario("Data de atualização do resumo",sr["data_atualizacao"],sk+"_dt",novo=not sid,disabled=not can_summary)
        acts=sr["atividades"]
        if status=="Em andamento" or acts or sk+"_acts" in S:
            activities=st.data_editor(pd.DataFrame({"Atividade":acts},dtype=str),
                num_rows="dynamic",hide_index=True,use_container_width=True,key=sk+"_acts",disabled=not can_summary,
                column_config={"Atividade":st.column_config.TextColumn("Atividade")})
            acts=[str(v).strip() for v in activities["Atividade"].tolist() if pd.notna(v) and str(v).strip()]
        if st.button("Salvar alterações do acompanhamento" if sid else "Salvar novo acompanhamento",disabled=not can_summary or not summary_bairros or (not sid and not catalogo_ok),key=sk+"_save",type="primary"):
            try:
                if status not in STATUS_OPTIONS: raise ValidationError("Selecione um status válido.")
                modified={**r,"bairro":", ".join(summary_bairros),"bairros":summary_bairros,
                    "resumo":{"status":status,"atividades":acts,"data_atualizacao":dt}}
                updated,saved_id=upsert_record(p,modified,sid or None,collection="resumos")
                save(updated,"editar" if sid else "criar",row,focus=("resumos",saved_id))
            except ValidationError as e:
                notice(e)
        cancelar_edicao(prefix,"resumos",sid,can_summary)
    mostrar_historico_registro(row,sid,"resumos",sk)
    if sid and allowed("excluir"):
        with st.expander("Excluir acompanhamento"):
            st.caption("Remove somente este acompanhamento do Resumo Geral. As fichas detalhadas e o histórico são preservados.")
            confirmar=st.checkbox("Confirmar exclusão do acompanhamento",key=sk+"_confirm")
            if st.button("Excluir acompanhamento",disabled=not confirmar,key=sk+"_delete"):
                try: save(delete_record(p,sid,collection="resumos"),"excluir",row,focus=("resumos",""))
                except ValidationError as e: notice(e)

with tab_detail:
    st.subheader("Informações técnicas dos bairros")
    st.caption(f"{len(records)} ficha(s) detalhada(s) no projeto. Não é necessário cadastrar um acompanhamento para criar uma ficha.")
    busca_ficha=st.text_input("Pesquisar fichas por bairro",key=prefix+"_detail_search")
    fichas_visiveis=[r for r in records if not busca_ficha or bairro_key(busca_ficha) in bairro_key(r["bairro"])]
    st.dataframe(pd.DataFrame([{"Bairros":r["bairro"],"Área":r["detalhes"]["area_abrangencia"],
        "Atualização":r["detalhes"]["data_atualizacao"]} for r in fichas_visiveis],
        columns=["Bairros","Área","Atualização"]),hide_index=True,use_container_width=True)
    rid=selecionar_registro(prefix,"fichas",sorted(records,key=lambda r:bairro_key(r["bairro"])),"Editar ficha detalhada","➕ Nova ficha")
    r=find_record(p,rid) if rid else {"bairro":"","bairros":[],"detalhes":{}}
    d=r["detalhes"]
    dk=record_key(prefix,"fichas",r,rid)
    can=allowed("editar" if rid else "criar")
    equivalencias=cadastro_equivalencias(catalogo,allowed("editar"),prefix+"_equiv")
    with st.container(border=True):
        st.markdown("**Editando: "+r["bairro"]+"**" if rid else "**Nova ficha detalhada**")
        selecionados=selecionar_bairros(r,dk,can,"Bairros desta ficha técnica, independentes dos acompanhamentos do Resumo Geral.",catalogo,catalogo_ok)
        if len(selecionados)>1:
            st.caption("As informações técnicas abaixo serão compartilhadas pelos bairros selecionados.")
        indicadores(selecionados,equivalencias,hoje_operacional(),dk,can)
        localidades=st.text_area("Localidades abrangidas",d.get("localidades",""),key=dk+"_loc")
        c1,c2,c3,c4=st.columns(4)
        with c1: area=choose("Área de abrangência",AREA_OPTIONS,d.get("area_abrangencia"),dk+"_area")
        with c2:
            eco_key=dk+"_eco"
            selection_key=dk+"_eco_selection"
            assinatura=tuple(sorted({normalizar_bairro(n) for n in selecionados}))
            anterior=tuple(sorted({normalizar_bairro(n) for n in r.get("bairros",[])}))
            assinatura_anterior=S.get(selection_key,anterior)
            mudou=assinatura!=assinatura_anterior
            estimativa=None
            ausentes=()
            erro_base=False
            resultado=None
            mapa={}
            mapa_assinatura=()
            if selecionados and can:
                try:
                    resultado=consultar_economias(selecionados,equivalencias=equivalencias)
                    if resultado["ausentes"]:
                        # As associações são escolhas explícitas, nunca aproximações automáticas.
                        with st.expander("Relacionar bairros com nomes diferentes na base"):
                            st.caption("Selecione os nomes cadastrais equivalentes. Não use o total de um bairro inteiro para uma subdivisão.")
                            for nome in resultado["ausentes"]:
                                chave=normalizar_bairro(nome)
                                opcoes=resultado["opcoes"]
                                chave_widget=dk+"_alias_"+hashlib.sha256(chave.encode()).hexdigest()[:16]
                                sugestoes=resultado["sugestoes"].get(nome,[])
                                ordenadas=sugestoes+[n for n in opcoes if n not in sugestoes]
                                escolhidos=st.multiselect("Correspondência de "+nome,ordenadas,
                                    key=chave_widget,format_func=str.upper,placeholder="Selecionar nome na base")
                                if escolhidos:
                                    mapa[chave]=escolhidos
                                    if len(escolhidos)==1 and allowed("editar"):
                                        confirmar_alias=st.checkbox("Mesmo território, sem relação de subdivisão",key=chave_widget+"_confirmar")
                                        if st.button("Gravar equivalência de "+nome,key=chave_widget+"_persistir",disabled=not confirmar_alias):
                                            try:
                                                salvar_equivalencia("matriculas",nome,escolhidos[0])
                                                st.success("Equivalência permanente registrada.")
                                            except (ValueError,PermissionError) as exc: st.warning(str(exc))
                                            except Exception: st.warning("Não foi possível gravar a equivalência. Confira se já existe.")
                        if mapa:
                            resultado=consultar_economias(selecionados,mapa,equivalencias=equivalencias)
                    estimativa,ausentes=resultado["total"],resultado["ausentes"]
                    mapa_assinatura=tuple(sorted((k,tuple(sorted(v))) for k,v in mapa.items()))
                except Exception: erro_base=True
            map_key=dk+"_eco_map_signature"
            mudou=mudou or mapa_assinatura!=S.get(map_key,())
            S[map_key]=mapa_assinatura
            # A edição de uma ficha mantém os valores já salvos, até mudar a seleção.
            if eco_key not in S or mudou:
                if mudou or (not rid and selecionados) or d.get("economias_ativas") is None:
                    S[eco_key]=estimativa
                else:
                    S[eco_key]=d.get("economias_ativas")
            S[selection_key]=assinatura
            econ=st.number_input("Economias Ativas (aproximado)",min_value=0,value=None,
                step=1,key=eco_key,disabled=not can,
                help="Estimativa baseada nas matrículas distintas do cadastro. Pode ser ajustada manualmente.")
            if estimativa is not None:
                st.caption("Base de matrículas: "+f"{estimativa:,}".replace(",",".")+" ligações distintas.")
                st.button("Usar valor da base",key=dk+"_eco_recalc",disabled=not can,
                    on_click=lambda: S.__setitem__(eco_key,estimativa))
                if resultado:
                    equivalencias=[nome+" → "+", ".join(n.upper() for n in nomes)
                        for nome,nomes in resultado["correspondencias"].items()
                        if len(nomes)!=1 or normalizar_bairro(nome)!=nomes[0]]
                    if equivalencias:
                        with st.expander("Correspondências utilizadas"):
                            for eq in equivalencias: st.caption(eq)
            elif erro_base:
                st.warning("Base de matrículas indisponível. Informe o valor manualmente, se conhecido.")
            elif ausentes:
                st.warning("Sem correspondência: "+", ".join(ausentes)+". Relacione os nomes na base ou informe o valor manualmente.")
                if resultado and resultado["parcial"] is not None:
                    st.caption("Total parcial dos bairros encontrados: "+f'{resultado["parcial"]:,}'.replace(",",".")+
                        ". Não foi usado como total completo.")
        with c3: tipo=choose("Tipo de abastecimento",SUPPLY_OPTIONS,d.get("tipo_abastecimento"),dk+"_tipo")
        with c4: dt=calendario("Atualização da ficha",d.get("data_atualizacao",""),dk+"_dt",novo=not rid,disabled=not can)
        for sufixo,campo in (("_dia","reclamacoes_dia"),("_med","pressao_media"),("_min","pressao_minima"),("_max","pressao_maxima"),("_per","periodo_afericoes")):
            if dk+sufixo not in S:S[dk+sufixo]=d.get(campo,"" if sufixo=="_per" else None)
        a,b=st.columns(2)
        with a: dia=st.number_input("Reclamações do Dia",min_value=0,value=None,step=1,key=dk+"_dia",disabled=not can)
        with b: mes=st.number_input("Reclamações Mensais",min_value=0,value=d.get("reclamacoes_mensais"),step=1,key=dk+"_mes")
        st.markdown("**Pressões (mca)**")
        a,b,c,e=st.columns(4)
        with a: media=st.number_input("Média",value=None,step=0.1,format="%.2f",key=dk+"_med",disabled=not can)
        with b: minima=st.number_input("Menor",value=None,step=0.1,format="%.2f",key=dk+"_min",disabled=not can)
        with c: maxima=st.number_input("Maior",value=None,step=0.1,format="%.2f",key=dk+"_max",disabled=not can)
        with e:
            periodo=st.text_input("Período das aferições",key=dk+"_per",disabled=not can)
        with st.expander("Selecionar período das aferições no calendário"):
            intervalo=st.date_input("Início e fim",value=(),format="DD/MM/YYYY",key=dk+"_intervalo",disabled=not can)
            def aplicar_periodo():
                v=S.get(dk+"_intervalo",())
                if len(v)==2: S[dk+"_per"]=data_str(v[0])+" a "+data_str(v[1])
            st.button("Aplicar período",key=dk+"_apply_period",disabled=not can or len(intervalo)!=2,on_click=aplicar_periodo)
        st.markdown("**Ativos na região**")
        st.caption("Use + para adicionar e selecione linhas para removê-las. Informe a data apenas quando a verificação for realizada.")
        cols=["ativo","verificado","data_verificacao"]
        base_ativos,editor_key=seletor_ativos(selecionados,equivalencias,dk,can,d.get("ativos",[]))
        tabela_ativos=pd.DataFrame(base_ativos,columns=cols)
        tabela_ativos["ativo"]=tabela_ativos["ativo"].astype("string")
        tabela_ativos["verificado"]=tabela_ativos["verificado"].astype("string")
        tabela_ativos["data_verificacao"]=pd.Series([data_obj(v) for v in tabela_ativos["data_verificacao"]],dtype=pd.ArrowDtype(pa.date32()))
        ativos=st.data_editor(tabela_ativos,
            num_rows="dynamic",hide_index=True,use_container_width=True,key=editor_key,disabled=not can,
            column_config={"ativo":st.column_config.TextColumn("Ativo / identificação",width="large"),
                "verificado":st.column_config.SelectboxColumn("Verificação realizada?",options=["Sim","Não"]),
                "data_verificacao":st.column_config.DateColumn("Data da verificação",format="DD/MM/YYYY")})
        S[dk+"_ativos_rascunho"]=[{k:("" if pd.isna(v) else (data_str(v) if k=="data_verificacao" else str(v))) for k,v in a.items()} for a in ativos.to_dict("records")]
        obs=st.text_area("Observações operacionais",d.get("observacoes",""),height=200,key=dk+"_obs")
        if st.button("Salvar alterações da ficha" if rid else "Salvar nova ficha",disabled=not can or not selecionados or (not rid and not catalogo_ok),key=dk+"_save",type="primary"):
            try:
                asset_list=[]
                for a in ativos.to_dict("records"):
                    a={k:("" if pd.isna(v) else (data_str(v) if k=="data_verificacao" else str(v))) for k,v in a.items()}
                    if not any(a.values()): continue
                    asset_list.append(a)
                modified={**r,"bairro":", ".join(selecionados),"bairros":selecionados,"detalhes":{"localidades":localidades,"area_abrangencia":area,
                    "economias_ativas":econ,"tipo_abastecimento":tipo,"reclamacoes_dia":dia,
                    "reclamacoes_mensais":mes,"pressao_media":media,"pressao_minima":minima,
                    "pressao_maxima":maxima,"periodo_afericoes":periodo,"ativos":asset_list,
                    "observacoes":obs,"data_atualizacao":dt}}
                updated,saved_id=upsert_record(p,modified,rid or None)
                save(updated,"editar" if rid else "criar",row,focus=("fichas",saved_id))
            except ValidationError as e:
                notice(e)
        cancelar_edicao(prefix,"fichas",rid,can)
    mostrar_historico_registro(row,rid,"fichas",dk)
    if rid and allowed("excluir"):
        with st.expander("Excluir ficha"):
            st.caption("Remove somente esta ficha detalhada. O Resumo Geral e as versões anteriores são preservados.")
            confirmed=st.checkbox("Confirmar exclusão de "+names[rid],key=dk+"_confirm")
            if st.button("Excluir ficha",disabled=not confirmed,key=dk+"_delete"):
                try: save(delete_record(p,rid),"excluir",row,focus=("fichas",""))
                except ValidationError as e: notice(e)

with tab_history:
    st.subheader("Histórico de revisões")
    st.caption("Cada gravação cria uma versão completa e independente do projeto. A consulta não modifica a versão atual.")
    try:
        hist_token=(pid,row["revisao"])
        saved_hist=S.get("fo_project_history")
        if not saved_hist or saved_hist[0]!=hist_token:
            S["fo_project_history"]=(hist_token,listar_historico(pid))
        hist=S["fo_project_history"][1]
        if hist:
            st.dataframe(pd.DataFrame([{"Revisão":h["revisao"],"Registrado em":formatar_instante(h["registrado_em"]),
                "Ação":h["acao"]} for h in hist]),hide_index=True,use_container_width=True)
            rev=st.selectbox("Consultar revisão", [h["revisao"] for h in hist],key=revprefix+"_rev")
            if st.button("Abrir revisão",key=revprefix+"_openrev"):
                S["fo_hist_snapshot"]=(pid,rev,abrir_revisao(pid,rev)["dados"])
            snapshot=S.get("fo_hist_snapshot")
            if snapshot and snapshot[:2]==(pid,rev):
                past=normalize_project(snapshot[2])
                st.markdown("**Revisão "+str(rev)+" — somente leitura**")
                st.markdown("**Resumo Geral**")
                st.dataframe(records_frame(past),hide_index=True,use_container_width=True)
                st.markdown("**Fichas Detalhadas**")
                for old in past["fichas"]:
                    with st.expander(old["bairro"]):
                        apresentar_registro_historico(old,"fichas")
                if allowed("exportar"):
                    st.download_button("Baixar JSON desta revisão",json.dumps(past,ensure_ascii=False,indent=2),
                        file_name=f"ficha_operacional_revisao_{rev}.json",mime="application/json",key=revprefix+"_hjson")
                pdf_area(past,revprefix+"_history_"+str(rev))
    except (ErroPRISMA,ValidationError) as e:
        notice(e)
with tab_pdf:
    st.subheader("Relatório consolidado")
    st.caption("A4 paisagem · Capa · Resumo Geral · Fichas detalhadas · Paginação dinâmica.")
    st.write(f"{len(resumos)} acompanhamento(s) e {len(records)} ficha(s) detalhada(s) salvos serão consolidados no PDF.")
    st.caption("O PDF utiliza somente as informações salvas. A competência da capa é a data da emissão, inclusive na reexportação histórica.")
    if int(meta[pid]["revisao"]) != int(row["revisao"]):
        st.warning("O projeto foi atualizado em outra sessão. Recarregue antes de emitir a versão atual.")
    pdf_area(p,revprefix+"_current")
