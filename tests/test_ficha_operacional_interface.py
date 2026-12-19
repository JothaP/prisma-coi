"""AppTest de regressão da interface, com banco e catálogo simulados."""
from pathlib import Path
from datetime import date
import copy
import sys
import types
import pytest
from streamlit.testing.v1 import AppTest
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from ficha_operacional_core import new_project, upsert_record, normalize_project, hoje_operacional

def instalar(monkeypatch, projeto):
    p=copy.deepcopy(projeto)
    memoria={"id":"projeto-teste","revisao":1,"dados":p,"atualizado_em":"2026-12-01T12:00:00+00:00"}
    snapshots=[{"revisao":1,"dados":copy.deepcopy(p),"registrado_em":memoria["atualizado_em"],"acao":"criar"}]
    class ErroPRISMA(RuntimeError): pass
    mod=types.ModuleType("prisma_backend"); mod.ErroPRISMA=ErroPRISMA
    auth=types.ModuleType("auth"); auth.exigir_acesso_modulo=lambda *args:None
    auth.exigir_acao=lambda *args:None; auth.pode_executar_acao=lambda *args:True
    cat=types.ModuleType("ficha_operacional_bairros")
    cat.listar_bairros_teresina=lambda:["A","B","C"]
    eco=types.ModuleType("ficha_operacional_economias")
    eco.normalizar_bairro=lambda v:v.strip().casefold()
    def consulta(bairros,associacoes=None,equivalencias=()):
        associa=associacoes or {}
        fontes=set()
        ausentes=[]
        correspondencias={}
        for b in bairros:
            found=associa.get(b.lower(),[]) if b=="C" else [b.lower()]
            if found: fontes.update(found); correspondencias[b]=found
            else: ausentes.append(b)
        parcial=sum({"a":100,"b":200}[b] for b in fontes) if fontes else None
        return {"total":None if ausentes else parcial,"parcial":parcial,"ausentes":tuple(ausentes),
            "opcoes":["a","b"],"sugestoes":{"C":["a","b"]},"correspondencias":correspondencias}
    eco.consultar_economias=consulta
    be=types.ModuleType("ficha_operacional_backend")
    be.listar_projetos=lambda:[{"id":memoria["id"],"revisao":memoria["revisao"],"data_relatorio":memoria["dados"]["data_relatorio"]}]
    be.abrir_projeto=lambda pid:copy.deepcopy(memoria)
    be.listar_historico=lambda pid:[{k:v for k,v in x.items() if k!="dados"} for x in reversed(snapshots)]
    be.listar_snapshots=lambda pid,rev,apos=0:copy.deepcopy([x for x in snapshots if apos<x["revisao"]<=rev])
    be.abrir_revisao=lambda pid,rev:copy.deepcopy(next(x for x in snapshots if x["revisao"]==rev))
    def gravar(dados,acao,anterior):
        novo=normalize_project(dados)
        if novo!=memoria["dados"]:
            assert anterior["revisao"]==memoria["revisao"]
            memoria["revisao"]+=1
            memoria["dados"]=copy.deepcopy(novo)
            snapshots.append({"revisao":memoria["revisao"],"dados":copy.deepcopy(novo),"registrado_em":memoria["atualizado_em"],"acao":acao})
        return copy.deepcopy(memoria),""
    be.gravar_projeto=gravar
    import ficha_operacional_integracoes_ui as iu
    monkeypatch.setattr(iu,"listar_equivalencias",lambda:[])
    monkeypatch.setattr(iu,"consultar_pressao",lambda bairros,eq,hoje:{"n":2,"sem":[],"invalidas":0,"valores":{"_min":0.0,"_med":5.0,"_max":10.0,"_per":"01/12/2026"}})
    monkeypatch.setattr(iu,"consultar_farol",lambda bairros,eq,hoje:{"aplicavel":True,"total":12,"atualizado":"04/12/2026 08:00:00"})
    monkeypatch.setattr(iu,"consultar_ativos",lambda bairros,eq:{"ativos":["PL-THE-PCO0004 — THE-148"],"sem":[]})
    for x in [mod,auth,cat,eco,be]: monkeypatch.setitem(sys.modules,x.__name__,x)
    at=AppTest.from_file(str(ROOT/"pages/4_5_Ficha_Operacional.py"),default_timeout=20)
    at.session_state["prisma_usuario_id"]="ator-teste"
    return at,memoria

