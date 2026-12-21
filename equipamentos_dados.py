"""Conversão e comparação dos cadastros operacionais, sem acesso ao banco."""
import csv
from collections import Counter, defaultdict
from decimal import Decimal, InvalidOperation
from io import BytesIO, StringIO
import re

import pandas as pd
from openpyxl import Workbook
from openpyxl.cell import WriteOnlyCell

CAMPOS = ("id_origem", "codigo", "detalhe", "municipio", "latitude", "longitude")
CHAVE = "CHAVE_CADASTRO"


def colunas(tipo):
    identificador, detalhe = {"pocos": ("ID_POCO", "NOME_POCO"),
                              "loggers": ("ID_LOGGER", "ENDERECO")}[tipo]
    return (identificador, "IDENTIFICACAO_ATIVO", detalhe, "MUNICIPIO", "LATITUDE", "LONGITUDE")


def tabela(tipo, itens, chave=False):
    nomes = list(colunas(tipo))
    campos = list(CAMPOS)
    if chave:
        nomes.append(CHAVE)
        campos.append("id")
    return pd.DataFrame([[r[c] for c in campos] for r in itens], columns=nomes)


def exportar(tipo, itens):
    livro = Workbook(write_only=True)
    aba = livro.create_sheet()
    aba.freeze_panes = "B2"
    for letra, largura in zip("ABCDEFG", (18, 28, 55, 28, 18, 18, 40)):
        aba.column_dimensions[letra].width = largura
    aba.append([*colunas(tipo), CHAVE])
    for r in itens:
        linha = []
        for campo in (*CAMPOS, "id"):
            celula = WriteOnlyCell(aba, value=r[campo])
            celula.data_type = "s"
            linha.append(celula)
        aba.append(linha)
    saida = BytesIO()
    livro.save(saida)
    return saida.getvalue()


def ler(tipo, nome, conteudo):
    if nome.lower().endswith(".csv"):
        try:
            texto = conteudo.decode("utf-8-sig")
        except UnicodeDecodeError:
            texto = conteudo.decode("latin-1")
        sep = ";" if ";" in texto.partition("\n")[0] else ","
        linhas = csv.reader(StringIO(texto, newline=""), delimiter=sep, strict=True)
    else:
        df = pd.read_excel(BytesIO(conteudo), header=None, dtype=str, keep_default_na=False)
        linhas = df.itertuples(index=False, name=None)
    cab = [v.strip().upper() for v in next(linhas, [])]
    if len(cab) != len(set(cab)):
        raise ValueError("Há colunas repetidas no cabeçalho.")
    faltam = set(colunas(tipo)[1:]) - set(cab)
    if faltam:
        raise ValueError("Colunas ausentes — " + ", ".join(sorted(faltam)))
    itens = []
    for n, linha in enumerate(linhas, 2):
        if not any(v.strip() for v in linha):
            continue
        if len(linha) != len(cab):
            raise ValueError(f"Registro {n} com quantidade incorreta de colunas.")
        d = dict(zip(cab, linha))
        item = {c: d[k] for c, k in zip(CAMPOS, colunas(tipo)) if k in d}
        item["id"] = d.get(CHAVE, "").strip()
        itens.append(item)
    if not itens:
        raise ValueError("O arquivo está vazio.")
    return itens


def coordenada(valor, limite):
    valor = valor.strip().replace(",", ".")
    if not re.fullmatch(r"[+-]?\d+(?:\.\d+)?", valor):
        return None
    try:
        numero = Decimal(valor)
        return numero if 0 < abs(numero) <= limite else None
    except InvalidOperation:
        return None


def localizavel(r):
    return coordenada(r["latitude"], 90) is not None and coordenada(r["longitude"], 180) is not None


def problema(r):
    erros = []
    if not r["codigo"].strip():
        erros.append("Sem identificação")
    if not r["municipio"].strip():
        erros.append("Sem município")
    if not localizavel(r):
        erros.append("Coordenadas inválidas")
    return " · ".join(erros)


def codigo(r):
    return r["codigo"].strip().upper()


def normalizar(r):
    valores = {c: r.get(c, "").strip().replace("\r\n", "\n") for c in CAMPOS}
    for campo in ("latitude", "longitude"):
        valores[campo] = valores[campo].replace(",", ".")
    return valores


def comparar(base, entrada):
    """Associa por chave estável ou código inequívoco. Nunca exclui por ausência."""
    por_id = {r["id"]: r for r in base}
    grupos = defaultdict(list)
    for r in base:
        grupos[codigo(r)].append(r)
    frequencia = Counter(map(codigo, entrada))
    usados, gravar, previa = set(), [], []
    for n, item in enumerate(entrada, 2):
        chave = item.get("id")
        candidatos = grupos[codigo(item)]
        atual = por_id.get(chave)
        erro = ""
        if chave:
            if atual is None or chave in usados:
                erro = "Chave desconhecida ou repetida"
            elif codigo(atual) != codigo(item) and candidatos:
                erro = "Código já cadastrado"
        elif frequencia[codigo(item)] > 1 or len(candidatos) > 1:
            atual = next((r for r in candidatos if r["id"] not in usados
                          and normalizar(r) == normalizar({**r, **item})), None)
            if not atual:
                erro = "Código repetido. Use a chave da planilha exportada."
        elif candidatos:
            atual = candidatos[0]
            if atual["id"] in usados:
                erro = "Registro repetido"
        novo = normalizar({**(atual or {}), **item})
        if atual:
            usados.add(atual["id"])
        igual = atual and normalizar(atual) == novo
        if not igual:
            erro = erro or problema(novo)
        status = "Revisar" if erro else "Inalterado" if igual else "Atualizado" if atual else "Novo"
        if not erro and not igual:
            gravar.append(dict(novo, id=atual["id"] if atual else None))
        antes = normalizar(atual) if atual else {}
        mudancas = " · ".join(f"{nome} ({antes[c] or 'vazio'} → {novo[c] or 'vazio'})"
                              for c, nome in zip(CAMPOS, ("ID", "Código", "Descrição", "Município", "Latitude", "Longitude"))
                              if atual and antes[c] != novo[c])
        previa.append({"Linha": n, "Situação": status, "Código": novo["codigo"],
                       "Motivo": erro or problema(novo), "Alterações": mudancas,
                       "Município": novo["municipio"], "Nome / Endereço": novo["detalhe"],
                       "Latitude": novo["latitude"], "Longitude": novo["longitude"]})
    return gravar, previa, [r for r in base if r["id"] not in usados]
