"""Conversão e comparação dos cadastros operacionais, sem acesso ao banco."""
import csv
from collections import Counter, defaultdict
from decimal import Decimal, InvalidOperation
from io import BytesIO, StringIO
import re
from zipfile import ZipFile

import pandas as pd
from openpyxl import Workbook
from openpyxl.cell import WriteOnlyCell

CAMPOS = ("id_origem", "codigo", "detalhe", "municipio", "latitude", "longitude")
CHAVE = "CHAVE_CADASTRO"


def campos_base(tipo):
    return CAMPOS + (("matricula",) if tipo == "pocos" else ())


def colunas(tipo):
    identificador, detalhe = {"pocos": ("ID_POCO", "NOME_POCO"),
                              "loggers": ("ID_LOGGER", "ENDERECO")}[tipo]
    padrao = (identificador, "IDENTIFICACAO_ATIVO", detalhe, "MUNICIPIO", "LATITUDE", "LONGITUDE")
    return padrao + (("MATRICULA",) if tipo == "pocos" else ())


def tabela(tipo, itens, chave=False):
    nomes = list(colunas(tipo))
    campos = list(campos_base(tipo))
    if chave:
        nomes.append(CHAVE)
        campos.append("id")
    return pd.DataFrame([[r.get(c, "") for c in campos] for r in itens], columns=nomes)


def exportar(tipo, itens):
    livro = Workbook(write_only=True)
    aba = livro.create_sheet()
    aba.freeze_panes = "B2"
    for letra, largura in zip("ABCDEFGH", (18, 28, 55, 28, 18, 18, 40, 40)):
        aba.column_dimensions[letra].width = largura
    aba.append([*colunas(tipo), CHAVE])
    for r in itens:
        linha = []
        for campo in (*campos_base(tipo), "id"):
            celula = WriteOnlyCell(aba, value=r.get(campo, ""))
            celula.data_type = "s"
            linha.append(celula)
        aba.append(linha)
    saida = BytesIO()
    livro.save(saida)
    return saida.getvalue()


def _excel(conteudo):
    def abrir(arquivo):
        with pd.ExcelFile(arquivo) as livro:
            aba = "Data" if "Data" in livro.sheet_names else 0
            return livro.parse(aba, header=None, dtype=str, keep_default_na=False)

    try:
        return abrir(BytesIO(conteudo))
    except ValueError as exc:
        if "Infinity" not in str(exc):
            raise
    # Algumas exportações do Galaxia trazem infinito em células numéricas.
    copia = BytesIO()
    with ZipFile(BytesIO(conteudo)) as origem, ZipFile(copia, "w") as destino:
        for nome in origem.namelist():
            dados = origem.read(nome)
            if nome.startswith("xl/worksheets/") and nome.endswith(".xml"):
                dados = re.sub(rb"<v>[+-]?Infinity</v>", b"<v></v>", dados)
            destino.writestr(nome, dados)
    copia.seek(0)
    return abrir(copia)


def ler(tipo, nome, conteudo, *, resumo=None):
    if nome.lower().endswith(".csv"):
        try:
            texto = conteudo.decode("utf-8-sig")
        except UnicodeDecodeError:
            texto = conteudo.decode("latin-1")
        sep = ";" if ";" in texto.partition("\n")[0] else ","
        linhas = csv.reader(StringIO(texto, newline=""), delimiter=sep, strict=True)
    else:
        df = _excel(conteudo)
        linhas = df.itertuples(index=False, name=None)
    cab = [v.strip().upper().replace("MATRÍCULA", "MATRICULA") for v in next(linhas, [])]
    if len(cab) != len(set(cab)):
        raise ValueError("Há colunas repetidas no cabeçalho.")
    galaxia = tipo == "loggers" and "GALAXIA ID" in cab
    obrigatorias = set(colunas(tipo)[1:6])
    if galaxia:
        obrigatorias = {"GALAXIA ID", "NOME", "ENDEREÇO", "LOCALIDADE", "LATITUDE", "LONGITUDE",
                        "ESTADO", "TIPO DE MEDIÇÃO"}
    faltam = obrigatorias - set(cab)
    if faltam:
        raise ValueError("Colunas ausentes — " + ", ".join(sorted(faltam)))
    itens = []
    ignorados = 0
    for n, linha in enumerate(linhas, 2):
        if not any(v.strip() for v in linha):
            continue
        if len(linha) != len(cab):
            raise ValueError(f"Registro {n} com quantidade incorreta de colunas.")
        d = dict(zip(cab, linha))
        if galaxia:
            instalado = d["ESTADO"].strip().casefold() == "1 - instalado"
            if not instalado or d["TIPO DE MEDIÇÃO"].strip().casefold() != "pressão":
                ignorados += 1
                continue
            identificador = d["GALAXIA ID"].strip().upper()
            nome_ativo = d["NOME"].strip()
            item = dict(id="", id_origem=identificador, codigo=nome_ativo if nome_ativo.strip("- ") else identificador,
                        detalhe=d["ENDEREÇO"], municipio=d["LOCALIDADE"].strip("- ").upper(),
                        latitude=d["LATITUDE"], longitude=d["LONGITUDE"], _galaxia=True, _linha=n)
        else:
            item = {c: d[k] for c, k in zip(campos_base(tipo), colunas(tipo)) if k in d}
            item["id"] = d.get(CHAVE, "").strip()
            if not item.get("matricula", "").strip():
                item.pop("matricula", None)
        itens.append(item)
    if resumo is not None and galaxia:
        resumo.update(total=len(itens) + ignorados, ignorados=ignorados)
    if not itens:
        raise ValueError("Nenhum logger de pressão instalado encontrado." if galaxia else "O arquivo está vazio.")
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
    valores = {c: r.get(c, "").strip().replace("\r\n", "\n") for c in (*CAMPOS, "matricula")}
    for campo in ("latitude", "longitude"):
        valores[campo] = valores[campo].replace(",", ".")
    return valores