def widget(seq,label):
    return next(x for x in seq if x.label==label)

def rodar(at):
    at.run()
    assert not at.exception, [x.message for x in at.exception]

def aba(at,nome):
    at.session_state["fo_nav_destino"]=nome
    rodar(at)

def abrir(at,colecao,rid=None):
    aba(at,"Ficha Detalhada" if colecao=="fichas" else "Resumo Geral")
    if colecao=="resumos" and rid:
        widget(at.button,"Expandir todos").click();rodar(at)
    if rid:
        w=next(x for x in at.button if x.key and x.key.endswith("_"+colecao+"_editor_open_"+rid))
    else:
        w=widget(at.button,"＋ Novo acompanhamento" if colecao=="resumos" else "＋ Nova ficha")
    w.click();rodar(at)

def test_edicao_e_calendarios(monkeypatch):
    p,sid=upsert_record(new_project(),{"bairros":["A"],"resumo":{"status":"Pendente","data_atualizacao":"15/11/2026"}},collection="resumos")
    p,did=upsert_record(p,{"bairros":["B"],"detalhes":{"observacoes":"antes","ativos":[{"ativo":"POÇO","verificado":"Sim","data_verificacao":"15/11/2026"}]}})
    at,mem=instalar(monkeypatch,p);rodar(at)
    abrir(at,"fichas",did)
    widget(at.text_area,"Observações operacionais").set_value("rascunho técnico")
    rodar(at)
    abrir(at,"resumos",sid)
    assert widget(at.date_input,"Data de atualização do resumo").value==date(2026,11,15)
    widget(at.radio,"Status geral").set_value("Concluído")
    widget(at.date_input,"Data de atualização do resumo").set_value(date(2026,11,30))
    rodar(at)
    widget(at.button,"Salvar alterações do acompanhamento").click();rodar(at)
    assert mem["dados"]["resumos"][0]["id"]==sid
    assert mem["dados"]["resumos"][0]["resumo"]["status"]=="Concluído"
    assert mem["dados"]["resumos"][0]["resumo"]["data_atualizacao"]=="30/11/2026"
    assert widget(at.text_area,"Observações operacionais").value=="rascunho técnico"
    widget(at.date_input,"Atualização da ficha").set_value(date(2026,11,29));rodar(at)
    widget(at.button,"Salvar ficha").click();rodar(at)
    d=mem["dados"]["fichas"][0]
    assert d["id"]==did and d["detalhes"]["observacoes"]=="rascunho técnico"
    assert d["detalhes"]["ativos"][0]["data_verificacao"]=="15/11/2026"

def test_criar_com_datas_e_foco(monkeypatch):
    at,mem=instalar(monkeypatch,new_project());rodar(at)
    abrir(at,"resumos")
    assert widget(at.date_input,"Data de atualização do resumo").value==hoje_operacional()
    widget(at.multiselect,"Bairros (Obrigatório)").set_value(["A"]);rodar(at)
    widget(at.button,"Salvar novo acompanhamento").click();rodar(at)
    assert len(mem["dados"]["resumos"])==1 and not mem["dados"]["fichas"]
    abrir(at,"fichas")
    assert widget(at.date_input,"Atualização da ficha").value==hoje_operacional()
    widget(at.multiselect,"Bairros (Obrigatório)").set_value(["B"]);rodar(at)
    assert widget(at.number_input,"Reclamações do Dia").value==12
    widget(at.button,"Salvar e voltar").click();rodar(at)
    assert len(mem["dados"]["fichas"])==1
    assert not any(x.label=="Observações operacionais" for x in at.text_area)

def test_economias_automaticas_e_edicao(monkeypatch):
    p,did=upsert_record(new_project(),{"bairros":["A"],"detalhes":{"economias_ativas":99}})
    at,mem=instalar(monkeypatch,p);rodar(at);abrir(at,"fichas",did)
    campo="Economias Ativas (aproximado)"
    assert widget(at.number_input,campo).value==99
    widget(at.button,"Usar valor da base").click();rodar(at)
    assert widget(at.number_input,campo).value==100
    widget(at.multiselect,"Bairros (Obrigatório)").set_value(["A","B"]);rodar(at)
    assert widget(at.number_input,campo).value==300
    widget(at.number_input,campo).set_value(310);rodar(at)
    widget(at.text_area,"Observações operacionais").set_value("teste");rodar(at)
    assert widget(at.number_input,campo).value==310
    widget(at.button,"Salvar ficha").click();rodar(at)
    assert mem["dados"]["fichas"][0]["id"]==did
    assert mem["dados"]["fichas"][0]["detalhes"]["economias_ativas"]==310
    widget(at.multiselect,"Bairros (Obrigatório)").set_value(["C"]);rodar(at)
    assert widget(at.number_input,campo).value is None
    widget(at.multiselect,"Correspondência de C").set_value(["a"]);rodar(at)
    assert widget(at.number_input,campo).value==100

