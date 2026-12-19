"""PRISMA COI | Módulo 4.5 — Ficha operacional."""
import json
import hashlib
import uuid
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
    atividades_edicao, sugerir_status_atividades, normalize_detail,
)
from ficha_operacional_sync import FONTES, situacao as estado_fonte, executar, CAMPOS
from ficha_operacional_bairros import listar_bairros_teresina
from ficha_operacional_economias import consultar_economias, normalizar_bairro
from ficha_operacional_integracoes_ui import cadastro_equivalencias, indicadores, seletor_ativos
from ficha_operacional_territorio import salvar_equivalencia
from ficha_operacional_navegacao import (ABAS, aba_editor, separar_atividades, rotulo_concluidas,
    editores_do_projeto, rascunhos_pendentes, GRUPOS_RESUMO, agrupar_acompanhamentos,
    status_resumo, selecionar_resumos, fichas_dos_bairros, recorte_relatorio)
from ficha_operacional_backend import (
    listar_projetos, abrir_projeto, listar_historico, abrir_revisao, gravar_projeto, listar_snapshots,
)

st.set_page_config(page_title="Ficha operacional | PRISMA",page_icon="📋",layout="wide")
exigir_acesso_modulo("4")
st.markdown("""
<style>
[data-testid="stSidebarNav"]{display:none}
.fo-hero{position:relative;isolation:isolate;overflow:hidden;background:linear-gradient(110deg,#0027BD 0%,#2758C5 58%,#9DEEE7 100%);padding:15px 24px;border-radius:18px;color:white;margin-bottom:12px;box-shadow:0 8px 25px #0027bd16}
.fo-hero:after{content:"";position:absolute;z-index:-1;right:-125px;top:-170px;width:430px;height:430px;border:26px solid #ffffff30;border-radius:50%;box-shadow:0 0 0 30px #ffffff15,0 0 0 60px #ffffff20}
.fo-hero h1{color:white;font-size:1.65rem;margin:2px 0}
.fo-hero p{color:white;margin:0}
[class*="st-key-fo_linha_"]{padding:5px 8px;border-bottom:1px solid #8b9ea630;border-radius:7px}
[class*="st-key-fo_linha_"]:hover{background:#5795ec12}
@keyframes focoFo{from{background:#71c7fb55}to{background:transparent}}
[class*="st-key-fo_linha_foco"]{animation:focoFo 5s ease-out}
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

def save(payload,action,current=None,focus=None,fechar=None):
    try:
        with st.spinner("Salvando alterações…"):
            row,aviso=gravar_projeto(payload,action,current)
        S["fo_selected_project_before_save"]=current["id"] if current else None
        if fechar and fechar.endswith("_fichas_editor"):
            S[fechar+"_foco"]=S.get(fechar)
        if focus:
            collection,rid=focus
            S["fo_pending_focus"]=(row["id"],collection,rid)
            if action in ("criar","excluir"):
                counter="fo_new_"+row["id"]+"_"+collection
                S[counter]=S.get(counter,0)+1
        if fechar:
            S.pop(fechar,None)
            S.pop(fechar+"_draft",None)
            if aba_editor(fechar):S["fo_nav_destino"]=aba_retorno(fechar)
        if focus:
            S["fo_nav_destino"]=ABAS[1] if focus[0]=="fichas" else ABAS[0]
        select_row(row,aviso)
    except (ValidationError,ErroPRISMA) as error:
        st.error("Não foi possível salvar. O rascunho continua disponível.")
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

HISTORY_LABELS={"status":"Status","atividades":"Atividades","atividades_detalhes":"Status individuais das atividades","data_atualizacao":"Data de atualização",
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
        if field in ("ativos","atividades_detalhes"): continue
        if isinstance(value,list): value="\n".join("• "+str(x) for x in value)
        campos.append({"Campo":HISTORY_LABELS.get(field,field),"Informação":"—" if value is None or value=="" else str(value)})
    st.dataframe(pd.DataFrame(campos),hide_index=True,use_container_width=True)
    if section=="resumo" and payload.get("atividades_detalhes"):
        st.dataframe(pd.DataFrame(payload["atividades_detalhes"]).drop(columns=["id"]).rename(columns={"descricao":"Atividade","status":"Status","data_atualizacao":"Atualização"}),hide_index=True,use_container_width=True)
    if section=="detalhes":
        st.markdown("**Ativos na região**")
        st.dataframe(pd.DataFrame(payload["ativos"],columns=["ativo","verificado","data_verificacao"]).rename(
            columns={"ativo":"Ativo","verificado":"Verificação","data_verificacao":"Data da verificação"}),
            hide_index=True,use_container_width=True)

def mostrar_historico_registro(row,rid,collection,k):
    if not rid: return
    with st.expander("Histórico de atualizações deste registro"):
        token=(row["id"],row["revisao"],collection,rid)
        saved=S.get("fo_record_history")
        if not saved or saved[0]!=token:
            if not st.button("Consultar atualizações",key=k+"_load_history"):return
            try:
                limite=max(0,int(row["revisao"])-21)
                rec=historico_registro(listar_snapshots(row["id"],row["revisao"],limite),rid,collection)
                if limite and rec and rec[-1]["revisao"]==limite+1:
                    rec[-1].update(acao="Referência inicial",campos=[])
                S["fo_record_history"]=saved=(token,rec,limite)
            except (ErroPRISMA,ValidationError) as e:
                notice(e)
                return
        if saved[2]:
            st.caption("Últimas 20 revisões do projeto e referência para comparação.")
            if st.button("Carregar histórico completo",key=k+"_todos"):
                try:
                    rec=historico_registro(listar_snapshots(row["id"],row["revisao"]),rid,collection)
                    S["fo_record_history"]=saved=(token,rec,0)
                except (ErroPRISMA,ValidationError) as e:notice(e)
        entries=saved[1]
        if not entries:
            st.caption("Não há atualizações registradas."); return
        st.dataframe(pd.DataFrame([{"Revisão":e["revisao"],"Gravado em":formatar_instante(e["registrado_em"]),
            "Ação":e["acao"],"Data operacional":e["data_atualizacao"],
            "Campos alterados":", ".join(HISTORY_LABELS.get(c,c) for c in e["campos"])} for e in entries]),
            hide_index=True,use_container_width=True)
        ver=st.selectbox("Consultar dados da revisão",[e["revisao"] for e in entries],key=k+"_history_rev")
        idx=next(i for i,e in enumerate(entries) if e["revisao"]==ver)
        record=entries[idx]["registro"]
        if record and idx+1<len(entries) and entries[idx+1]["registro"]:
            sec="resumo" if collection=="resumos" else "detalhes"
            def campos(x):
                return {"Bairros":x["bairro"],**x[sec],"Sincronização":x.get("integracao",{})}
            antes=campos(entries[idx+1]["registro"])
            depois=campos(record)
            dif=[{"Campo":HISTORY_LABELS.get(c,c),"Anterior":str(antes.get(c,"—")),"Nesta revisão":str(depois.get(c,"—"))}
                 for c in sorted(set(antes)|set(depois)) if antes.get(c)!=depois.get(c)]
            if dif:
                st.markdown("**Alterações em relação à revisão anterior**")
                st.dataframe(dif,hide_index=True,width="stretch")
        if record is None: st.caption("Registro removido nesta revisão.")
        else:
            st.caption(record["bairro"]+" — somente leitura")
            apresentar_registro_historico(record,collection)


def choose(label,options,value,key,disabled=False):
    opts=list(options)
    return st.selectbox(label,opts,index=opts.index(value) if value in opts else None,
                        placeholder="Não informado",key=key,disabled=disabled)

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
    assinatura=hashlib.sha256(json.dumps(p,ensure_ascii=False,sort_keys=True).encode("utf-8")).hexdigest()
    token=(k,emissao.isoformat(),assinatura)
    if S.get("fo_pdf") and S["fo_pdf"][0]!=token:
        S.pop("fo_pdf",None)
        S.pop(k+"_page",None)
    if st.button("Gerar e pré-visualizar PDF",key=k+"_generate",type="primary"):
        exigir_acao("4","relatorios")
        if k.endswith("_current"):
            try:
                if abrir_projeto(pid)["revisao"] != row["revisao"]:
                    S.pop("fo_pdf",None)
                    st.warning("Projeto atualizado em outra sessão. Recarregue para emitir.")
                    return
            except ErroPRISMA as exc:
                notice(exc)
                return
        try:
            S["fo_pdf"]=(token,pdf_bytes(p,emissao))
            S.pop(k+"_page",None)
            if k.endswith("_current"):
                S["fo_fechar_filtros"]=True
                st.rerun()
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
        cache=S.get("fo_previa")
        if not cache or cache[0]!=token:
            with fitz.open(stream=data,filetype="pdf") as doc:
                cache=(token,len(doc))
                S["fo_previa"]=cache
        total=cache[1]
        pk=k+"_page"
        if pk not in S or not 1<=S[pk]<=total:S[pk]=1
        def pagina(n):
            S[pk]=max(1,min(n,total))
        atual=S[pk]
        a,b,c,d,e,z=st.columns([1,1.1,1.3,1.1,1,1.8],vertical_alignment="bottom")
        for col,label,n,icon in [(a,"Primeira",1,"first_page"),(b,"Anterior",atual-1,"chevron_left"),
                                  (d,"Próxima",atual+1,"chevron_right"),(e,"Última",total,"last_page")]:
            col.button(label,key=k+"_go_"+icon,icon=":material/"+icon+":",disabled=n==atual or n<1 or n>total,on_click=pagina,args=(n,))
        page=c.number_input("Página da pré-visualização",min_value=1,max_value=total,step=1,key=pk)
        zoom=z.selectbox("Zoom",["Largura","Página inteira","100%","125%","150%","200%"],key=k+"_zoom")
        largura={"Largura":"stretch","Página inteira":760,"100%":1123,"125%":1404,"150%":1684,"200%":2246}[zoom]
        chave=(token,page,zoom)
        if S.get("fo_imagem",(None,))[0]!=chave:
            with fitz.open(stream=data,filetype="pdf") as doc:
                escala=max(1.5,largura/842) if isinstance(largura,int) else 1.8
                S["fo_imagem"]=(chave,doc[int(page)-1].get_pixmap(matrix=fitz.Matrix(escala,escala),alpha=False).tobytes("png"))
        st.caption(f"Página {page} de {total}")
        if zoom in ("Largura","Página inteira"):
            st.image(S["fo_imagem"][1],width=largura)
        else:
            import base64
            src=base64.b64encode(S["fo_imagem"][1]).decode()
            st.html(f'<div style="overflow:auto;max-height:75vh"><img alt="Página {page}" style="max-width:none;width:{largura}px" src="data:image/png;base64,{src}"></div>')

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

def lembrar_widget(chave,padrao):
    """A cópia permanente sobrevive quando o widget deixa de ser renderizado."""
    if chave not in S:S[chave]=S.get(chave+"_mem",padrao)

def memorizar_widget(chave,valor):
    S[chave+"_mem"]=valor
    return valor

def pedir_navegacao(tipo,**args):
    S["fo_nav_pendente"]={"tipo":tipo,**args}

def cancelar_navegacao():
    pedido=S.pop("fo_nav_pendente",{})
    if pedido.get("tipo")=="projeto":
        S["fo_selector_serial"]=S.get("fo_selector_serial",0)+1
    st.rerun()

def limpar_editores(chaves):
    for chave in chaves:
        S.pop(chave,None)
        draft=S.pop(chave+"_draft",None)
        if draft:
            raiz=draft.get("key")
            if raiz:
                for k in list(S):
                    if k.startswith(raiz+"_"):S.pop(k,None)

def concluir_navegacao(pedido,chaves):
    """Executa o destino apenas após autorização ou ausência de alterações."""
    tipo=pedido["tipo"]
    # Efetuar leitura/criação antes de remover o editor. Falhas preservam o rascunho.
    novo=None;aviso=""
    try:
        if tipo in ("projeto","recarregar"):
            novo=abrir_projeto(pedido["pid"])
        elif tipo in ("novo","importar"):
            acao="criar" if tipo=="novo" else "importar"
            novo,aviso=gravar_projeto(pedido["dados"],acao,None)
    except (ErroPRISMA,ValidationError) as erro:
        notice(erro)
        if tipo=="projeto":S["fo_selector_serial"]=S.get("fo_selector_serial",0)+1
        S.pop("fo_nav_pendente",None)
        return
    if tipo=="fechar" and pedido["chave"] in S:
        S[pedido["chave"]+"_foco"]=S[pedido["chave"]]
    limpar_editores(chaves)
    S.pop("fo_nav_pendente",None)
    if tipo=="sequencia":
        if "atalho" in pedido:
            preparar_atalho(*pedido["atalho"])
        abrir_editor(pedido["chave"],pedido["rid"])
    if tipo=="fechar":
        aba=aba_retorno(pedido["chave"])
        if aba:S["fo_nav_destino"]=aba
    elif tipo=="pagina":
        st.switch_page(pedido["pagina"])
        return
    elif novo is not None:
        S["fo_row"]=novo
        S["fo_projeto_atual"]=novo["id"]
        S["fo_load_serial"]=S.get("fo_load_serial",0)+1
        S["fo_selector_serial"]=S.get("fo_selector_serial",0)+1
        for k in ("fo_pdf","fo_record_history","fo_project_history","fo_hist_snapshot","fo_pending_focus"):
            S.pop(k,None)
        S["fo_notice"]=aviso or ("Projeto recarregado." if tipo=="recarregar" else "Projeto selecionado." if tipo=="projeto" else "Novo projeto salvo.")
    st.rerun()

def contexto_navegacao(pedido,prefixo):
    chaves=[pedido["chave"]] if pedido["tipo"] in ("fechar","sequencia") else editores_do_projeto(prefixo)
    return chaves,rascunhos_pendentes(S,chaves)

def salvar_rascunhos_navegacao(pedido,chaves,rascunhos,projeto,anterior):
    """Valida todos os rascunhos antes de gravar uma única revisão do projeto."""
    try:
        atualizado=projeto
        acoes=[]
        for draft in rascunhos:
            if not draft["valid"]:raise ValidationError("Preencha os campos obrigatórios ou descarte o rascunho.")
            acao="editar" if draft["rid"] else "criar"
            exigir_acao("4",acao)
            atualizado,_=upsert_record(atualizado,draft["modified"],draft["rid"] or None,collection=draft["collection"])
            acoes.append(acao)
        salvo,aviso=gravar_projeto(atualizado,"editar" if "editar" in acoes else "criar",anterior)
        S["fo_row"]=salvo
        S["fo_notice"]=aviso or "Alterações salvas no Supabase."
        S.pop("fo_pdf",None);S.pop("fo_record_history",None);S.pop("fo_project_history",None)
        # Se a próxima operação falhar, a revisão já gravada permanece disponível.
        limpar_editores(chaves)
        concluir_navegacao(pedido,[])
    except (ValidationError,ErroPRISMA) as erro:
        notice(erro)

def confirmar_navegacao(pedido,chaves,rascunhos,projeto,anterior):
    st.warning("Existem alterações não salvas. Escolha como deseja continuar.")
    for draft in rascunhos:
        st.caption(("Ficha detalhada" if draft["collection"]=="fichas" else "Acompanhamento")+" · "+(draft["modified"].get("bairro") or "Novo registro"))
    a,b,c=st.columns([1.4,1.4,1])
    if a.button("Salvar e continuar",key="fo_nav_salvar",type="primary",disabled=not all(d["valid"] for d in rascunhos),use_container_width=True):
        salvar_rascunhos_navegacao(pedido,chaves,rascunhos,projeto,anterior)
    if b.button("Descartar alterações",key="fo_nav_descartar",use_container_width=True):
        concluir_navegacao(pedido,chaves)
    if c.button("Cancelar",key="fo_nav_cancelar",use_container_width=True):
        cancelar_navegacao()
    if not all(d["valid"] for d in rascunhos):st.caption("Para salvar, complete os campos obrigatórios. Você pode cancelar e continuar editando.")

@st.dialog("Alterações não salvas",width="large",dismissible=False)
def dialogo_navegacao(pedido,chaves,rascunhos,projeto,anterior):
    confirmar_navegacao(pedido,chaves,rascunhos,projeto,anterior)

def processar_navegacao(prefixo,projeto,anterior,inline=False):
    pedido=S.get("fo_nav_pendente")
    if not pedido:return
    chaves,rascunhos=contexto_navegacao(pedido,prefixo)
    if not rascunhos:concluir_navegacao(pedido,chaves)
    elif inline:confirmar_navegacao(pedido,chaves,rascunhos,projeto,anterior)
    else:dialogo_navegacao(pedido,chaves,rascunhos,projeto,anterior)

# Padrão dos submódulos do M4. A navegação é solicitada, não executada
# antes de os editores atuais terem atualizado seus rascunhos.
with st.sidebar:
    st.markdown("### 📋 Ficha operacional")
    st.caption("Módulo 4 · Ferramentas Operacionais")
    st.caption(f"Usuário: **{S.get('usuario_logado','')}**")
    st.caption(f"Perfil: **{str(S.get('perfil','')).upper()}**")
    st.divider()
    if st.button("⬅️ Ferramentas Operacionais",use_container_width=True,key="fo_menu_ferramentas"):
        pedir_navegacao("pagina",pagina="pages/4_Ferramentas_Operacionais.py")
    if st.button("🏠 Menu Principal",use_container_width=True,key="fo_menu_principal"):
        pedir_navegacao("pagina",pagina="app.py")
    st.divider()
    st.markdown("**Gestão de projetos**")

try:
    projetos=listar_projetos()
except ErroPRISMA as e:
    notice(e)
    st.stop()
if S.get("fo_notice"):
    st.info(S.pop("fo_notice"))
ids=[r["id"] for r in projetos]
meta={r["id"]:r for r in projetos}
def projeto_label(pid):
    r=meta[pid]
    return (r.get("data_relatorio") or "Sem data geral")+" · "+pid[:8]+(" · DEMONSTRAÇÃO" if str(r.get("demonstracao")).lower()=="true" else "")
current=S.get("fo_projeto_atual")
if current not in ids:current=ids[0] if ids else None
with st.sidebar:
    if ids:
        selector="fo_projeto_selector_"+str(S.get("fo_selector_serial",0))
        def escolher_projeto():
            destino=S[selector]
            if destino!=current:pedir_navegacao("projeto",pid=destino)
        st.selectbox("Projetos salvos",ids,index=ids.index(current),format_func=projeto_label,key=selector,on_change=escolher_projeto)
    a,b=st.columns(2)
    if a.button("＋ Novo",disabled=not allowed("criar"),key="fo_novo_projeto",use_container_width=True):
        pedir_navegacao("novo",dados=new_project())
    if b.button("↻ Atualizar",disabled=not current,key="fo_recarregar",use_container_width=True,help="Recarregar do Supabase"):
        pedir_navegacao("recarregar",pid=current)
    st.caption("Projetos armazenados no Supabase.")
    st.divider()
    st.markdown("**Configurações**")
    auxiliares=st.expander("Importar / Exportar JSON")
    with auxiliares:
        upload=st.file_uploader("Arquivo JSON",type=["json"],key="fo_import_file",
                               disabled=not (allowed("importar") and allowed("criar")))
        st.caption("A importação cria um projeto independente.")
        if st.button("Importar como novo projeto",disabled=upload is None or not (allowed("importar") and allowed("criar")),key="fo_importar"):
            try:
                if upload.size>10*1024*1024:raise ValidationError("Arquivo superior a 10 MB.")
                pedido=normalize_project(json.loads(upload.getvalue().decode("utf-8-sig")))
                pedido.pop("sincronizar",None)
                pedir_navegacao("importar",dados=pedido)
            except (UnicodeError,json.JSONDecodeError,ValidationError) as e:notice(e)

if not projetos:
    if S.get("fo_nav_pendente"):concluir_navegacao(S["fo_nav_pendente"],[])
    st.info("Nenhum projeto cadastrado. Crie um projeto ou importe um rascunho JSON.")
    st.stop()
# A seleção visual pode estar aguardando confirmação. Só o projeto confirmado
# é carregado e utilizado para validar/salvar os rascunhos.
pid=current
try:
    if S.get("fo_row",{}).get("id")!=pid:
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
lista_prefix="fo_"+actor+"_"+pid+"_lista"
st.caption("Projeto "+pid[:8]+" · Revisão "+str(row["revisao"])+" · Armazenado no Supabase")
if int(meta[pid]["revisao"]) != int(row["revisao"]):
    st.warning("Há uma versão mais recente no banco. Recarregue antes de salvar.")
if p["demonstracao"]:
    st.warning("DADOS DE DEMONSTRAÇÃO — não operacionais.")
with st.sidebar:
    if allowed("exportar"):
        with auxiliares:
            st.download_button("Salvar rascunho JSON",json.dumps(p,ensure_ascii=False,indent=2),
                               file_name="acompanhamento_pontos_criticos.json",mime="application/json",
                               key=prefix+"_json",use_container_width=True)
            st.caption("Exportação somente das informações salvas.")
    with st.expander("Dados gerais do relatório"):
        st.caption("Competência da capa: "+data_str(hoje_operacional())+" (automática na geração)")
        dt=calendario("Data geral do relatório",p["data_relatorio"],prefix+"_meta_date_"+(p["data_relatorio"] or "sem"),disabled=not allowed("editar"))
        if st.button("Salvar dados gerais",disabled=not allowed("editar"),key=prefix+"_meta"):
            save({**p,"data_relatorio":dt},"editar",row)

# Streamlit 1.66.1: abas com estado nativo. O destino é aplicado ANTES de
# instanciar o widget, evitando reset para a primeira aba em um rerun.
destino=S.pop("fo_nav_destino",None)
if destino in ABAS:S["fo_aba_ativa"]=destino
elif S.get("fo_aba_ativa")=="Histórico":S["fo_aba_ativa"]="Relatório PDF"
elif S.get("fo_aba_ativa") not in ABAS:S["fo_aba_ativa"]=ABAS[0]
tab_summary,tab_detail,tab_pdf=st.tabs(ABAS,key="fo_aba_ativa",on_change="rerun")
resumos=p["resumos"]
records=p["fichas"]
summary_names={r["id"]:r["bairro"] for r in resumos}
names={r["id"]:r["bairro"] for r in records}
# Uma única consulta ao mesmo catálogo do Módulo 5, compartilhada pelas duas abas.
try:
    precisa_catalogo=any(k in S for k in editores_do_projeto(prefix))
    catalogo=listar_bairros_teresina() if precisa_catalogo else []
    catalogo_ok=bool(catalogo)
    if precisa_catalogo and not catalogo_ok:
        st.warning("Cadastro de bairros de Teresina vazio. Consulte o Módulo 5.")
except Exception:
    catalogo=[]
    catalogo_ok=False
    st.warning("Cadastro de bairros temporariamente indisponível. Registros existentes podem ser editados sem alterar bairros.")
st.caption("Resumo Geral e Ficha Detalhada são independentes. As alterações só são gravadas ao salvar.")
def abrir_editor(chave,rid):
    S[chave]=rid
    S.pop(chave+"_draft",None)
    if aba_editor(chave):S["fo_nav_destino"]=aba_editor(chave)
    if chave.endswith("_resumos_editor") or chave.endswith("_fichas_editor"):
        colecao="resumos" if chave.endswith("_resumos_editor") else "fichas"
        reset=prefix+"_"+colecao+"_reset_"+(rid or "novo")
        S[reset]=S.get(reset,0)+1
    st.rerun()

def fechar_editor(chave,prefixo=None):
    limpar_editores([chave])
    if prefixo:
        for k in list(S):
            if k.startswith(prefixo+"_"):S.pop(k,None)
    if aba_editor(chave):S["fo_nav_destino"]=aba_editor(chave)
    st.rerun()

def aba_retorno(chave):
    if chave==detail_editor and S.pop(chave+"_origem",None):
        return ABAS[0]
    return aba_editor(chave)

def preparar_atalho(resumo,destino,ids):
    S[detail_editor+"_origem"]=resumo["id"]
    S[detail_editor+"_sequencia"]=ids
    S[detail_editor+"_inicial"]=resumo["bairros"] if not destino else []
    S[summary_editor+"_foco"]=resumo["id"]

def ir_ficha(resumo,destino,ids):
    if detail_editor in S:
        pedir_navegacao("sequencia",chave=detail_editor,rid=destino,atalho=(resumo,destino,ids))
    else:
        preparar_atalho(resumo,destino,ids)
        abrir_editor(detail_editor,destino)

def linha(chave,registro):
    foco=S.get(chave+"_foco")==registro["id"]
    if foco:
        S.pop(chave+"_foco",None)
    tag="foco" if foco else "normal"
    container=st.container(key="fo_linha_"+tag+"_"+chave+"_"+registro["id"],gap="xxsmall")
    if foco:
        container.html("""<script>requestAnimationFrame(()=>document.querySelector('[class*="st-key-fo_linha_foco"]')?.scrollIntoView({block:'center'}))</script>""",unsafe_allow_javascript=True)
    return container

def lista_registros(lista,colecao,chave,consulta,grupo=""):
    """Lista compacta, uma ação direta por registro; páginas de 12 linhas."""
    import math
    total=max(1,math.ceil(len(lista)/12))
    pgkey=lista_prefix+"_"+colecao+"_pag"+("_"+grupo if grupo else "")
    lembrar_widget(pgkey,1)
    if S.get(pgkey+"_consulta")!=consulta:
        S[pgkey+"_consulta"]=consulta
        S[pgkey]=1
    foco=S.get(chave+"_foco")
    if foco:
        for i,x in enumerate(lista):
            if x["id"]==foco:
                S[pgkey]=i//12+1
                break
    if S[pgkey]>total:S[pgkey]=total
    pg=st.number_input("Página da lista"+(" · "+grupo if grupo else ""),min_value=1,max_value=total,step=1,key=pgkey,disabled=total==1) if total>1 else 1
    memorizar_widget(pgkey,pg)
    if not lista:
        st.caption("Nenhum registro encontrado.");return
    if colecao=="resumos":
        h=st.columns([3,2,4,2,1.8])
        for c,l in zip(h,["Bairros","Status","Atividades","Atualização","Ações"]):c.markdown("**"+l+"**")
        for r in lista[(pg-1)*12:pg*12]:
            with linha(chave,r):
                sr=r["resumo"]; a,b,c,d,e=st.columns([3,2,4,2,1.8],vertical_alignment="center")
                a.write(r["bairro"])
                cor={"Pendente":"🔴","Em andamento":"🔵","Concluído":"🟢"}.get(sr["status"],"⚪")
                b.badge(sr["status"] or "Não informado",color={"🔴":"red","🔵":"blue","🟢":"green"}.get(cor,"gray"))
                itens=atividades_edicao(r)
                abertas,concluidas=separar_atividades(itens)
                for atividade in abertas:
                    sinal={"Pendente":"🔴","Em andamento":"🔵","Não informado":"⚪"}[atividade["status"]]
                    c.text(f"{sinal} {atividade['descricao']} ({atividade['status']})")
                if concluidas:
                    # Popover compacto, sem expansores aninhados nos grupos de status.
                    with c.popover("🟢 "+rotulo_concluidas(len(concluidas))):
                        for atividade in concluidas:st.text("✓ "+atividade["descricao"])
                if not itens:c.caption("Sem atividades")
                d.caption(sr["data_atualizacao"] or "Sem data")
                if e.button("Editar" if allowed("editar") else "Consultar",key=chave+"_open_"+r["id"],use_container_width=True):
                    S[chave+"_foco"]=r["id"]
                    abrir_editor(chave,r["id"])
                relacionados=fichas_dos_bairros([r],records,[r["id"]])
                if len(relacionados)>1:
                    with e.popover("Fichas",icon=":material/folder_open:"):
                        for fid in relacionados:
                            if st.button(names[fid],key=chave+"_atalho_"+r["id"]+fid):
                                ir_ficha(r,fid,relacionados)
                elif relacionados or allowed("criar"):
                    if e.button("Ficha" if relacionados else "Criar ficha",icon=":material/description:",key=chave+"_atalho_"+r["id"],use_container_width=True):
                        ir_ficha(r,relacionados[0] if relacionados else "",relacionados)
    else:
        h=st.columns([4,2,2,1.4])
        for c,l in zip(h,["Bairros","Área","Atualização","Ações"]):c.markdown("**"+l+"**")
        for r in lista[(pg-1)*12:pg*12]:
            with linha(chave,r):
                d=r["detalhes"];a,b,c,e=st.columns([4,2,2,1.4],vertical_alignment="center")
                a.write(r["bairro"]);b.caption(d["area_abrangencia"] or "Não informada")
                c.caption(d["data_atualizacao"] or "Sem data")
                if p.get("sincronizar") or r.get("integracao"):
                    a.caption(" · ".join(FONTES[f]+" "+estado_fonte(r,f,hoje_fmt) for f in FONTES))
                if e.button("Editar" if allowed("editar") else "Consultar",key=chave+"_open_"+r["id"],use_container_width=True):
                    S[chave+"_sequencia"]=[x["id"] for x in lista]
                    S.pop(chave+"_origem",None)
                    S[chave+"_foco"]=r["id"]
                    abrir_editor(chave,r["id"])

summary_editor=prefix+"_resumos_editor"
detail_editor=prefix+"_fichas_editor"
# Mantém foco do salvamento somente no editor técnico. O popup de resumo fecha.
focus=S.get("fo_pending_focus")
if focus and focus[0]==pid:
    if focus[1]=="fichas" and focus[2]:S[detail_editor]=focus[2]
    elif focus[1]=="fichas":S.pop(detail_editor,None)
    S.pop("fo_pending_focus",None)

@st.dialog("Acompanhamento operacional",width="large",dismissible=False)
def editar_resumo(rid):
    r=find_record(p,rid,"resumos") if rid else {"bairro":"","bairros":[],"resumo":{"status":"Pendente","atividades":[],"data_atualizacao":""}}
    if r is None:
        st.warning("Registro não encontrado.")
        if st.button("Fechar"):fechar_editor(summary_editor)
        return
    sr=r["resumo"];sk=record_key(prefix,"resumos",r,rid)
    can_summary=allowed("editar" if rid else "criar")
    st.subheader(r["bairro"] if rid else "Novo acompanhamento")
    summary_bairros=selecionar_bairros(r,sk,can_summary,"Bairros deste acompanhamento.",catalogo,catalogo_ok)
    status=st.radio("Status geral",STATUS_OPTIONS,index=STATUS_OPTIONS.index(sr["status"]) if sr["status"] in STATUS_OPTIONS else (None if rid else 0),
        horizontal=True,key=sk+"_status",disabled=not can_summary) or ""
    dt=calendario("Data de atualização do resumo",sr["data_atualizacao"],sk+"_dt",novo=not rid,disabled=not can_summary)
    st.markdown("**Atividades**")
    st.caption("Cada atividade possui situação independente. O status geral permanece sob controle do analista.")
    lista_key=sk+"_activity_ids"
    if lista_key not in S:S[lista_key]=atividades_edicao(r)
    itens=[]
    for item in list(S[lista_key]):
        ident=item["id"];k=sk+"_act_"+ident
        a,b,c=st.columns([4,2,0.7],vertical_alignment="bottom")
        desc=a.text_input("Atividade",value=item["descricao"],key=k+"_desc",disabled=not can_summary,label_visibility="collapsed",placeholder="Descreva a atividade")
        opcoes=["Não informado",*STATUS_OPTIONS]
        sit=b.selectbox("Status da atividade",opcoes,index=opcoes.index(item["status"]),key=k+"_status",disabled=not can_summary,label_visibility="collapsed")
        if c.button("✕",key=k+"_remove",disabled=not can_summary,help="Remover atividade"):
            S[lista_key]=[x for x in S[lista_key] if x["id"]!=ident]
            st.rerun()
        desc=desc.lstrip("• ").strip()
        mudou=desc!=item["descricao"] or sit!=item["status"]
        itens.append({"id":ident,"descricao":desc,"status":sit,
            "data_atualizacao":data_str(hoje_operacional()) if mudou else item["data_atualizacao"]})
    if st.button("＋ Adicionar atividade",key=sk+"_add",disabled=not can_summary):
        S[lista_key].append({"id":str(uuid.uuid4()),"descricao":"","status":"Pendente","data_atualizacao":""})
        st.rerun()
    preenchidas=[x for x in itens if x["descricao"]]
    if preenchidas:
        n=sum(x["status"]=="Concluído" for x in preenchidas)
        st.progress(n/len(preenchidas),text=f"{n} de {len(preenchidas)} atividade(s) concluída(s)")
        sug=sugerir_status_atividades(preenchidas)
        if sug and sug!=status:st.caption("Status sugerido pelas atividades: "+sug+". O status geral não é alterado automaticamente.")
        if status=="Concluído" and any(x["status"] in ("Pendente","Em andamento") for x in preenchidas):
            st.warning("O acompanhamento está concluído, mas ainda há atividades abertas. Revise antes de salvar.")
    marcar_hoje=st.checkbox("Atualizar data para hoje ao salvar",value=False,key=sk+"_hoje",disabled=not can_summary)
    novo={"status":status,"atividades":[x["descricao"] for x in itens],
        "data_atualizacao":data_str(hoje_operacional()) if marcar_hoje else dt}
    if itens!=atividades_edicao(r) or "atividades_detalhes" in sr:novo["atividades_detalhes"]=itens
    modified={**r,"bairro":", ".join(summary_bairros),"bairros":summary_bairros,"resumo":novo}
    sujo=(novo!=sr or summary_bairros!=r["bairros"]) if rid else bool(summary_bairros or itens or status!="Pendente" or dt!=data_str(hoje_operacional()))
    valido=bool(can_summary and summary_bairros and (rid or catalogo_ok) and all(x["descricao"] for x in itens))
    S[summary_editor+"_draft"]={"dirty":bool(sujo and can_summary),"valid":valido,"key":sk,"rid":rid,"collection":"resumos","modified":modified}
    a,b=st.columns([1,2])
    if a.button("Cancelar / fechar",key=sk+"_close",use_container_width=True):
        pedir_navegacao("fechar",chave=summary_editor)
    if b.button("Salvar alterações do acompanhamento" if rid else "Salvar novo acompanhamento",
        disabled=not valido,key=sk+"_save",type="primary",use_container_width=True):
        try:
            updated,saved_id=upsert_record(p,modified,rid or None,collection="resumos")
            save(updated,"editar" if rid else "criar",row,fechar=summary_editor)
        except ValidationError as e:notice(e)
    if S.get("fo_nav_pendente"):
        processar_navegacao(prefix,p,row,inline=True)
        return
    if rid:
        mostrar_historico_registro(row,rid,"resumos",sk)
        if allowed("excluir"):
            with st.expander("Excluir acompanhamento"):
                st.caption("Somente o acompanhamento será removido; fichas e histórico permanecem.")
                confirmar=st.checkbox("Confirmar exclusão do acompanhamento",key=sk+"_confirm")
                if st.button("Excluir acompanhamento",key=sk+"_delete",disabled=not confirmar):
                    try:save(delete_record(p,rid,"resumos"),"excluir",row,fechar=summary_editor)
                    except ValidationError as e:notice(e)

def grupos_visiveis(filtro):
    for status,_,_ in GRUPOS_RESUMO:
        chave=lista_prefix+"_grupo_"+status
        S[chave]=S[chave+"_mem"]=filtro in ("Todos",status)

if tab_summary.open:
  with tab_summary:
    a,b=st.columns([4,1.4],vertical_alignment="center")
    a.subheader("Panorama das áreas em acompanhamento")
    if b.button("＋ Novo acompanhamento",key=summary_editor+"_new",disabled=not allowed("criar"),type="primary",use_container_width=True):
        abrir_editor(summary_editor,"")
    cols=st.columns(4)
    for col,(status,rotulo,icone) in zip(cols,[("Todos","Total",""),*GRUPOS_RESUMO[:3]]):
        n=len(resumos) if status=="Todos" else sum(r["resumo"]["status"]==status for r in resumos)
        col.button(f"{icone} {rotulo} · {n}",key=lista_prefix+"_ver_"+status,on_click=grupos_visiveis,args=(status,),use_container_width=True)
    pesquisa,expandir,recolher=st.columns([4,1.4,1.4],vertical_alignment="bottom")
    expandir.button("Expandir todos",on_click=grupos_visiveis,args=("Todos",),icon=":material/unfold_more:")
    recolher.button("Recolher todos",on_click=grupos_visiveis,args=("Nenhum",),icon=":material/unfold_less:")
    busca_key=lista_prefix+"_summary_search"
    lembrar_widget(busca_key,"")
    busca=memorizar_widget(busca_key,pesquisa.text_input("Pesquisar acompanhamentos por bairro",key=busca_key))
    visiveis=[r for r in sorted_records(resumos) if not busca or bairro_key(busca) in bairro_key(r["bairro"])]
    grupos=agrupar_acompanhamentos(visiveis)
    totais=agrupar_acompanhamentos(resumos)
    if busca:st.caption(f"{len(visiveis)} de {len(resumos)} acompanhamento(s) encontrado(s).")
    for situacao,rotulo,icone in GRUPOS_RESUMO:
        registros_grupo=grupos[situacao]
        if situacao=="Não informado" and not totais[situacao]:continue
        if busca and not registros_grupo:continue
        chave_grupo=lista_prefix+"_grupo_"+situacao+("_busca" if busca else "")
        aberto_padrao=bool(busca) or situacao=="Pendente"
        if any(x["id"]==S.get(summary_editor+"_foco") for x in registros_grupo):
            S[chave_grupo]=True
        if busca and S.get(chave_grupo+"_texto")!=busca:
            S[chave_grupo+"_texto"]=busca
            S[chave_grupo]=True
        lembrar_widget(chave_grupo,aberto_padrao)
        quantidade=str(len(registros_grupo)) if not busca else f"{len(registros_grupo)} de {len(totais[situacao])}"
        grupo=st.expander(f"{icone} {rotulo} ({quantidade})",expanded=aberto_padrao,key=chave_grupo,on_change="rerun")
        memorizar_widget(chave_grupo,S.get(chave_grupo,aberto_padrao))
        if not grupo.open:continue
        with grupo:
            lista_registros(registros_grupo,"resumos",summary_editor,busca,grupo=situacao)

def carregar_equivalencias_sessao(k):
    from ficha_operacional_integracoes_ui import listar_equivalencias
    from time import monotonic
    cache=S.get(k+"_cache")
    if cache and monotonic()-cache[0]<60:return cache[1]
    try:
        eq=listar_equivalencias()
        S[k+"_cache"]=(monotonic(),eq)
        return eq
    except Exception:
        st.caption("Equivalências permanentes indisponíveis; grafias padrão continuam reconhecidas.")
        return []

territorio_dialog=prefix+"_territorio_dialog"
@st.dialog("Configurações territoriais",width="large",dismissible=False)
def editar_equivalencias():
    cadastro_equivalencias(catalogo,allowed("editar"),prefix+"_equiv")
    if st.button("Fechar configurações",key=territorio_dialog+"_close"):
        S.pop(prefix+"_equiv_cache",None)
        fechar_editor(territorio_dialog)

if tab_detail.open or detail_editor in S:
  with tab_detail:
    if detail_editor not in S:
        a,b,c=st.columns([3,1.5,1.5],vertical_alignment="center")
        a.subheader("Fichas detalhadas")
        if b.button("＋ Nova ficha",key=detail_editor+"_new",disabled=not allowed("criar"),type="primary",use_container_width=True):
            for suffix in ("_origem","_inicial","_sequencia"):S.pop(detail_editor+suffix,None)
            abrir_editor(detail_editor,"")
        if c.button("Configurações territoriais",key=territorio_dialog+"_open",use_container_width=True):
            abrir_editor(territorio_dialog,"")
        if not p["demonstracao"] and allowed("editar"):
            with st.expander("Sincronização automática · "+("Ativa" if p.get("sincronizar") else "Desativada")):
                st.caption("Habilite apenas projetos em operação. Novas importações substituem indicadores sem proteção. A revisão manual permanece independente.")
                ativo=st.checkbox("Projeto operacional ativo",value=bool(p.get("sincronizar")),key=revprefix+"_sync")
                if st.button("Salvar configuração",disabled=ativo==bool(p.get("sincronizar"))):
                    save({**p,"sincronizar":ativo},"editar",row)
                if p.get("sincronizar"):
                    for col,fonte in zip(st.columns(2),FONTES):
                        if col.button("Sincronizar · "+FONTES[fonte],disabled=meta[pid]["revisao"]!=row["revisao"]):
                            msg,erro=executar(fonte,pid)
                            if not erro:S.pop("fo_sync_pendente_"+fonte,None)
                            S["fo_notice"]=msg or "Confira a configuração do projeto."
                            S.pop("fo_row",None)
                            st.rerun()
            for fonte in FONTES:
                if S.get("fo_sync_pendente_"+fonte):st.warning(S["fo_sync_pendente_"+fonte])
        cols=st.columns(4)
        hoje_fmt=data_str(hoje_operacional())
        atualizadas=sum(r["detalhes"]["data_atualizacao"]==hoje_fmt for r in records)
        cols[0].metric("Fichas cadastradas",len(records));cols[1].metric("Atualizadas hoje",atualizadas);cols[2].metric("A revisar",len(records)-atualizadas)
        cols[3].metric("Dados sincronizados hoje",sum(all(estado_fonte(x,f,hoje_fmt).startswith("🟢") for f in FONTES) for x in records))
        a,b=st.columns([3,1])
        busca_key=lista_prefix+"_detail_search";filtro_key=lista_prefix+"_detail_filter"
        lembrar_widget(busca_key,"");lembrar_widget(filtro_key,"Todas")
        busca_ficha=memorizar_widget(busca_key,a.text_input("Pesquisar fichas por bairro",key=busca_key))
        filtro=memorizar_widget(filtro_key,b.selectbox("Atualização",["Todas","Atualizadas hoje","A revisar"],key=filtro_key))
        fichas_visiveis=[r for r in sorted(records,key=lambda r:bairro_key(r["bairro"])) if (not busca_ficha or bairro_key(busca_ficha) in bairro_key(r["bairro"])) and
            (filtro=="Todas" or (r["detalhes"]["data_atualizacao"]==hoje_fmt)==(filtro=="Atualizadas hoje"))]
        lista_registros(fichas_visiveis,"fichas",detail_editor,(busca_ficha,filtro))
    else:
        rid=S[detail_editor]
        r=find_record(p,rid) if rid else {"bairro":"","bairros":S.get(detail_editor+"_inicial",[]),"detalhes":{}}
        d=r["detalhes"]
        dk=record_key(prefix,"fichas",r,rid)
        can=allowed("editar" if rid else "criar")
        equivalencias=carregar_equivalencias_sessao(prefix+"_equiv")
        with st.container(border=True):
            st.subheader(r["bairro"] if rid else "Nova ficha detalhada")
            if rid:st.caption("Última revisão operacional · "+(d["data_atualizacao"] or "Sem data"))
            topo=st.container()
            integracao=dict(r.get("integracao",{}))
            if p.get("sincronizar") or integracao:
                st.caption(" · ".join(FONTES[f]+" "+estado_fonte(r,f,data_str(hoje_operacional())) for f in FONTES))
            protegidas=[f for f,c in zip(FONTES,st.columns(2)) if c.checkbox("Proteger "+FONTES[f].lower()+" de importações",value=f in integracao.get("proteger",[]),key=dk+"_lock_"+f,disabled=not can)]
            with st.expander("1. Caracterização da região",expanded=not rid):
                selecionados=selecionar_bairros(r,dk,can,"Bairros desta ficha técnica, independentes dos acompanhamentos do Resumo Geral.",catalogo,catalogo_ok)
                if len(selecionados)>1:
                    st.caption("As informações técnicas abaixo serão compartilhadas pelos bairros selecionados.")
                localidades=st.text_area("Localidades abrangidas",d.get("localidades",""),key=dk+"_loc",disabled=not can)
                c1,c3=st.columns(2)
                c2,c4=st.columns(2)
                with c1: area=choose("Área de abrangência",AREA_OPTIONS,d.get("area_abrangencia"),dk+"_area",not can)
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
                                                        S.pop(prefix+"_equiv_cache",None)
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
                            eq_exibidas=[nome+" → "+", ".join(n.upper() for n in nomes)
                                for nome,nomes in resultado["correspondencias"].items()
                                if len(nomes)!=1 or normalizar_bairro(nome)!=nomes[0]]
                            if eq_exibidas:
                                with st.expander("Correspondências utilizadas"):
                                    for eq in eq_exibidas: st.caption(eq)
                    elif erro_base:
                        st.warning("Base de matrículas indisponível. Informe o valor manualmente, se conhecido.")
                    elif ausentes:
                        st.warning("Sem correspondência: "+", ".join(ausentes)+". Relacione os nomes na base ou informe o valor manualmente.")
                        if resultado and resultado["parcial"] is not None:
                            st.caption("Total parcial dos bairros encontrados: "+f'{resultado["parcial"]:,}'.replace(",",".")+
                                ". Não foi usado como total completo.")
                with c3: tipo=choose("Tipo de abastecimento",SUPPLY_OPTIONS,d.get("tipo_abastecimento"),dk+"_tipo",not can)
                with c4: dt=calendario("Atualização da ficha",d.get("data_atualizacao",""),dk+"_dt",novo=not rid,disabled=not can)
            with st.expander("2. Indicadores operacionais",expanded=True):
                indicadores(selecionados,equivalencias,hoje_operacional(),dk,can,automatico=not rid)
                econ=S.get(eco_key,econ)
                for sufixo,campo in (("_dia","reclamacoes_dia"),("_med","pressao_media"),("_min","pressao_minima"),("_max","pressao_maxima"),("_per","periodo_afericoes")):
                    if dk+sufixo not in S:S[dk+sufixo]=d.get(campo,"" if sufixo=="_per" else None)
                a,b=st.columns(2)
                with a: dia=st.number_input("Reclamações do Dia",min_value=0,value=None,step=1,key=dk+"_dia",disabled=not can)
                with b: mes=st.number_input("Reclamações Mensais",min_value=0,value=d.get("reclamacoes_mensais"),step=1,key=dk+"_mes",disabled=not can)
                st.markdown("**Pressões (mca)**")
                b,a,c=st.columns(3)
                with a: media=st.number_input("Média",value=None,step=0.1,format="%.2f",key=dk+"_med",disabled=not can)
                with b: minima=st.number_input("Menor",value=None,step=0.1,format="%.2f",key=dk+"_min",disabled=not can)
                with c: maxima=st.number_input("Maior",value=None,step=0.1,format="%.2f",key=dk+"_max",disabled=not can)
                periodo=st.text_input("Período das aferições",key=dk+"_per",disabled=not can)
                with st.expander("Selecionar período das aferições no calendário"):
                    intervalo=st.date_input("Início e fim",value=(),format="DD/MM/YYYY",key=dk+"_intervalo",disabled=not can)
                    def aplicar_periodo():
                        v=S.get(dk+"_intervalo",())
                        if len(v)==2: S[dk+"_per"]=data_str(v[0])+" a "+data_str(v[1])
                    st.button("Aplicar período",key=dk+"_apply_period",disabled=not can or len(intervalo)!=2,on_click=aplicar_periodo)
            with st.expander("3. Ativos na região",expanded=False):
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
                rasc=S[dk+"_ativos_rascunho"]
                if any(x["data_verificacao"] and x["verificado"]!="Sim" for x in rasc):
                    st.warning("Confira as datas dos ativos sem verificação confirmada.")
                if can:
                    def trocar_ativos(novos):
                        S[dk+"_ativos_base"]=novos
                        S[dk+"_ativos_versao"]+=1
                    a,b,c=st.columns(3)
                    if a.button("Adicionar ativo",key=dk+"_inserir",icon=":material/add:"):
                        trocar_ativos(rasc+[{"ativo":"","verificado":"","data_verificacao":""}])
                        st.rerun()
                    with b.popover("Remover ativo",icon=":material/delete:"):
                        for i,x in enumerate(rasc):
                            if st.button(x["ativo"] or "Linha vazia",key=dk+"_remove_"+str(i)):
                                S[dk+"_removido"]=(i,x)
                                trocar_ativos(rasc[:i]+rasc[i+1:])
                                st.rerun()
                    if c.button("Desfazer remoção",disabled=dk+"_removido" not in S,key=dk+"_undo"):
                        i,x=S.pop(dk+"_removido")
                        trocar_ativos(rasc[:i]+[x]+rasc[i:])
                        st.rerun()
            with st.expander("4. Observações operacionais",expanded=True):
                obs=st.text_area("Observações operacionais",d.get("observacoes",""),height=200,key=dk+"_obs",disabled=not can)
                if rid and st.button("Consultar observação anterior",key=dk+"_anterior"):
                    try:
                        entradas=historico_registro(listar_snapshots(pid,row["revisao"]),rid,"fichas")
                        antiga=next((x for x in entradas if x["registro"] and x["registro"]["detalhes"]["observacoes"]!=obs),None)
                        if antiga:
                            st.caption("Revisão "+str(antiga["revisao"]))
                            st.text(antiga["registro"]["detalhes"]["observacoes"] or "Sem observação")
                        else:st.caption("Sem observação anterior diferente.")
                    except (ErroPRISMA,ValidationError) as exc:notice(exc)
            marcar_hoje=st.checkbox("Atualizar data para hoje ao salvar",key=dk+"_hoje",disabled=not can)
            asset_list=[a for a in S[dk+"_ativos_rascunho"] if any(a.values())]
            modified={**r,"bairro":", ".join(selecionados),"bairros":selecionados,"detalhes":{"localidades":localidades,"area_abrangencia":area,
                "economias_ativas":econ,"tipo_abastecimento":tipo,"reclamacoes_dia":dia,
                "reclamacoes_mensais":mes,"pressao_media":media,"pressao_minima":minima,"pressao_maxima":maxima,
                "periodo_afericoes":periodo,"ativos":asset_list,"observacoes":obs,
                "data_atualizacao":data_str(hoje_operacional()) if marcar_hoje else dt}}
            if selecionados!=r.get("bairros",[]):integracao={}
            integracao.pop("proteger",None)
            if protegidas:integracao["proteger"]=protegidas
            for suf,campo in CAMPOS.items():
                if modified["detalhes"][campo]!=d.get(campo):
                    fonte="farol" if suf=="_dia" else "pressao"
                    integracao.pop(fonte,None)
                    integracao.pop(fonte+"_aviso",None)
            modified["integracao"]=integracao
            valido=bool(can and selecionados and (rid or catalogo_ok))
            try:
                if rid:sujo=normalize_detail(modified)["detalhes"]!=d or selecionados!=r["bairros"] or integracao!=r.get("integracao",{})
                else:
                    campos=modified["detalhes"]
                    sujo=bool(selecionados or any(v not in (None,"",[]) for k,v in campos.items() if k!="data_atualizacao") or dt!=data_str(hoje_operacional()))
                if valido:normalize_detail(modified)
            except ValidationError as exc:
                sujo=True
                valido=False
                st.warning(str(exc))
            S[detail_editor+"_draft"]={"dirty":bool(sujo and can),"valid":valido,"key":dk,"rid":rid,"collection":"fichas","modified":modified}
            with topo:
                a,b,c=st.columns([2,2,2],vertical_alignment="center")
                a.badge("Somente leitura" if not can else "Alterações não salvas" if sujo else "Ficha salva" if rid else "Nova ficha",color="gray" if not can else "orange" if sujo else "green")
                salvar_topo=b.button("Salvar ficha",key=dk+"_save_top",type="primary",disabled=not can or not selecionados or (not rid and not catalogo_ok),use_container_width=True)
                voltar=c.button("Voltar à lista",key=dk+"_back",use_container_width=True,help="Se houver alterações, escolha salvar ou descartar.")
                if voltar:pedir_navegacao("fechar",chave=detail_editor)
            a,b,c,e=st.columns([2,2,2,2])
            salvar_rodape=a.button("Salvar ficha" if rid else "Salvar nova ficha",disabled=not can or not selecionados or (not rid and not catalogo_ok),key=dk+"_save",type="primary",use_container_width=True)
            salvar_voltar=b.button("Salvar e voltar",disabled=not can or not selecionados or (not rid and not catalogo_ok),key=dk+"_save_back",use_container_width=True)
            ordem=[x for x in S.get(detail_editor+"_sequencia",[]) if x in names]
            proxima=ordem[ordem.index(rid)+1] if rid in ordem and ordem.index(rid)+1<len(ordem) else None
            salvar_proxima=c.button("Salvar e próxima",key=dk+"_save_next",disabled=not can or not selecionados or not proxima,use_container_width=True)
            if rid in ordem:
                pos=ordem.index(rid)
                with topo:
                    ant,meio,prox=st.columns([1,3,1])
                    meio.progress((pos+1)/len(ordem),text=f"Ficha {pos+1} de {len(ordem)}"+(" · Fim da sequência" if not proxima else ""))
                    if ant.button("Anterior",disabled=pos==0,icon=":material/chevron_left:",key=dk+"_prev"):
                        pedir_navegacao("sequencia",chave=detail_editor,rid=ordem[pos-1])
                    if prox.button("Próxima",disabled=not proxima,icon=":material/chevron_right:",key=dk+"_next"):
                        pedir_navegacao("sequencia",chave=detail_editor,rid=proxima)
            if e.button("Voltar",key=dk+"_discard_back",use_container_width=True):pedir_navegacao("fechar",chave=detail_editor)
            if salvar_topo or salvar_rodape or salvar_voltar or salvar_proxima:
                S[detail_editor+"_foco"]=rid
                try:
                    updated,saved_id=upsert_record(p,modified,rid or None)
                    save(updated,"editar" if rid else "criar",row,focus=None if salvar_voltar else ("fichas",proxima if salvar_proxima else saved_id),
                        fechar=detail_editor if salvar_voltar else None)
                except ValidationError as e:notice(e)
        mostrar_historico_registro(row,rid,"fichas",dk)
        if rid and allowed("excluir"):
            with st.expander("Excluir ficha"):
                st.caption("Remove somente esta ficha detalhada. O Resumo Geral e as versões anteriores são preservados.")
                confirmed=st.checkbox("Confirmar exclusão de "+names[rid],key=dk+"_confirm")
                if st.button("Excluir ficha",disabled=not confirmed,key=dk+"_delete"):
                    try: save(delete_record(p,rid),"excluir",row,fechar=detail_editor)
                    except ValidationError as e: notice(e)


def consultar_versoes_pdf():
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
            if S.get("fo_pdf") and S["fo_pdf"][0][0]!=revprefix+"_history_"+str(rev):S.pop("fo_pdf",None)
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

def preparar_selecao_pdf(chave,opcoes,padrao):
    """Descarta IDs removidos e não reinclui automaticamente exclusões manuais."""
    lembrar_widget(chave,list(padrao))
    validos=[x for x in S[chave] if x in opcoes]
    if list(S[chave])!=validos:S[chave]=validos

def filtros_pdf():
    st.caption("Escolha os registros desta emissão. Os demais permanecem salvos no projeto.")
    k=lista_prefix+"_pdf"
    resumo_por_id={r["id"]:r for r in sorted_records(resumos)}
    ficha_por_id={r["id"]:r for r in sorted(records,key=lambda r:bairro_key(r["bairro"]))}
    rs=list(resumo_por_id);fs=list(ficha_por_id)
    srkey=k+"_resumos";fdkey=k+"_fichas";stkey=k+"_status"
    status_opcoes=[*STATUS_OPTIONS,"Não informado"]
    preparar_selecao_pdf(srkey,rs,rs)
    preparar_selecao_pdf(fdkey,fs,fs)
    preparar_selecao_pdf(stkey,status_opcoes,status_opcoes)
    # Callbacks alteram o estado antes dos widgets, sem criar uma revisão.
    def todos_resumos():
        S[srkey]=list(rs);S[stkey]=list(status_opcoes)
    def nao_concluidos():
        S[srkey]=list(rs);S[stkey]=[s for s in status_opcoes if s!="Concluído"]
    bairros=sorted({nome for r in resumos+records for nome in r["bairros"]},key=bairro_key)
    exc=k+"_exc"
    preparar_selecao_pdf(exc,bairros,[])
    def atalho(tipo):
        todos_resumos()
        S[fdkey]=list(fs)
        S[exc]=[]
        if tipo=="resumo":S[fdkey]=[]
        if tipo=="fichas":S[srkey]=[]
        if tipo=="abertos":
            nao_concluidos()
            usar_bairros()
    def usar_bairros():
        selecionados=selecionar_resumos(resumos,S.get(srkey,[]),S.get(stkey,[]))
        S[fdkey]=fichas_dos_bairros(resumos,records,selecionados)
    for col,(titulo,tipo) in zip(st.columns(4),[("Completo","todos"),("Em aberto e fichas","abertos"),("Só resumo","resumo"),("Só fichas","fichas")]):
        col.button(titulo,key=k+"_rapido_"+tipo,on_click=atalho,args=(tipo,),use_container_width=True)
    filtro=k+"_expandido"
    if S.pop("fo_fechar_filtros",False):S[filtro]=False
    with st.expander("Personalizar inclusão e exclusão de bairros",expanded=True,key=filtro,on_change="rerun"):
        excluir=memorizar_widget(exc,st.multiselect("Excluir bairros desta emissão",bairros,key=exc,placeholder="Nenhum bairro excluído"))
        st.markdown("#### Resumo Geral")
        a,b,c=st.columns(3)
        a.button("Todos os acompanhamentos",key=k+"_rs_todos",on_click=todos_resumos,use_container_width=True)
        b.button("Não concluídos",key=k+"_rs_abertos",on_click=nao_concluidos,use_container_width=True)
        c.button("Limpar resumo",key=k+"_rs_limpar",on_click=lambda:S.__setitem__(srkey,[]),use_container_width=True)
        status=memorizar_widget(stkey,st.multiselect("Status incluídos no resumo",status_opcoes,key=stkey,placeholder="Selecione os status"))
        sr=memorizar_widget(srkey,st.multiselect("Acompanhamentos no PDF",rs,key=srkey,
            format_func=lambda rid:resumo_por_id[rid]["bairro"]+" · "+status_resumo(resumo_por_id[rid]),
            placeholder="Pesquisar ou selecionar bairros"))
        ids_resumos=selecionar_resumos(resumos,sr,status)
        if len(ids_resumos)!=len(sr):
            st.caption(f"{len(sr)-len(ids_resumos)} acompanhamento(s) selecionado(s) não serão incluídos por causa do filtro de status.")
        st.markdown("#### Fichas Detalhadas")
        a,b,c=st.columns(3)
        a.button("Todas as fichas",key=k+"_fd_todos",on_click=lambda:S.__setitem__(fdkey,list(fs)),use_container_width=True)
        b.button("Usar bairros do resumo",key=k+"_fd_bairros",on_click=usar_bairros,use_container_width=True,
            help="Seleciona fichas com pelo menos um bairro em comum; a ficha inteira será incluída.")
        c.button("Limpar fichas",key=k+"_fd_limpar",on_click=lambda:S.__setitem__(fdkey,[]),use_container_width=True)
        ids_fichas=memorizar_widget(fdkey,st.multiselect("Fichas detalhadas no PDF",fs,key=fdkey,
            format_func=lambda rid:ficha_por_id[rid]["bairro"],placeholder="Pesquisar ou selecionar bairros"))
        st.caption("Cada registro é incluído integralmente, inclusive quando abrange mais de um bairro. A seleção das fichas é independente do status do resumo.")
    fora={bairro_key(x) for x in excluir}
    def retirar(ids,indice):
        incluidos=[]
        for rid in ids:
            r=indice[rid]
            if any(bairro_key(b) in fora for b in r["bairros"]):
                if len(r["bairros"])>1:
                    st.warning("Registro compartilhado excluído por inteiro · "+r["bairro"])
            else:incluidos.append(rid)
        return incluidos
    ids_resumos=retirar(ids_resumos,resumo_por_id)
    ids_fichas=retirar(ids_fichas,ficha_por_id)
    if excluir:st.caption("Bairros excluídos · "+", ".join(excluir))
    comuns={bairro_key(b) for rid in ids_resumos for b in resumo_por_id[rid]["bairros"]}
    for rid in ids_fichas:
        f=ficha_por_id[rid]
        if len(f["bairros"])>1 and any(bairro_key(b) not in comuns for b in f["bairros"]):
            st.warning("Ficha compartilhada incluída integralmente · "+f["bairro"])
    recorte=recorte_relatorio(p,ids_resumos,ids_fichas)
    a,b=st.columns(2)
    a.metric("Acompanhamentos incluídos",f"{len(recorte['resumos'])} de {len(resumos)}")
    b.metric("Fichas incluídas",f"{len(recorte['fichas'])} de {len(records)}")
    if not recorte["resumos"] and not recorte["fichas"]:
        S.pop("fo_pdf",None)
        st.warning("Selecione pelo menos um acompanhamento ou uma ficha para gerar o PDF.")
        return
    st.caption("Os indicadores e a paginação do PDF serão calculados com os registros desta seleção. O PDF usa apenas informações salvas.")
    pdf_area(recorte,revprefix+"_current")

if tab_pdf.open:
  with tab_pdf:
    st.subheader("Relatório consolidado")
    st.caption("A4 paisagem · Capa · Resumo Geral · Fichas detalhadas · Paginação dinâmica.")
    st.caption("A competência da capa é a data da emissão, inclusive na reexportação histórica.")
    modo_key=lista_prefix+"_pdf_modo"
    lembrar_widget(modo_key,"Emissão atual")
    modo=memorizar_widget(modo_key,st.radio("Versão do relatório",["Emissão atual","Consultar versões anteriores"],
        key=modo_key,horizontal=True))
    if modo=="Consultar versões anteriores":
        if S.get("fo_pdf") and "_current" in S["fo_pdf"][0][0]:S.pop("fo_pdf",None)
        consultar_versoes_pdf()
    else:
        if int(meta[pid]["revisao"])!=int(row["revisao"]):
            S.pop("fo_pdf",None)
            st.warning("O projeto foi atualizado em outra sessão. Recarregue antes de emitir a versão atual.")
        elif allowed("relatorios"):filtros_pdf()
        else:st.caption("Seu perfil não possui permissão para gerar relatórios.")

# Apenas um diálogo por execução. O popup fica independente da listagem.
if summary_editor in S:
    editar_resumo(S[summary_editor])
elif S.get("fo_nav_pendente"):
    processar_navegacao(prefix,p,row)
elif territorio_dialog in S:
    editar_equivalencias()
