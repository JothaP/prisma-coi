"""Leitura de bases de Validação de Serviços (PRISMA-COI 4.6).

Aceita XLSX/CSV. Alguns relatórios operacionais são ZIPs OOXML válidos
com workbook.xml/sheet1.xml na raiz, em vez de xl/workbook.xml.
Este leitor suporta o formato sem modificar o arquivo de origem.
"""
from __future__ import annotations

from io import BytesIO, StringIO
from pathlib import Path
import re
import unicodedata
import zipfile
import xml.etree.ElementTree as ET

import pandas as pd


NS = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
MAX_ARQUIVO = 30 * 1024 * 1024
MAX_XML = 130 * 1024 * 1024
MAX_LINHAS = 220_000
COLUNAS_INTERESSE = {
    "recurso", "cod protocolo origem", "numero da conta", "matricula",
    "setor", "numero da quadra", "codigo descricao", "data",
    "status da atividade", "cidade", "bairro", "numero da os",
    "servico", "codigo", "status", "descricao",
    "dias restantes", "dias em aberto", "prazo dias",
}


class ErroValidacaoServicos(ValueError):
    """Base sem formato, estrutura ou colunas apropriadas."""


def simplificar_cabecalho(valor):
    texto = unicodedata.normalize("NFKD", str(valor or "").strip().casefold())
    texto = "".join(c for c in texto if not unicodedata.combining(c))
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9]+", " ", texto)).strip()


def _coluna_da_celula(referencia):
    m = re.match(r"([A-Z]+)", str(referencia or ""))
    return m.group(1) if m else ""


def _valor_celula(celula, compartilhadas):
    tipo = celula.get("t")
    if tipo == "inlineStr":
        return "".join(
            no.text or "" for no in celula.iter()
            if no.tag == "{" + NS + "}t"
        )
    v = celula.find("{" + NS + "}v")
    if v is None:
        return ""
    valor = v.text or ""
    if tipo == "s":
        try:
            return compartilhadas[int(valor)]
        except (ValueError, IndexError):
            return ""
    return valor


def _ler_arquivo_ooxml_raiz(conteudo):
    """Lê somente as colunas necessárias por streaming, inclusive XLSX Oracle."""
    tabelas = []
    with zipfile.ZipFile(BytesIO(conteudo)) as arquivo:
        nomes = set(arquivo.namelist())
        caminhos = sorted(
            (x for x in nomes if re.fullmatch(r"sheet\d+\.xml", x)),
            key=lambda x: int(re.search(r"\d+", x).group()),
        )
        if "workbook.xml" not in nomes or not caminhos:
            raise ErroValidacaoServicos("Estrutura XLSX não reconhecida.")
        if len(caminhos) > 12:
            raise ErroValidacaoServicos("O arquivo contém abas demais.")
        compartilhadas = []
        if "sharedStrings.xml" in nomes:
            arq = arquivo.getinfo("sharedStrings.xml")
            if arq.file_size > MAX_XML:
                raise ErroValidacaoServicos("Tabela de textos acima do limite.")
            root = ET.fromstring(arquivo.read("sharedStrings.xml"))
            compartilhadas = [
                "".join(no.text or "" for no in si.iter()
                        if no.tag == "{" + NS + "}t")
                for si in root.findall("{" + NS + "}si")
            ]
        for caminho in caminhos:
            if arquivo.getinfo(caminho).file_size > MAX_XML:
                raise ErroValidacaoServicos("Planilha excede o limite de leitura.")
            cabecalhos, registros, indice = {}, [], 0
            with arquivo.open(caminho) as fluxo:
                for _, linha in ET.iterparse(fluxo, events=("end",)):
                    if linha.tag != "{" + NS + "}row":
                        continue
                    indice += 1
                    if indice > MAX_LINHAS + 1:
                        raise ErroValidacaoServicos("Limite de registros excedido.")
                    if indice == 1:
                        for celula in linha:
                            if celula.tag != "{" + NS + "}c":
                                continue
                            coluna = _coluna_da_celula(celula.get("r"))
                            nome = _valor_celula(celula, compartilhadas).strip()
                            if simplificar_cabecalho(nome) in COLUNAS_INTERESSE:
                                cabecalhos[coluna] = nome
                        if not cabecalhos:
                            raise ErroValidacaoServicos("Cabeçalhos não encontrados.")
                    else:
                        dados = {}
                        for celula in linha:
                            if celula.tag != "{" + NS + "}c":
                                continue
                            coluna = _coluna_da_celula(celula.get("r"))
                            if coluna in cabecalhos:
                                dados[cabecalhos[coluna]] = _valor_celula(
                                    celula, compartilhadas
                                )
                        if any(str(v).strip() for v in dados.values()):
                            registros.append(dados)
                    linha.clear()
            tabelas.append(pd.DataFrame(registros, columns=list(cabecalhos.values())))
    return tabelas