def test_integracao_e_ativos(monkeypatch):
    p,did=upsert_record(new_project(),{"bairros":["A"],"detalhes":{"ativos":[{"ativo":"POÇO","verificado":"Sim","data_verificacao":"15/11/2026"}]}})
    at,mem=instalar(monkeypatch,p);rodar(at);abrir(at,"fichas",did)
    widget(at.button,"Atualizar dados integrados").click();rodar(at)
    assert widget(at.number_input,"Reclamações do Dia").value==12
    assert widget(at.number_input,"Menor").value==0.0
    assert widget(at.number_input,"Média").value==5.0
    assert widget(at.number_input,"Maior").value==10.0
    widget(at.multiselect,"Selecionar ativos dos bairros").set_value(["PL-THE-PCO0004 — THE-148"]);rodar(at)
    widget(at.button,"Salvar ficha").click();rodar(at)
    d=mem["dados"]["fichas"][0]["detalhes"]
    assert d["reclamacoes_dia"]==12 and d["pressao_media"]==5
    assert d["ativos"][0]["verificado"]=="Sim" and len(d["ativos"])==2
    assert d["ativos"][1]["verificado"]=="Não"

def test_reclamacoes_com_aviso_de_cobertura(monkeypatch):
    p,did=upsert_record(new_project(),{"bairros":["A"],"detalhes":{"reclamacoes_dia":99}})
    at,mem=instalar(monkeypatch,p)
    import ficha_operacional_integracoes_ui as iu
    monkeypatch.setattr(iu,"consultar_farol",lambda bairros,eq,hoje:{
        "aplicavel":True,"total":18,"atualizado":"04/12/2026 08:00:00",
        "cobertura_incerta":True,"sem_id":1,"sem_bairro":1,"sem_data":0})
    rodar(at);abrir(at,"fichas",did)
    widget(at.button,"Atualizar dados integrados").click();rodar(at)
    assert widget(at.number_input,"Reclamações do Dia").value==99
    widget(at.button,"Aplicar atualização").click();rodar(at)
    assert widget(at.number_input,"Reclamações do Dia").value==18
    assert any("Quantidade localizada na base" in w.value for w in at.warning)
    assert mem["dados"]["fichas"][0]["detalhes"]["reclamacoes_dia"]==99
    widget(at.button,"Salvar ficha").click();rodar(at)
    assert mem["dados"]["fichas"][0]["detalhes"]["reclamacoes_dia"]==18

def test_status_individuais_e_pdf_textual(monkeypatch):
    p,sid=upsert_record(new_project(),{"bairros":["A"],"resumo":{"status":"Em andamento","atividades":["Mapeamento","Validar ativo"]}},collection="resumos")
    at,mem=instalar(monkeypatch,p);rodar(at);abrir(at,"resumos",sid)
    sts=[x for x in at.selectbox if x.label=="Status da atividade"]
    assert [x.value for x in sts]==["Não informado","Não informado"]
    sts[0].set_value("Concluído");sts[1].set_value("Pendente");rodar(at)
    widget(at.button,"Salvar alterações do acompanhamento").click();rodar(at)
    r=mem["dados"]["resumos"][0]["resumo"]
    assert r["status"]=="Em andamento"
    assert r["atividades"]==["Mapeamento","Validar ativo"]
    assert [x["status"] for x in r["atividades_detalhes"]]==["Concluído","Pendente"]
    abrir(at,"resumos",sid)
    assert [x.value for x in at.selectbox if x.label=="Status da atividade"]==["Concluído","Pendente"]


