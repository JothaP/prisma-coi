"""Persistência privada da Ficha operacional. Sem estado global ou chaves próprias."""
from auth import pode_executar_acao, verificar_autenticacao, registrar_atividade
from prisma_backend import _tabela, ErroPRISMA
from ficha_operacional_core import normalize_project, ValidationError
import streamlit as st

PROJETOS = "prisma_ficha_operacional_projetos"
HISTORICO = "prisma_ficha_operacional_historico"

def _acesso(acao="visualizar"):
    if not verificar_autenticacao(forcar=(acao!="visualizar")):
        raise ErroPRISMA("Sessão expirada. Entre novamente.")
    if not pode_executar_acao("4", acao):
        raise ErroPRISMA("Operação não autorizada ou módulo em manutenção.")
    return st.session_state["prisma_usuario_id"]

def _lista(tabela, params):
    resultado = []
    while True:
        rows = _tabela(tabela, params={**params, "limit": "100", "offset": str(len(resultado))})
        if not isinstance(rows,list):
            raise ErroPRISMA("Resposta inesperada do banco.")
        resultado.extend(rows)
        if len(rows)<100:
            return resultado

def listar_projetos():
    _acesso()
    return _lista(PROJETOS, {"select":"id,revisao,criado_em,atualizado_em,competencia:dados->>competencia,data_relatorio:dados->>data_relatorio,sincronizar:dados->>sincronizar,demonstracao:dados->>demonstracao","order":"criado_em.desc,id.asc"})

def abrir_projeto(pid):
    _acesso()
    rows = _tabela(PROJETOS, params={"id":"eq."+str(pid),"select":"id,revisao,dados,atualizado_em","limit":"1"})
    if not rows: raise ErroPRISMA("Projeto não encontrado.")
    return rows[0]

def listar_historico(pid):
    _acesso()
    return _lista(HISTORICO, {"projeto_id":"eq."+str(pid),"select":"revisao,registrado_em,acao","order":"revisao.desc"})

def listar_snapshots(pid, revisao_maxima, apos=0):
    """Consulta sob demanda, em páginas pequenas; não carrega histórico em cada clique."""
    _acesso()
    resultado=[]; ultima=max(0,int(apos))
    while True:
        rows=_tabela(HISTORICO,params={"projeto_id":"eq."+str(pid),
            "and":f"(revisao.gt.{ultima},revisao.lte.{int(revisao_maxima)})",
            "select":"revisao,registrado_em,dados","order":"revisao.asc","limit":"20"})
        if not isinstance(rows,list): raise ErroPRISMA("Resposta inesperada do histórico.")
        if not rows: return resultado
        resultado.extend(rows)
        nova=int(rows[-1]["revisao"])
        if nova<=ultima: raise ErroPRISMA("Paginação inconsistente do histórico.")
        ultima=nova
        if len(rows)<20: return resultado

def abrir_revisao(pid, revisao):
    _acesso()
    rows = _tabela(HISTORICO, params={"projeto_id":"eq."+str(pid),"revisao":"eq."+str(int(revisao)),"select":"dados,revisao,registrado_em,acao","limit":"1"})
    if not rows: raise ErroPRISMA("Revisão não encontrada.")
    return rows[0]

def gravar_projeto(dados, acao, anterior=None):
    """A revisão e a cópia histórica são gravadas na mesma transação pelo banco."""
    if acao not in ("criar","editar","excluir","importar"):
        raise ValidationError("Ação inválida.")
    if anterior is None and acao not in ("criar","importar"):
        raise ValidationError("Projeto não informado.")
    if anterior is not None and acao == "importar":
        raise ValidationError("Importe como novo projeto.")
    ator = _acesso(acao)
    dados = normalize_project(dados)
    if anterior is None:
        dados.pop("sincronizar", None)  # uma cópia importada nunca herda autorização
    payload={"dados":dados,"ator":ator,"acao":acao}
    if anterior is None:
        if acao=="importar": _acesso("criar")
        rows = _tabela(PROJETOS,method="POST",payload=payload,prefer="return=representation")
    else:
        if dados == normalize_project(anterior["dados"]): return anterior, "Nenhuma alteração a salvar."
        rows = _tabela(PROJETOS,method="PATCH",params={"id":"eq."+anterior["id"],"revisao":"eq."+str(anterior["revisao"])},payload=payload,prefer="return=representation")
    if not rows:
        raise ErroPRISMA("Outra sessão alterou este projeto. Recarregue antes de salvar; nenhuma alteração foi sobrescrita.")
    row=rows[0]
    aviso=""
    try:
        registrar_atividade("4",acao,registro_id=row["id"],detalhes="Ficha operacional — revisão "+str(row["revisao"]))
    except ErroPRISMA:
        aviso="Alteração salva com histórico; auditoria geral indisponível."
    return row,aviso