def ler_planilha(nome, conteudo):
    """Devolve tabelas encontradas. Sem side effects e sem upload externo."""
    if not isinstance(conteudo, bytes) or not conteudo:
        raise ErroValidacaoServicos("Arquivo vazio ou inválido.")
    if len(conteudo) > MAX_ARQUIVO:
        raise ErroValidacaoServicos(
            f"{nome}: arquivo ultrapassa o limite de 30 MB."
        )
    extensao = Path(nome).suffix.casefold()
    if extensao == ".csv":
        for codificacao in ("utf-8-sig", "cp1252", "latin-1"):
            try:
                texto = conteudo.decode(codificacao)
                quadro = pd.read_csv(
                    StringIO(texto), sep=None, engine="python",
                    dtype=str, keep_default_na=False, on_bad_lines="error",
                )
                return [quadro.fillna("")]
            except UnicodeDecodeError:
                continue
            except pd.errors.ParserError as erro:
                raise ErroValidacaoServicos(
                    f"{nome}: CSV inválido: {erro}"
                ) from erro
        raise ErroValidacaoServicos(f"{nome}: codificação de CSV não reconhecida.")
    if extensao != ".xlsx":
        raise ErroValidacaoServicos(
            f"{nome}: formato não suportado; utilize XLSX ou CSV."
        )
    try:
        with zipfile.ZipFile(BytesIO(conteudo)) as zipx:
            nomes = set(zipx.namelist())
            nao_padrao = "xl/workbook.xml" not in nomes and "workbook.xml" in nomes
        if nao_padrao:
            return _ler_arquivo_ooxml_raiz(conteudo)
        folhas = pd.read_excel(
            BytesIO(conteudo), sheet_name=None, dtype=str,
            keep_default_na=False, engine="openpyxl",
        )
        return [
            quadro.fillna("") for quadro in folhas.values()
            if quadro is not None and len(quadro.columns)
        ]
    except (OSError, ValueError, KeyError, zipfile.BadZipFile,
            ET.ParseError) as erro:
        raise ErroValidacaoServicos(
            f"{nome}: não foi possível ler o XLSX ({erro})."
        ) from erro


COLUNAS_PLANILHA = {
    "matricula": ("matricula",),
    "os": ("numero da os", "numero os", "n os", "os", "ordem de servico"),
    "servico": ("servico", "descricao do servico"),
    "codigo": ("codigo", "codigo do servico"),
    "status": ("status", "situacao"),
    # Dados adicionais usados apenas nos KPIs do acompanhamento.
    "dias_restantes": ("dias restantes",),
    "dias_em_aberto": ("dias em aberto",),
    "prazo_dias": ("prazo dias",),
}

COLUNAS_BASE = {
    "matricula": ("matricula",),
    "os": ("cod protocolo origem", "codigo protocolo origem", "numero da os",
           "numero os", "n os", "ordem de servico"),
    "servico": ("codigo descricao", "descricao do servico", "servico"),
    "codigo": ("codigo do servico", "codigo"),
    "status": ("status da atividade", "status", "situacao"),
}


def _padronizar_colunas(quadro, aliases, nome, *, tipo):
    disponiveis = {simplificar_cabecalho(col): col for col in quadro.columns}
    renomear = {}
    faltantes = []
    for destino, alternativas in aliases.items():
        nome_coluna = next((disponiveis[x] for x in alternativas
                            if x in disponiveis), None)
        if nome_coluna is not None:
            renomear[nome_coluna] = destino
        elif destino not in {"codigo", "dias_restantes", "dias_em_aberto", "prazo_dias"}:
            faltantes.append(destino)
    if faltantes:
        raise ErroValidacaoServicos(
            f"{nome}: faltam colunas de {tipo}: {', '.join(faltantes)}."
        )
    campos = list(renomear.values())
    tabela = quadro.rename(columns=renomear).loc[:, campos].copy()
    if "codigo" not in tabela.columns:
        tabela["codigo"] = ""
    for col in ("matricula", "os", "servico", "codigo", "status",
                "dias_restantes", "dias_em_aberto", "prazo_dias"):
        if col in tabela.columns:
            tabela[col] = tabela[col].fillna("").astype(str).str.strip()
    tabela["_arquivo"] = nome
    return tabela


def preparar_planilha_servicos(nome, conteudo):
    quadros = ler_planilha(nome, conteudo)
    aprovados = []
    for i, quadro in enumerate(quadros, 1):
        try:
            aprovados.append(_padronizar_colunas(
                quadro, COLUNAS_PLANILHA, nome, tipo="acompanhamento",
            ))
        except ErroValidacaoServicos:
            if len(quadros) == 1:
                raise
    if not aprovados:
        raise ErroValidacaoServicos(
            f"{nome}: nenhuma aba contém a planilha de serviços esperada."
        )
    resultado = pd.concat(aprovados, ignore_index=True)
    if resultado.empty:
        raise ErroValidacaoServicos("A planilha de serviços não contém registros.")
    return resultado


def preparar_bases_os(arquivos):
    if not arquivos:
        raise ErroValidacaoServicos("Envie ao menos uma base de O.S.")
    quadros = []
    for nome, conteudo in arquivos:
        tabelas = ler_planilha(nome, conteudo)
        validas = []
        for quadro in tabelas:
            try:
                validas.append(_padronizar_colunas(
                    quadro, COLUNAS_BASE, nome, tipo="base de O.S.",
                ))
            except ErroValidacaoServicos:
                if len(tabelas) == 1:
                    raise
        if not validas:
            raise ErroValidacaoServicos(
                f"{nome}: nenhuma aba contém colunas de O.S., matrícula e status."
            )
        quadros.extend(validas)
    return pd.concat(quadros, ignore_index=True)