def test_salvar_e_proxima_ficha(monkeypatch):
    p,a=upsert_record(new_project(),{"bairros":["A"],"detalhes":{"observacoes":"antes"}})
    p,b=upsert_record(p,{"bairros":["B"],"detalhes":{"observacoes":"segunda"}})
    at,mem=instalar(monkeypatch,p);rodar(at);abrir(at,"fichas",a)
    widget(at.text_area,"Observações operacionais").set_value("primeira atualizada");rodar(at)
    widget(at.button,"Salvar e próxima").click();rodar(at)
    assert mem["dados"]["fichas"][0]["detalhes"]["observacoes"]=="primeira atualizada"
    assert widget(at.text_area,"Observações operacionais").value=="segunda"


def test_navegacao_preserva_aba_e_filtros(monkeypatch):
    p=new_project()
    ids=[]
    for i in range(15):
        p,rid=upsert_record(p,{"bairros":[f"BAIRRO {i:02d}"],"detalhes":{"observacoes":"antes"}})
        ids.append(rid)
    at,mem=instalar(monkeypatch,p);rodar(at)
    aba(at,"Ficha Detalhada")
    widget(at.text_input,"Pesquisar fichas por bairro").set_value("BAIRRO");rodar(at)
    widget(at.number_input,"Página da lista").set_value(2);rodar(at)
    abrir(at,"fichas",ids[12])
    assert at.session_state["fo_aba_ativa"]=="Ficha Detalhada"
    assert not widget(at.button,"↻ Atualizar").disabled
    widget(at.text_area,"Observações operacionais").set_value("alterado");rodar(at)
    widget(at.button,"Salvar e voltar").click();rodar(at)
    assert at.session_state["fo_aba_ativa"]=="Ficha Detalhada"
    assert widget(at.text_input,"Pesquisar fichas por bairro").value=="BAIRRO"
    assert widget(at.number_input,"Página da lista").value==2
    assert mem["dados"]["fichas"][12]["detalhes"]["observacoes"]=="alterado"

def test_navegacao_confirmacao_rascunho(monkeypatch):
    p,did=upsert_record(new_project(),{"bairros":["A"],"detalhes":{"observacoes":"salvo","economias_ativas":100}})
    at,mem=instalar(monkeypatch,p);rodar(at);abrir(at,"fichas",did)
    widget(at.text_area,"Observações operacionais").set_value("rascunho");rodar(at)
    widget(at.button,"Voltar à lista").click();rodar(at)
    assert widget(at.button,"Salvar e continuar")
    widget(at.button,"Cancelar").click();rodar(at)
    assert widget(at.text_area,"Observações operacionais").value=="rascunho"
    assert at.session_state["fo_aba_ativa"]=="Ficha Detalhada"
    widget(at.button,"Voltar à lista").click();rodar(at)
    widget(at.button,"Salvar e continuar").click();rodar(at)
    assert mem["dados"]["fichas"][0]["detalhes"]["observacoes"]=="rascunho"
    assert at.session_state["fo_aba_ativa"]=="Ficha Detalhada"
    abrir(at,"fichas",did)
    widget(at.text_area,"Observações operacionais").set_value("descartar");rodar(at)
    widget(at.button,"↻ Atualizar").click();rodar(at)
    widget(at.button,"Descartar alterações").click();rodar(at)
    assert mem["dados"]["fichas"][0]["detalhes"]["observacoes"]=="rascunho"
    assert not any(x.label=="Observações operacionais" for x in at.text_area)

def test_resumo_pendencias_e_concluidas(monkeypatch):
    from ficha_operacional_core import atividades_edicao
    p,sid=upsert_record(new_project(),{"bairros":["A"],"resumo":{"status":"Em andamento","atividades":["Finalizada A","Finalizada B","Mapeamento","Verificar ativo","Legada"]}},collection="resumos")
    r=p["resumos"][0];itens=atividades_edicao(r)
    for item,status in zip(itens,["Concluído","Concluído","Pendente","Em andamento","Não informado"]):item["status"]=status
    p,_=upsert_record(p,{**r,"resumo":{**r["resumo"],"atividades_detalhes":itens}},sid,collection="resumos")
    at,mem=instalar(monkeypatch,p);rodar(at)
    widget(at.button,"Expandir todos").click();rodar(at)
    textos=[x.value for x in at.text]
    assert any("Mapeamento (Pendente)" in x for x in textos)
    assert any("Verificar ativo (Em andamento)" in x for x in textos)
    assert any("Legada (Não informado)" in x for x in textos)
    assert any("2 atividades concluídas" in x.proto.popover.label for x in at.get("popover"))
    assert not any("Finalizada A (Concluído)" in x for x in textos)
    assert mem["dados"]==p

