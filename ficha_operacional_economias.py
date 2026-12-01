"""Estimativa de economias a partir de matrículas distintas do cadastro local.

O cache contém apenas contagens agregadas, sem matrículas ou endereços.
Não pressupõe situação ativa nem equivalência cadastral de economia e ligação.
"""
from collections import Counter
from difflib import SequenceMatcher
from pathlib import Path
import re
import unicodedata
import streamlit as st

def normalizar_bairro(valor):
    if valor is None: return ""
    s=unicodedata.normalize("NFKD",str(valor).casefold())
    return " ".join("".join(c for c in s if not unicodedata.combining(c)).split())

# Equivalências explícitas e conservadoras, com rótulos encontrados no cadastro.
# Não confundir subdivisões (Dirceu I/II, Itararé I/II) com a área inteira.
ALIASES={
    "aroeiras":"aroeira",
    "joquei":"jockey", "joquei clube":"jockey", "jockey clube":"jockey",
    "poti velho":"poti velho", "poty velho":"poti velho",
    "parque poty":"parque poti",
    "por enquanto":"porenquanto",
    "zoo botanico":"zoobotanico",
    "pro morar":"promorar",
    "saci":"sacy",
    "ceramica cil":"ceramica cil",
}

def chave_equivalencia(valor):
    nome=normalizar_bairro(valor)
    nome=re.sub(r"[^a-z0-9]+"," ",nome).strip()
    nome=re.sub(r"^bairro\s+","",nome)
    nome=re.sub(r"\s+teresina(?:\s+pi)?$","",nome)
    nome=re.sub(r"^(?:n\s+sra|nossa\s+sra|n\s+senhora)\s+","nossa senhora ",nome)
    nome=re.sub(r"^sta\s+","santa ",nome)
    nome=re.sub(r"^sto\s+","santo ",nome)
    nome=re.sub(r"^s\s+","sao ",nome)
    nome=re.sub(r"^(?:pq|parq)\s+","parque ",nome)
    nome=re.sub(r"^pov\s+","povoado ",nome)
    nome=re.sub(r"^cj\s+|^conj\s+","conjunto ",nome)
    return ALIASES.get(nome,nome)

def _cabecalho(v):
    return re.sub(r"[^a-z0-9]","",normalizar_bairro(v))

def _matricula(v):
    if v is None or isinstance(v,bool): return ""
    s=str(v).strip()
    if re.fullmatch(r"\d+\.0+",s): return s.split(".",1)[0]
    return s

def agregar_matriculas(linhas):
    # Uma ligação pode aparecer repetida em uma ou mais abas/bairros.
    # Agrupar por conjunto de bairros permite contar a união sem conservar IDs.
    vinculos={}
    for codigo,bairro in linhas:
        m,b=_matricula(codigo),normalizar_bairro(bairro)
        if not m or not b: continue
        atual=vinculos.get(m)
        if atual is None: vinculos[m]=b
        elif isinstance(atual,str):
            if atual!=b: vinculos[m]={atual,b}
        else: atual.add(b)
    grupos=Counter((v,) if isinstance(v,str) else tuple(sorted(v)) for v in vinculos.values())
    if not grupos: raise ValueError("Base de matrículas sem registros válidos.")
    return dict(grupos)

def ler_base(caminho):
    from openpyxl import load_workbook
    livro=load_workbook(caminho,read_only=True,data_only=True)
    validas=0
    def linhas():
        nonlocal validas
        for aba in livro.worksheets:
            it=aba.iter_rows(values_only=True)
            header=next(it,None)
            if not header: continue
            cols={_cabecalho(v):i for i,v in enumerate(header)}
            if not {"numligacao","bairro"}<=cols.keys(): continue
            validas+=1
            a,b=cols["numligacao"],cols["bairro"]
            for linha in it:
                yield (linha[a] if a<len(linha) else None,linha[b] if b<len(linha) else None)
    try:
        grupos=agregar_matriculas(linhas())
        if not validas: raise ValueError("Colunas NUM_LIGACAO e BAIRRO não encontradas.")
        return grupos
    finally:
        livro.close()

@st.cache_data(show_spinner="Carregando índice de matrículas por bairro...",max_entries=1)
def _indice(caminho,tamanho,modificado_ns):
    return ler_base(caminho)

def consultar_grupos(grupos,bairros,associacoes=None):
    """Resolve equivalências textuais seguras e conta a união das ligações.
    Associações explícitas do usuário só são aceitas se existirem na fonte.
    """
    associacoes=associacoes or {}
    conhecidos={b for grupo in grupos for b in grupo}
    indice={}
    for b in conhecidos:
        indice.setdefault(chave_equivalencia(b),set()).add(b)
    correspondencias={}
    ausentes=[]
    sugestoes={}
    uniao=set()
    for original in bairros:
        chave=normalizar_bairro(original)
        automaticos=indice.get(chave_equivalencia(chave),set())
        manuais=associacoes.get(chave,[])
        encontrados=({normalizar_bairro(n) for n in manuais}&conhecidos) if manuais else automaticos
        if encontrados:
            correspondencias[original]=sorted(encontrados)
            uniao.update(encontrados)
        else:
            ausentes.append(original)
            # Apenas sugestões; não entram na estimativa sem confirmação.
            ranking=sorted(conhecidos,key=lambda n:(-SequenceMatcher(None,chave_equivalencia(chave),chave_equivalencia(n)).ratio(),n))
            sugestoes[original]=ranking[:5]
    parcial=sum(n for grupo,n in grupos.items() if uniao.intersection(grupo)) if uniao else None
    return {"total":parcial if bairros and not ausentes else None,"parcial":parcial,
            "ausentes":tuple(ausentes),"correspondencias":correspondencias,
            "opcoes":sorted(conhecidos),"sugestoes":sugestoes}

def totalizar(grupos,bairros):
    r=consultar_grupos(grupos,bairros)
    return r["total"],r["ausentes"]

def consultar_economias(bairros,associacoes=None):
    if not bairros:
        return {"total":None,"parcial":None,"ausentes":(),"correspondencias":{},"opcoes":[],"sugestoes":{}}
    caminho=Path(__file__).resolve().parent/"dados"/"matriculas.xlsx"
    stat=caminho.stat()
    return consultar_grupos(_indice(str(caminho),stat.st_size,stat.st_mtime_ns),bairros,associacoes)

def estimar_economias(bairros):
    r=consultar_economias(bairros)
    return r["total"],r["ausentes"]
