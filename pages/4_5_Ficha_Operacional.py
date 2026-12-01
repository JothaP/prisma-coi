"""PRISMA COI | Módulo 4.5 — Ficha operacional."""
import json
import tempfile
from pathlib import Path
import pandas as pd
import streamlit as st
from auth import exigir_acesso_modulo, pode_executar_acao, exigir_acao
from prisma_backend import ErroPRISMA
from ficha_operacional_core import (
    STATUS_OPTIONS, AREA_OPTIONS, SUPPLY_OPTIONS, ValidationError,
    normalize_project, new_project, find_record, upsert_record, delete_record,
    sorted_records, generate_pdf, key as bairro_key,
)
from ficha_operacional_bairros import listar_bairros_teresina
from ficha_operacional_backend import (
    listar_projetos, abrir_projeto, listar_historico, abrir_revisao, gravar_projeto,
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
    S["fo_selector_serial"]=S.get("fo_selector_serial",0)+1
    st.rerun()

def save(payload,action,current=None):
    try:
        row,aviso=gravar_projeto(payload,action,current)
        select_row(row,aviso)
    except (ValidationError,ErroPRISMA) as error:
        notice(error)

def choose(label,options,value,key):
    opts=list(options)
    return st.selectbox(label,opts,index=opts.index(value) if value in opts else None,
                        placeholder="Não informado",key=key)

def records_frame(p):
    return pd.DataFrame([{"Bairros":r["bairro"],"Status":r["resumo"]["status"],
        "Atividades":"\n".join("• "+a for a in r["resumo"]["atividades"]),
        "Atualização":r["resumo"]["data_atualizacao"]} for r in sorted_records(p["fichas"])],
        columns=["Bairros","Status","Atividades","Atualização"])

def pdf_bytes(p):
    with tempfile.TemporaryDirectory(prefix="prisma_ficha_") as d:
        path=generate_pdf(p,Path(d)/"ficha_operacional.pdf")
        return Path(path).read_bytes()

def pdf_area(p,k):
    if not allowed("relatorios"):
        st.caption("Seu perfil não possui permissão para gerar relatórios.")
        return
    if st.button("Pré-visualizar PDF",key=k+"_preview"):
        exigir_acao("4","relatorios")
        try:
            S["fo_pdf"]=(k,pdf_bytes(p))
        except Exception:
            st.error("Não foi possível gerar o PDF. Verifique os dados da ficha.")
    if st.button("Gerar PDF consolidado",key=k+"_generate",type="primary"):
        exigir_acao("4","relatorios")
        try:
            S["fo_pdf"]=(k,pdf_bytes(p))
        except Exception:
            st.error("Não foi possível gerar o PDF. Verifique os dados da ficha.")
    saved=S.get("fo_pdf")
    if saved and saved[0]==k:
        data=saved[1]
        if allowed("exportar"):
            st.download_button("Baixar PDF consolidado",data,file_name="acompanhamento_pontos_criticos.pdf",
                               mime="application/pdf",key=k+"_dl")
        import fitz
        with fitz.open(stream=data,filetype="pdf") as doc:
            page=st.number_input("Página da pré-visualização",min_value=1,max_value=len(doc),
                                 value=1,step=1,key=k+"_page")
            st.image(doc[int(page)-1].get_pixmap(matrix=fitz.Matrix(1.45,1.45),alpha=False).tobytes("png"),
                     caption=f"Página {page} de {len(doc)}",use_container_width=True)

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
    return (r.get("competencia") or "Sem competência")+" · "+(r.get("data_relatorio") or "Sem data")+" · "+pid[:8]+(" · DEMONSTRAÇÃO" if str(r.get("demonstracao")).lower()=="true" else "")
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
        S["fo_load_serial"]=S.get("fo_load_serial",0)+1
    row=S["fo_row"]
    p=normalize_project(row["dados"])
except (ErroPRISMA,ValidationError) as e:
    notice(e)
    st.stop()
prefix="fo_"+actor+"_"+pid+"_"+str(row["revisao"])+"_"+str(S.get("fo_load_serial",0))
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
        comp=st.text_input("Competência (MM/AAAA)",p["competencia"],key=prefix+"_comp")
        dt=st.text_input("Data geral (DD/MM/AAAA)",p["data_relatorio"],key=prefix+"_dt")
        if st.button("Salvar dados gerais",disabled=not allowed("editar"),key=prefix+"_meta"):
            save({**p,"competencia":comp,"data_relatorio":dt},"editar",row)

tab_summary,tab_detail,tab_history,tab_pdf=st.tabs(["Resumo Geral","Ficha Detalhada","Histórico","Relatório PDF"])
records=p["fichas"]
names={r["id"]:r["bairro"] for r in records}
with tab_summary:
    st.subheader("Panorama das áreas em acompanhamento")
    cols=st.columns(4)
    cols[0].metric("Total",len(records))
    for col,status in zip(cols[1:],STATUS_OPTIONS):
        col.metric(status,sum(r["resumo"]["status"]==status for r in records))
    st.dataframe(records_frame(p),hide_index=True,use_container_width=True)
    if records:
        sid=st.selectbox("Ficha para atualizar acompanhamento",list(names),format_func=names.get,key=prefix+"_summary_sel")
        r=find_record(p,sid)
        sr=r["resumo"]
        sk=prefix+"_s_"+sid
        with st.container(border=True):
            status=choose("Status",STATUS_OPTIONS,sr["status"],sk+"_status")
            dt=st.text_input("Data de atualização do resumo (DD/MM/AAAA)",sr["data_atualizacao"],key=sk+"_dt")
            acts=sr["atividades"]
            # Editáveis em andamento. Histórico já registrado é mantido nos demais status.
            if status=="Em andamento":
                activities=st.data_editor(pd.DataFrame({"Atividade":acts},dtype=str),
                    num_rows="dynamic",hide_index=True,use_container_width=True,key=sk+"_acts",
                    column_config={"Atividade":st.column_config.TextColumn("Atividade")})
                acts=[str(v).strip() for v in activities["Atividade"].tolist() if pd.notna(v) and str(v).strip()]
            elif acts:
                st.caption("Atividades registradas anteriormente")
                for a in acts: st.text("• "+a)
            if st.button("Salvar acompanhamento",disabled=not allowed("editar"),key=sk+"_save",type="primary"):
                try:
                    if status not in STATUS_OPTIONS: raise ValidationError("Selecione um status válido.")
                    modified={**r,"resumo":{"status":status,"atividades":acts,"data_atualizacao":dt}}
                    updated,_=upsert_record(p,modified,sid)
                    save(updated,"editar",row)
                except ValidationError as e:
                    notice(e)
with tab_detail:
    st.subheader("Informações técnicas dos bairros")
    rid=st.selectbox("Ficha",[""]+list(names),format_func=lambda x:names[x] if x else "Nova ficha",key=prefix+"_detail_sel")
    r=find_record(p,rid) if rid else {"bairro":"","bairros":[],"resumo":{"status":"Pendente","atividades":[],"data_atualizacao":""},"detalhes":{}}
    d=r["detalhes"]
    dk=prefix+"_d_"+(rid or "novo")
    can=allowed("editar" if rid else "criar")
    with st.container(border=True):
        # O cadastro central é somente leitura; as fichas permanecem no Supabase.
        anteriores=r.get("bairros", [r["bairro"]] if r["bairro"] else [])
        catalogo_ok=False
        try:
            catalogo=listar_bairros_teresina()
            catalogo_ok=bool(catalogo)
            if not catalogo_ok:
                st.warning("O cadastro de bairros de Teresina está vazio. Consulte o Módulo 5.")
        except Exception:
            catalogo=[]
            st.warning("Cadastro de bairros temporariamente indisponível. Fichas existentes podem ser editadas sem alterar os bairros.")
        por_chave={bairro_key(n):n for n in catalogo}
        for n in anteriores:
            por_chave.setdefault(bairro_key(n),n)
        padrao=[por_chave[bairro_key(n)] for n in anteriores]
        selecionados=st.multiselect(
            "Bairros (Obrigatório)", options=sorted(por_chave.values(),key=bairro_key),
            default=padrao, placeholder="Selecione um ou mais bairros",
            key=dk+"_bairros", disabled=not can or not catalogo_ok,
            help="Selecione todos os bairros que compõem esta mesma ficha operacional.",
        )
        if len(selecionados)>1:
            st.caption("As informações, indicadores e atividades abaixo serão compartilhados pelos bairros selecionados.")
        if catalogo_ok:
            legados=[n for n in anteriores if bairro_key(n) not in {bairro_key(x) for x in catalogo}]
            if legados:
                st.caption("Nomes existentes não encontrados no cadastro atual foram preservados.")
        if not catalogo_ok and rid:
            selecionados=anteriores
        localidades=st.text_area("Localidades abrangidas",d.get("localidades",""),key=dk+"_loc")
        c1,c2,c3,c4=st.columns(4)
        with c1: area=choose("Área de abrangência",AREA_OPTIONS,d.get("area_abrangencia"),dk+"_area")
        with c2: econ=st.number_input("Economias Ativas (aproximado)",min_value=0,value=d.get("economias_ativas"),step=1,key=dk+"_eco")
        with c3: tipo=choose("Tipo de abastecimento",SUPPLY_OPTIONS,d.get("tipo_abastecimento"),dk+"_tipo")
        with c4: dt=st.text_input("Atualização da ficha (DD/MM/AAAA)",d.get("data_atualizacao",""),key=dk+"_dt")
        a,b=st.columns(2)
        with a: dia=st.number_input("Reclamações do Dia",min_value=0,value=d.get("reclamacoes_dia"),step=1,key=dk+"_dia")
        with b: mes=st.number_input("Reclamações Mensais",min_value=0,value=d.get("reclamacoes_mensais"),step=1,key=dk+"_mes")
        st.markdown("**Pressões (mca)**")
        a,b,c,e=st.columns(4)
        with a: media=st.number_input("Média",value=d.get("pressao_media"),step=0.1,format="%.2f",key=dk+"_med")
        with b: minima=st.number_input("Menor",value=d.get("pressao_minima"),step=0.1,format="%.2f",key=dk+"_min")
        with c: maxima=st.number_input("Maior",value=d.get("pressao_maxima"),step=0.1,format="%.2f",key=dk+"_max")
        with e: periodo=st.text_input("Período das aferições",d.get("periodo_afericoes",""),key=dk+"_per")
        st.markdown("**Ativos na região**")
        st.caption("Use + para adicionar e selecione linhas para removê-las. Informe a data apenas quando a verificação for realizada.")
        cols=["ativo","verificado","data_verificacao"]
        ativos=st.data_editor(pd.DataFrame(d.get("ativos",[]),columns=cols,dtype=str),
            num_rows="dynamic",hide_index=True,use_container_width=True,key=dk+"_assets",
            column_config={"ativo":st.column_config.TextColumn("Ativo / identificação",width="large"),
                "verificado":st.column_config.SelectboxColumn("Verificação realizada?",options=["Sim","Não"]),
                "data_verificacao":st.column_config.TextColumn("Data (DD/MM/AAAA)")})
        obs=st.text_area("Observações operacionais",d.get("observacoes",""),height=200,key=dk+"_obs")
        if st.button("Salvar ficha",disabled=not can or not selecionados or (not rid and not catalogo_ok),key=dk+"_save",type="primary"):
            try:
                asset_list=[]
                for a in ativos.to_dict("records"):
                    a={k:("" if pd.isna(v) else str(v)) for k,v in a.items()}
                    if not any(a.values()): continue
                    asset_list.append(a)
                modified={**r,"bairro":", ".join(selecionados),"bairros":selecionados,"detalhes":{"localidades":localidades,"area_abrangencia":area,
                    "economias_ativas":econ,"tipo_abastecimento":tipo,"reclamacoes_dia":dia,
                    "reclamacoes_mensais":mes,"pressao_media":media,"pressao_minima":minima,
                    "pressao_maxima":maxima,"periodo_afericoes":periodo,"ativos":asset_list,
                    "observacoes":obs,"data_atualizacao":dt}}
                updated,_=upsert_record(p,modified,rid or None)
                save(updated,"editar" if rid else "criar",row)
            except ValidationError as e:
                notice(e)
    if rid and allowed("excluir"):
        with st.expander("Excluir ficha"):
            st.caption("Remove a ficha de todos os bairros selecionados da versão atual. As versões anteriores permanecem no histórico.")
            confirmed=st.checkbox("Confirmar exclusão de "+names[rid],key=dk+"_confirm")
            if st.button("Excluir ficha",disabled=not confirmed,key=dk+"_delete"):
                try: save(delete_record(p,rid),"excluir",row)
                except ValidationError as e: notice(e)

with tab_history:
    st.subheader("Histórico de revisões")
    st.caption("Cada gravação cria uma versão completa e independente do projeto. A consulta não modifica a versão atual.")
    try:
        hist=listar_historico(pid)
        if hist:
            st.dataframe(pd.DataFrame([{"Revisão":h["revisao"],"Registrado em":h["registrado_em"],
                "Ação":h["acao"]} for h in hist]),hide_index=True,use_container_width=True)
            rev=st.selectbox("Consultar revisão", [h["revisao"] for h in hist],key=prefix+"_rev")
            if st.button("Abrir revisão",key=prefix+"_openrev"):
                S["fo_hist_snapshot"]=(pid,rev,abrir_revisao(pid,rev)["dados"])
            snapshot=S.get("fo_hist_snapshot")
            if snapshot and snapshot[:2]==(pid,rev):
                past=normalize_project(snapshot[2])
                st.markdown("**Revisão "+str(rev)+" — somente leitura**")
                st.dataframe(records_frame(past),hide_index=True,use_container_width=True)
                for old in past["fichas"]:
                    with st.expander(old["bairro"]):
                        st.json(old["detalhes"],expanded=False)
                if allowed("exportar"):
                    st.download_button("Baixar JSON desta revisão",json.dumps(past,ensure_ascii=False,indent=2),
                        file_name=f"ficha_operacional_revisao_{rev}.json",mime="application/json",key=prefix+"_hjson")
                pdf_area(past,prefix+"_history_"+str(rev))
    except (ErroPRISMA,ValidationError) as e:
        notice(e)
with tab_pdf:
    st.subheader("Relatório consolidado")
    st.caption("A4 paisagem · Capa · Resumo Geral · Fichas detalhadas · Paginação dinâmica.")
    pdf_area(p,prefix+"_current")
