"""Regras de apresentação e navegação da Ficha operacional (sem Streamlit)."""
ABAS=["Resumo Geral","Ficha Detalhada","Histórico","Relatório PDF"]
ORDEM_ATIVIDADES={"Pendente":0,"Em andamento":1,"Não informado":2}

def aba_editor(chave):
    if chave.endswith("_resumos_editor"):return ABAS[0]
    if chave.endswith(("_fichas_editor","_territorio_dialog")):return ABAS[1]
    return None

def separar_atividades(itens):
    """Não modifica a lista armazenada, nem presume status de registros legados."""
    abertas=[]; concluidas=[]
    for item in itens:
        status=item.get("status") or "Não informado"
        if status=="Concluído":concluidas.append(item)
        else:abertas.append({**item,"status":status if status in ORDEM_ATIVIDADES else "Não informado"})
    abertas.sort(key=lambda a:ORDEM_ATIVIDADES[a["status"]])
    return abertas,concluidas

def rotulo_concluidas(n):
    return "1 atividade concluída" if n==1 else f"{n} atividades concluídas"

def editores_do_projeto(prefixo):
    return [prefixo+"_resumos_editor",prefixo+"_fichas_editor",prefixo+"_territorio_dialog"]

def rascunhos_pendentes(estado,chaves):
    return [estado[chave+"_draft"] for chave in chaves if chave in estado
            and estado.get(chave+"_draft",{}).get("dirty")]