def test_separar_atividades():
    from ficha_operacional_navegacao import separar_atividades,rotulo_concluidas
    dados=[{"descricao":str(i),"status":s} for i,s in enumerate(["Concluído","Em andamento","Não informado","Pendente","Concluído"])]
    abertas,feitas=separar_atividades(dados)
    assert [x["status"] for x in abertas]==["Pendente","Em andamento","Não informado"]
    assert len(feitas)==2 and rotulo_concluidas(2)=="2 atividades concluídas"
    assert rotulo_concluidas(1)=="1 atividade concluída"
    assert separar_atividades(feitas)==([],feitas)
    assert dados[0]["status"]=="Concluído"


def test_grupos_resumo_e_historico_sob_demanda(monkeypatch):
    p=new_project()
    for b,s in [("PEND_A","Pendente"),("AND_B","Em andamento"),("CON_C","Concluído"),("LEG_D","")]:
        p,_=upsert_record(p,{"bairros":[b],"resumo":{"status":s}},collection="resumos")
    at,mem=instalar(monkeypatch,p)
    backend=sys.modules["ficha_operacional_backend"]
    original=backend.listar_historico
    chamadas=[]
    def consultar(pid):
        chamadas.append(pid);return original(pid)
    monkeypatch.setattr(backend,"listar_historico",consultar)
    rodar(at)
    assert [x.label for x in at.tabs]==["Resumo Geral","Ficha Detalhada","Relatório PDF"]
    labels=[x.label for x in at.expander]
    assert all(any(t in l for l in labels) for t in ["Pendentes (1)","Em andamento (1)","Concluídos (1)","Sem status informado (1)"])
    assert not chamadas
    assert not any(x.label=="Filtrar status" for x in at.multiselect)
    widget(at.text_input,"Pesquisar acompanhamentos por bairro").set_value("PEND");rodar(at)
    labels=[x.label for x in at.expander]
    assert any("Pendentes (1 de 1)" in l for l in labels)
    assert not any("Concluídos" in l for l in labels)
    aba(at,"Relatório PDF")
    widget(at.radio,"Versão do relatório").set_value("Consultar versões anteriores");rodar(at)
    assert chamadas==["projeto-teste"]
    widget(at.button,"Abrir revisão").click();rodar(at)
    assert any(x.label=="Gerar e pré-visualizar PDF" for x in at.button)
    assert mem["dados"]==p

def test_filtros_pdf_independentes_e_invalidacao(monkeypatch):
    import fitz
    p=new_project()
    p,a=upsert_record(p,{"bairros":["AREA_A"],"resumo":{"status":"Em andamento","atividades":["TAREFA_A"]}},collection="resumos")
    p,b=upsert_record(p,{"bairros":["AREA_B"],"resumo":{"status":"Concluído","atividades":["TAREFA_B"]}},collection="resumos")
    p,fa=upsert_record(p,{"bairros":["AREA_A","AREA_C"],"detalhes":{"observacoes":"DETALHE_AC"}})
    p,fb=upsert_record(p,{"bairros":["AREA_B"],"detalhes":{"observacoes":"DETALHE_B"}})
    at,mem=instalar(monkeypatch,p);rodar(at)
    aba(at,"Relatório PDF")
    widget(at.button,"Não concluídos").click();rodar(at)
    assert "Concluído" not in widget(at.multiselect,"Status incluídos no resumo").value
    # Atalho do resumo usa o conjunto efetivo e nunca recorta uma ficha de vários bairros.
    widget(at.button,"Usar bairros do resumo").click();rodar(at)
    assert widget(at.multiselect,"Fichas detalhadas no PDF").value==[fa]
    widget(at.button,"Gerar e pré-visualizar PDF").click();rodar(at)
    with fitz.open(stream=at.session_state["fo_pdf"][1],filetype="pdf") as doc:
        txt="\n".join(pg.get_text() for pg in doc)
        assert "TAREFA_A" in txt and "TAREFA_B" not in txt
        assert "DETALHE_AC" in txt and "DETALHE_B" not in txt and "AREA_C" in txt
    assert mem["dados"]==p and mem["revisao"]==1
    widget(at.multiselect,"Fichas detalhadas no PDF").set_value([fb]);rodar(at)
    assert "fo_pdf" not in at.session_state
    widget(at.button,"Gerar e pré-visualizar PDF").click();rodar(at)
    with fitz.open(stream=at.session_state["fo_pdf"][1],filetype="pdf") as doc:
        txt="\n".join(pg.get_text() for pg in doc)
        assert "TAREFA_A" in txt and "TAREFA_B" not in txt
        assert "DETALHE_B" in txt and "DETALHE_AC" not in txt
    widget(at.button,"Limpar resumo").click();rodar(at)
    widget(at.button,"Limpar fichas").click();rodar(at)
    assert not any(x.label=="Gerar e pré-visualizar PDF" for x in at.button)
    assert "fo_pdf" not in at.session_state
    widget(at.button,"Todos os acompanhamentos").click();rodar(at)
    widget(at.button,"Todas as fichas").click();rodar(at)
    assert set(widget(at.multiselect,"Acompanhamentos no PDF").value)=={a,b}
    assert set(widget(at.multiselect,"Fichas detalhadas no PDF").value)=={fa,fb}
    assert mem["dados"]==p and mem["revisao"]==1

