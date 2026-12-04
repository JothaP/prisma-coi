"""Referência territorial compartilhada exclusivamente pela Ficha operacional."""
from collections import defaultdict
import re
import unicodedata

FONTES={"matriculas":"Base de matrículas","pressao":"Módulo 1 — Pressão",
        "farol":"Módulo 3 — Reclamações","geografia":"Polígonos de bairros / ativos"}
TABELA="prisma_ficha_equivalencias_territoriais"

def normalizar_bairro(valor):
    s=unicodedata.normalize("NFKD",str(valor or "").casefold())
    return " ".join("".join(c for c in s if not unicodedata.combining(c)).split())

ALIASES={"aroeiras":"aroeira","joquei":"jockey","joquei clube":"jockey",
         "jockey clube":"jockey","poty velho":"poti velho","parque poty":"parque poti",
         "por enquanto":"porenquanto","zoo botanico":"zoobotanico","pro morar":"promorar","saci":"sacy"}

def chave_equivalencia(valor):
    # O catálogo do M5 numera bairros (ex.: "48. ITARARE").
    # Remover somente prefixo de enumeração explícito, antes de retirar
    # pontuação. Preservar números de subáreas e nomes como "7 de Setembro".
    nome=normalizar_bairro(valor)
    nome=re.sub(r"^\d{1,4}\s*[.)]\s+","",nome)
    nome=re.sub(r"[^a-z0-9]+"," ",nome).strip()
    nome=re.sub(r"^bairro\s+","",nome)
    nome=re.sub(r"\s+teresina(?:\s+pi)?$","",nome)
    nome=re.sub(r"^(?:n\s+sra|nossa\s+sra|n\s+senhora)\s+","nossa senhora ",nome)
    nome=re.sub(r"^sta\s+","santa ",nome)
    nome=re.sub(r"^sto\s+","santo ",nome)
    nome=re.sub(r"^s\s+","sao ",nome)
    nome=re.sub(r"^(?:pq|parq)\s+","parque ",nome)
    nome=re.sub(r"^pov\s+","povoado ",nome)
    nome=re.sub(r"^(?:cj|conj)\s+","conjunto ",nome)
    return ALIASES.get(nome,nome)

def resolver(bairros,opcoes,fonte,equivalencias=()):
    """Apenas equivalências explícitas; não usa substring nem similaridade."""
    indice=defaultdict(set)
    for n in opcoes:
        if normalizar_bairro(n): indice[chave_equivalencia(n)].add(n)
    mapa={}
    for bairro in bairros:
        chave=chave_equivalencia(bairro)
        nomes=set(indice.get(chave,()))
        for e in equivalencias:
            if e["fonte"]==fonte and chave_equivalencia(e["bairro"])==chave:
                nomes.update(indice.get(chave_equivalencia(e["nome_alternativo"]),()))
        # Um alias persistido não pode ser reatribuído por outro nome canônico.
        for e in equivalencias:
            if e["fonte"]==fonte and chave_equivalencia(e["bairro"])!=chave:
                nomes.difference_update(indice.get(chave_equivalencia(e["nome_alternativo"]),()))
        mapa[bairro]=sorted(nomes)
    return mapa

def validar_equivalencia(fonte,bairro,alternativo,catalogo):
    if fonte not in FONTES: raise ValueError("Fonte inválida.")
    canon=chave_equivalencia(bairro); alt=chave_equivalencia(alternativo)
    if not canon or not alt or len(bairro)>250 or len(alternativo)>250:
        raise ValueError("Informe nomes válidos.")
    if canon==alt: raise ValueError("Essa equivalência já é reconhecida automaticamente.")
    catalogo_chaves={chave_equivalencia(b) for b in catalogo}
    if canon not in catalogo_chaves: raise ValueError("Bairro principal fora do cadastro oficial.")
    if alt in catalogo_chaves:
        raise ValueError("O nome alternativo já identifica outro bairro do cadastro. Não una territórios distintos.")
    # Sufixos explícitos de subdivisão não são sinônimos de seu território-pai.
    def radical(n):
        return re.sub(r"\s+(?:[0-9]+|i|ii|iii|iv|v|vi|vii|viii|ix|x)$","",n)
    if radical(canon)==radical(alt) or canon.startswith(alt+" ") or alt.startswith(canon+" "):
        raise ValueError("Possível relação entre bairro e subárea. Não cadastrada como equivalência.")
    return {"fonte":fonte,"municipio":"TERESINA","bairro":bairro.strip(),"bairro_chave":canon,
            "nome_alternativo":alternativo.strip(),"alternativa_chave":alt}

def _acesso(edicao=False):
    from auth import verificar_autenticacao,pode_executar_acao,tem_acesso_modulo
    import streamlit as st
    if not verificar_autenticacao(forcar=edicao) or not pode_executar_acao("4","editar" if edicao else "visualizar"):
        raise PermissionError("Acesso à referência territorial não autorizado.")
    return st.session_state["prisma_usuario_id"]

def listar_equivalencias():
    _acesso()
    from prisma_backend import _tabela
    resultado=[]
    while True:
        lote=_tabela(TABELA,params={"select":"fonte,bairro,nome_alternativo,bairro_chave,alternativa_chave,criado_em",
            "order":"fonte.asc,alternativa_chave.asc","limit":"100","offset":str(len(resultado))})
        resultado.extend(lote)
        if len(lote)<100: return resultado

def salvar_equivalencia(fonte,bairro,alternativo):
    ator=_acesso(True)
    from ficha_operacional_bairros import listar_bairros_teresina
    from prisma_backend import _tabela
    from auth import registrar_atividade,tem_acesso_modulo
    modulo={"pressao":"1","farol":"3"}.get(fonte)
    if modulo and not tem_acesso_modulo(modulo): raise PermissionError("Sem acesso ao módulo de origem.")
    item=validar_equivalencia(fonte,bairro,alternativo,listar_bairros_teresina())
    # INSERT (sem upsert): conflito nunca sobrescreve outra equivalência.
    _tabela(TABELA,method="POST",payload={**item,"ator":ator},prefer="return=representation")
    try: registrar_atividade("4","editar",detalhes="Equivalência territorial: "+fonte+" / "+bairro+" / "+alternativo)
    except Exception: pass

def excluir_equivalencia(fonte,chave):
    _acesso(True)
    from prisma_backend import _tabela
    from auth import registrar_atividade,tem_acesso_modulo
    modulo={"pressao":"1","farol":"3"}.get(fonte)
    if modulo and not tem_acesso_modulo(modulo): raise PermissionError("Sem acesso ao módulo de origem.")
    _tabela(TABELA,method="DELETE",params={"fonte":"eq."+fonte,"municipio":"eq.TERESINA",
        "alternativa_chave":"eq."+chave})
    try: registrar_atividade("4","editar",detalhes="Exclusão de equivalência: "+fonte+" / "+chave)
    except Exception: pass
