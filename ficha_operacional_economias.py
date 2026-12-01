"""Estimativa de economias a partir de matrículas distintas do cadastro local.

O cache contém apenas contagens agregadas, sem matrículas ou endereços.
Não pressupõe situação ativa nem equivalência cadastral de economia e ligação.
"""
from collections import Counter
from pathlib import Path
import re
import unicodedata
import streamlit as st

def normalizar_bairro(valor):
    if valor is None: return ""
    s=unicodedata.normalize("NFKD",str(valor).casefold())
    return " ".join("".join(c for c in s if not unicodedata.combining(c)).split())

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

def totalizar(grupos,bairros):
    selecionados={normalizar_bairro(b) for b in bairros if normalizar_bairro(b)}
    conhecidos={b for grupo in grupos for b in grupo}
    ausentes=tuple(b for b in bairros if normalizar_bairro(b) not in conhecidos)
    if not selecionados or ausentes: return None,ausentes
    return sum(n for grupo,n in grupos.items() if selecionados.intersection(grupo)),()

def estimar_economias(bairros):
    if not bairros: return None,()
    caminho=Path(__file__).resolve().parent/"dados"/"matriculas.xlsx"
    stat=caminho.stat()
    return totalizar(_indice(str(caminho),stat.st_size,stat.st_mtime_ns),bairros)