def test_recorte_pdf_sem_inferir_subarea():
    from ficha_operacional_navegacao import fichas_dos_bairros,recorte_relatorio,selecionar_resumos,agrupar_acompanhamentos
    p=new_project()
    p,s=upsert_record(p,{"bairros":["Itararé II"],"resumo":{"status":"Em andamento"}},collection="resumos")
    p,f=upsert_record(p,{"bairros":["Itararé"],"detalhes":{"economias_ativas":500}})
    p,g=upsert_record(p,{"bairros":["Itararé II","Outro"],"detalhes":{"economias_ativas":100}})
    assert fichas_dos_bairros(p["resumos"],p["fichas"],[s])==[g]
    assert selecionar_resumos(p["resumos"],[s],["Concluído"])==[]
    assert len(agrupar_acompanhamentos(p["resumos"])["Em andamento"])==1
    copia=recorte_relatorio(p,[],[g])
    assert not copia["resumos"] and len(copia["fichas"])==1
    assert copia["fichas"][0]["bairros"]==["Itararé II","Outro"]
    copia["fichas"][0]["detalhes"]["economias_ativas"]=999
    assert p["fichas"][1]["detalhes"]["economias_ativas"]==100

def test_revisao_filtrada_e_volta(monkeypatch):
    p=new_project()
    for bairro in "ABC":
        p,rid=upsert_record(p,{"bairros":[bairro],"detalhes":{"observacoes":bairro,"data_atualizacao":hoje_operacional().strftime("%d/%m/%Y") if bairro=="B" else ""}})
        if bairro=="A":primeira=rid
    at,mem=instalar(monkeypatch,p);rodar(at);aba(at,"Ficha Detalhada")
    widget(at.selectbox,"Atualização").set_value("A revisar");rodar(at)
    abrir(at,"fichas",primeira)
    widget(at.checkbox,"Atualizar data para hoje ao salvar").check();rodar(at)
    widget(at.button,"Salvar e próxima").click();rodar(at)
    assert widget(at.text_area,"Observações operacionais").value=="C"
    widget(at.button,"Anterior").click();rodar(at)
    if any(x.label=="Descartar alterações" for x in at.button):
        widget(at.button,"Descartar alterações").click();rodar(at)
    assert widget(at.text_area,"Observações operacionais").value=="A"

def test_atalho_e_status_legado(monkeypatch):
    p,rid=upsert_record(new_project(),{"bairros":["A"],"resumo":{"status":""}},collection="resumos")
    at,mem=instalar(monkeypatch,p);rodar(at)
    abrir(at,"resumos",rid)
    assert widget(at.radio,"Status geral").value is None
    widget(at.button,"Salvar alterações do acompanhamento").click();rodar(at)
    assert mem["dados"]["resumos"][0]["resumo"]["status"]==""
    widget(at.button,"Expandir todos").click();rodar(at)
    widget(at.button,"Criar ficha").click();rodar(at)
    assert widget(at.multiselect,"Bairros (Obrigatório)").value==["A"]
    widget(at.button,"Salvar e voltar").click();rodar(at)
    assert at.session_state["fo_aba_ativa"]=="Resumo Geral"