def comparar(base, entrada):
    """Associa por chave estável ou código inequívoco. Nunca exclui por ausência."""
    por_id = {r["id"]: r for r in base}
    grupos = defaultdict(list)
    for r in base:
        grupos[codigo(r)].append(r)
    por_origem = defaultdict(list)
    for r in base:
        if r["id_origem"].strip():
            por_origem[r["id_origem"].strip().upper()].append(r)
    ids = Counter(r["id_origem"] for r in entrada if r.get("_galaxia"))
    frequencia = Counter(map(codigo, entrada))
    usados, gravar, previa = set(), [], []
    for n, item in enumerate(entrada, 2):
        chave = item.get("id")
        candidatos = grupos[codigo(item)]
        atual = por_id.get(chave)
        erro = ""
        if item.get("_galaxia"):
            origem = item["id_origem"]
            conhecidos = por_origem[origem]
            if not origem or ids[origem] > 1 or len(conhecidos) > 1:
                erro = "Galaxia ID ausente ou repetido"
            elif conhecidos:
                atual = conhecidos[0]
            else:
                # No primeiro vínculo, os antigos CSV só contêm o nome.
                por_id_antigo = [r for r in grupos[origem] if not r["id_origem"].strip()]
                legados = [r for r in candidatos if not r["id_origem"].strip()]
                if len(por_id_antigo) == 1:
                    atual = por_id_antigo[0]
                elif len(legados) == 1 and frequencia[codigo(item)] == 1:
                    atual = legados[0]
                elif legados:
                    proximos = [r for r in legados if localizavel(r) and localizavel(item)
                                and all(abs(float(r[k].replace(",", ".")) - float(item[k].replace(",", "."))) < 0.000001
                                        for k in ("latitude", "longitude"))]
                    if len(proximos) == 1:
                        atual = proximos[0]
                    else:
                        erro = "Vínculo ambíguo. Confira o nome e as coordenadas."
            if atual and atual["id"] in usados:
                erro = "Registro repetido"
        elif chave:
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
        if atual and atual["id_origem"] and not item.get("id_origem", "").strip():
            item = dict(item, id_origem=atual["id_origem"])
        novo = normalizar({**(atual or {}), **item})
        if atual:
            usados.add(atual["id"])
        reativar = item.get("_galaxia") and atual and not atual.get("operacional", True)
        igual = atual and normalizar(atual) == novo and not reativar
        if not igual:
            erro = erro or problema(novo)
        status = "Revisar" if erro else "Inalterado" if igual else "Atualizado" if atual else "Novo"
        if not erro and not igual:
            gravar.append(dict(novo, id=atual["id"] if atual else None))
            if item.get("_galaxia"):
                gravar[-1]["operacional"] = True
        antes = normalizar(atual) if atual else {}
        mudancas = " · ".join(f"{nome} ({antes[c] or 'vazio'} → {novo[c] or 'vazio'})"
                              for c, nome in zip((*CAMPOS, "matricula"), ("ID", "Código", "Descrição", "Município", "Latitude", "Longitude", "Matrícula"))
                              if atual and antes[c] != novo[c])
        if reativar:
            mudancas = ("Volta ao uso operacional · " + mudancas).rstrip(" ·")
        previa.append({"Linha": item.get("_linha", n), "Situação": status, "Código": novo["codigo"],
                       **({"Galaxia ID": novo["id_origem"]} if item.get("_galaxia") else {}),
                       **({"Matrícula": novo["matricula"]} if novo["matricula"] else {}),
                       "Motivo": erro or problema(novo), "Alterações": mudancas,
                       "Município": novo["municipio"], "Nome / Endereço": novo["detalhe"],
                       "Latitude": novo["latitude"], "Longitude": novo["longitude"]})
    return gravar, previa, [r for r in base if r["id"] not in usados]
