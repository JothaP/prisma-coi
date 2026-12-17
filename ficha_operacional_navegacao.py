"""Regras de apresentação e navegação da Ficha operacional (sem Streamlit)."""
ABAS=["Resumo Geral","Ficha Detalhada","Relatório PDF"]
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


GRUPOS_RESUMO=[("Pendente","Pendentes","🔴"),("Em andamento","Em andamento","🔵"),
               ("Concluído","Concluídos","🟢"),("Não informado","Sem status informado","⚪")]

def agrupar_acompanhamentos(registros):
    grupos={s:[] for s,_,_ in GRUPOS_RESUMO}
    for r in registros:
        s=r["resumo"].get("status")
        grupos[s if s in grupos else "Não informado"].append(r)
    return grupos

def status_resumo(r):
    return r["resumo"].get("status") or "Não informado"

def selecionar_resumos(registros,ids,status):
    ids=set(ids); status=set(status)
    return [r["id"] for r in registros if r["id"] in ids and status_resumo(r) in status]

def fichas_dos_bairros(resumos,fichas,ids_resumos):
    """Sugestão por interseção de nomes exatos normalizados; ficha sempre inteira.
    Não infere relação hidráulica ou equivalência entre bairro e subárea."""
    from ficha_operacional_core import key
    def nomes(r):return {key(n) for n in r.get("bairros",[]) if n}
    ids=set(ids_resumos)
    bairros=set()
    for r in resumos:
        if r["id"] in ids:bairros.update(nomes(r))
    return [r["id"] for r in fichas if bairros.intersection(nomes(r))]

def recorte_relatorio(projeto,ids_resumos,ids_fichas):
    """Cópia para emissão somente; não escreve nem modifica o projeto original."""
    import copy
    ids={"resumos":set(ids_resumos),"fichas":set(ids_fichas)}
    p=copy.deepcopy(projeto)
    for c,selecionados in ids.items():
        p[c]=[r for r in p[c] if r["id"] in selecionados]
    return p