def test_pdf_parcial_exclusao_e_revisao(monkeypatch):
    import fitz
    p,_=upsert_record(new_project(),{"bairros":["A"],"resumo":{"status":"Pendente"}},collection="resumos")
    p,_=upsert_record(p,{"bairros":["A","B"],"detalhes":{"observacoes":"SIGILO"}})
    at,mem=instalar(monkeypatch,p);rodar(at);aba(at,"Relatório PDF")
    widget(at.multiselect,"Excluir bairros desta emissão").set_value(["B"]);rodar(at)
    widget(at.button,"Gerar e pré-visualizar PDF").click();rodar(at)
    with fitz.open(stream=at.session_state["fo_pdf"][1],filetype="pdf") as doc:
        assert len(doc)==2 and "SIGILO" not in doc[1].get_text()
    widget(at.button,"Última").click();rodar(at)
    assert widget(at.number_input,"Página da pré-visualização").value==2
    widget(at.button,"Só fichas").click();rodar(at)
    widget(at.button,"Gerar e pré-visualizar PDF").click();rodar(at)
    with fitz.open(stream=at.session_state["fo_pdf"][1],filetype="pdf") as doc:
        assert len(doc)==2 and "SIGILO" in doc[1].get_text()
    mem["revisao"]+=1;rodar(at)
    assert not any(x.label=="Gerar e pré-visualizar PDF" for x in at.button)
    assert not at.get("download_button") or all(x.label!="Baixar PDF consolidado" for x in at.get("download_button"))

def test_sincronizacao_em_lote_e_conflito(monkeypatch):
    import ficha_operacional_integracoes as fontes
    import ficha_operacional_territorio as territorio
    from ficha_operacional_sync import executar
    p= new_project()
    for bairro in ("A","B"):
        p,_=upsert_record(p,{"bairros":[bairro],"detalhes":{"observacoes":"original"}})
    at,mem=instalar(monkeypatch,p)
    rodar(at);aba(at,"Ficha Detalhada")
    widget(at.checkbox,"Projeto operacional ativo").check();rodar(at)
    widget(at.button,"Salvar configuração").click();rodar(at)
    assert mem["dados"]["sincronizar"] and mem["revisao"]==2
    be=sys.modules["ficha_operacional_backend"]
    monkeypatch.setattr(be,"listar_projetos",lambda:[{"id":mem["id"],"revisao":2,"sincronizar":"true"}])
    monkeypatch.setattr(fontes,"_permissao",lambda n:None)
    monkeypatch.setattr(territorio,"listar_equivalencias",lambda:[])
    chamadas=[]
    def carregar(hoje):
        chamadas.append(hoje)
        return {"a":[(hoje,1)],"b":[(hoje,6)]},0
    carregar.clear=lambda:chamadas.append("limpar")
    monkeypatch.setattr(fontes,"_ler_pressao",carregar)
    msg,erro=executar("pressao")
    assert not erro and "2 atualizadas" in msg
    assert chamadas==["limpar",hoje_operacional()] and mem["revisao"]==3
    assert [x["detalhes"]["pressao_media"] for x in mem["dados"]["fichas"]]==[1,6]
    assert executar("pressao")[1] and mem["revisao"]==3

def test_historico_comparacao_e_consulta(monkeypatch):
    p,rid=upsert_record(new_project(),{"bairros":["A"],"detalhes":{"observacoes":"antes","economias_ativas":100}})
    at,mem=instalar(monkeypatch,p);rodar(at);abrir(at,"fichas",rid)
    widget(at.text_area,"Observações operacionais").set_value("agora");rodar(at)
    widget(at.button,"Salvar ficha").click();rodar(at)
    widget(at.button,"Consultar atualizações").click();rodar(at)
    assert any("Alterações em relação" in x.value for x in at.markdown)
    widget(at.button,"Consultar observação anterior").click();rodar(at)
    assert any(x.value=="antes" for x in at.text)
    monkeypatch.setattr(sys.modules["auth"],"pode_executar_acao",lambda mod,acao:acao=="visualizar")
    rodar(at)
    for seq,label in [(at.text_area,"Localidades abrangidas"),(at.number_input,"Reclamações Mensais"),(at.selectbox,"Área de abrangência"),(at.selectbox,"Tipo de abastecimento")]:
        assert widget(seq,label).disabled
