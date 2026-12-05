"""Regras de validação de serviços do PRISMA-COI (Módulo 4.6).

Faz comparação somente em memória. Não altera O.S., não atualiza o
acompanhamento nem usa qualquer serviço externo.
"""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from io import BytesIO
import re
import unicodedata

import pandas as pd


COLUNAS_LOTE = ["Matrícula", "N. O.S", "Descrição do Serviço", "Observação"]


def _limpo(valor):
    if valor is None or pd.isna(valor):
        return ""
    return str(valor).strip()


def _chave_texto(valor):
    texto = unicodedata.normalize("NFKD", _limpo(valor).casefold())
    return "".join(c for c in texto if not unicodedata.combining(c))


def normalizar_matricula(valor):
    texto = _limpo(valor)
    if re.fullmatch(r"\d+[.,]0+", texto):
        texto = re.split(r"[.,]", texto)[0]
    digitos = re.sub(r"\D", "", texto)
    return (digitos.lstrip("0") or "0") if digitos else ""


@dataclass(frozen=True)
class IdentidadeOS:
    numero: str
    ano: str
    tramite: int | None
    completo: bool

    @property
    def base(self):
        return (self.numero, self.ano)


def interpretar_os(valor):
    bruto = re.sub(r"\s+", "", _limpo(valor))
    if re.fullmatch(r"\d+[.,]0+", bruto):
        bruto = re.split(r"[.,]", bruto)[0]
    combinacao = re.fullmatch(r"(\d+)(?:/(\d{4}))?(?:-(\d+))?", bruto)
    if combinacao is None:
        primeiro = re.match(r"(\d+)", bruto)
        return IdentidadeOS(
            primeiro.group(1).lstrip("0") or "0" if primeiro else "",
            "", None, False,
        )
    numero, ano, digito = combinacao.groups()
    return IdentidadeOS(
        numero.lstrip("0") or "0",
        ano or "",
        int(digito) if digito is not None else None,
        bool(ano and digito is not None),
    )


def status_canonico(valor):
    normal = re.sub(r"\s+", " ", _chave_texto(valor)).strip()
    if normal in {"backlog", "pendente", "pendentes"}:
        return "Pendente"
    if normal in {
        "encerrado com ocorrencia", "encerrada com ocorrencia",
        "encerramento com ocorrencia",
    }:
        return "Encerrado com ocorrência"
    if normal in {"executado", "executada", "executadas", "executados"}:
        return "Executada"
    if normal in {"cancelado", "cancelada", "canceladas", "cancelados"}:
        return "Cancelada"
    return normal.title() if normal else ""


def codigo_servico(codigo, descricao):
    recebido = re.sub(r"\D", "", _limpo(codigo))
    if recebido:
        return recebido
    encontrado = re.match(r"^\s*(\d{5,8})\s*[-/]", _limpo(descricao))
    return encontrado.group(1) if encontrado else ""


def _digito_gerador_diferente(plan, base):
    """Mesmo serviço (cinco últimos dígitos), gerador diferente.

    Os códigos de serviço têm seis dígitos: 121001, 221001 e 321001
    indicam o mesmo tipo de atividade em competências distintas.
    Isso NÃO é o dígito de trâmite da O.S. (sufixo -1, -2 etc.).
    """
    codigo_planilha = codigo_servico(
        plan.get("codigo", ""), plan.get("servico", "")
    )
    codigo_base = codigo_servico(
        base.get("codigo", ""), base.get("servico", "")
    )
    return (
        bool(re.fullmatch(r"\d{6}", codigo_planilha))
        and bool(re.fullmatch(r"\d{6}", codigo_base))
        and codigo_planilha[0] != codigo_base[0]
        and codigo_planilha[1:] == codigo_base[1:]
    )


def descricao_canonica(valor):
    texto = _chave_texto(valor)
    texto = re.sub(r"^\s*\d{5,8}\s*[-/]\s*", "", texto)
    texto = re.sub(r"[^a-z0-9]+", " ", texto).strip()
    texto = re.sub(r"\b(de|da|do|agua)\b", " ", texto)
    texto = re.sub(r"\s+", " ", texto).strip()
    for abreviacao, completo in (
        ("desob ", "desobstrucao "),
        ("subst ", "substituicao "),
        ("rep ", "reparo "),
    ):
        if texto.startswith(abreviacao):
            texto = completo + texto[len(abreviacao):]
    return texto


def _servico_divergente(plan, base):
    cp = codigo_servico(plan.get("codigo", ""), plan.get("servico", ""))
    cb = codigo_servico(base.get("codigo", ""), base.get("servico", ""))
    if cp and cb:
        # Diferença apenas no primeiro dígito não representa troca de
        # serviço: é diferença de gerador, apontada separadamente no lote.
        return cp != cb and not _digito_gerador_diferente(plan, base)
    descricao_plan = descricao_canonica(plan.get("servico", ""))
    descricao_base = descricao_canonica(base.get("servico", ""))
    return bool(descricao_plan and descricao_base and descricao_plan != descricao_base)


def _incompleto(os):
    if not os.numero:
        return "Número da O.S inválido ou ausente; corrigir lançamento"
    if not os.ano and os.tramite is None:
        return "Número da O.S sem ano e dígito de trâmite; corrigir lançamento"
    if not os.ano:
        return "Número da O.S sem ano; corrigir lançamento"
    if os.tramite is None:
        return "Número da O.S sem dígito de trâmite; corrigir lançamento"
    return ""


def _registrar_contagem(contadores, mensagem):
    normal = _chave_texto(mensagem)
    if "sem ano" in normal or "sem digito" in normal or "invalido" in normal:
        contadores["os_incompleta"] += 1
    if "digito de tramite, de" in normal:
        contadores["retramitacao"] += 1
    if "digito gerador diferente" in normal:
        contadores["digito_gerador"] += 1
    if "mudanca de status" in normal:
        contadores["status_alterado"] += 1
    if "divergencia" in normal:
        contadores["divergencia"] += 1
    if "nao localizada" in normal:
        contadores["nao_localizada"] += 1
    if "multipl" in normal or "conflit" in normal or "ambigu" in normal:
        contadores["verificacao"] += 1


def validar_servicos(planilha, bases):
    """Compara por O.S.+matrícula e detecta também versões e outras O.S.

    A última tramitação é a maior versão encontrada para a mesma O.S.
    Quando bases contradizem uma mesma versão, não arbitra a situação.
    O resultado sempre preserva o número registrado na planilha original.
    """
    if planilha is None or planilha.empty:
        raise ValueError("A planilha de serviços está vazia.")
    if bases is None or bases.empty:
        raise ValueError("A base operacional está vazia.")
    obrigatorios = {"matricula", "os", "servico", "codigo", "status"}
    if not obrigatorios.issubset(planilha.columns):
        raise ValueError("Colunas obrigatórias ausentes na planilha de serviços.")
    if not obrigatorios.issubset(bases.columns):
        raise ValueError("Colunas obrigatórias ausentes na base de O.S.")

    plan = planilha.copy().fillna("")
    base = bases.copy().fillna("")
    for coluna in obrigatorios:
        plan[coluna] = plan[coluna].astype(str).str.strip()
        base[coluna] = base[coluna].astype(str).str.strip()

    duplicadas = int(plan.duplicated(
        subset=["matricula", "os", "servico", "codigo", "status"]
    ).sum())
    plan = plan.drop_duplicates(
        subset=["matricula", "os", "servico", "codigo", "status"],
        keep="first",
    )

    registros = []
    por_num_matricula = defaultdict(list)
    por_matricula = defaultdict(list)
    por_num = defaultdict(list)
    for linha in base.to_dict("records"):
        identificacao = interpretar_os(linha["os"])
        matricula = normalizar_matricula(linha["matricula"])
        if not identificacao.numero:
            continue
        item = dict(linha, identificacao=identificacao, matricula_norm=matricula)
        registros.append(item)
        por_num_matricula[(identificacao.numero, matricula)].append(item)
        por_matricula[matricula].append(item)
        por_num[identificacao.numero].append(item)

    lote, sem_alteracao = [], []
    contagens = defaultdict(int)
    for linha in plan.to_dict("records"):
        os_original = linha["os"]
        matricula_original = linha["matricula"]
        identificacao = interpretar_os(os_original)
        matricula = normalizar_matricula(matricula_original)
        observacoes = []
        corrigir_os = _incompleto(identificacao)
        if corrigir_os:
            observacoes.append(corrigir_os)
        if not matricula:
            observacoes.append("Matrícula ausente ou inválida; corrigir lançamento")

        # Busca TODOS os serviços da mesma matrícula, mesmo quando a O.S.
        # original continua pendente na base. A existência de outra O.S.
        # com o mesmo código lógico e outro gerador exige acompanhamento.
        geradores_divergentes = [
            x for x in por_matricula.get(matricula, [])
            if _digito_gerador_diferente(linha, x)
        ]
        if geradores_divergentes:
            observacoes.append("O.S com dígito gerador diferente")

        candidatos = por_num_matricula.get(
            (identificacao.numero, matricula), []
        ) if identificacao.numero and matricula else []
        if identificacao.ano:
            candidatos = [
                x for x in candidatos
                if x["identificacao"].ano == identificacao.ano
            ]

        if candidatos:
            anos = {x["identificacao"].ano for x in candidatos
                    if x["identificacao"].ano}
            if len(anos) > 1 and not identificacao.ano:
                observacoes.append(
                    "Número-base encontrado em múltiplos anos; conferir correspondência"
                )
            else:
                tramites = [
                    x["identificacao"].tramite for x in candidatos
                    if x["identificacao"].tramite is not None
                ]
                if not tramites:
                    observacoes.append(
                        "O.S na base operacional sem dígito de trâmite; verificar identificação"
                    )
                    atuais = candidatos
                else:
                    tramite_atual = max(tramites)
                    atuais = [
                        x for x in candidatos
                        if x["identificacao"].tramite == tramite_atual
                    ]
                    if (identificacao.tramite is not None
                            and identificacao.tramite != tramite_atual):
                        observacoes.append(
                            "mudança no dígito de tramite, de "
                            f"{identificacao.tramite} para {tramite_atual}"
                        )
                if tramites:
                    statuses = {status_canonico(x["status"]) for x in atuais}
                    if not all(statuses):
                        observacoes.append(
                            "Status atual ausente em uma base de O.S.; verificar situação"
                        )
                    elif len(statuses) > 1:
                        observacoes.append(
                            "Status conflitantes entre bases para a mesma O.S.; verificar situação"
                        )
                    else:
                        status_plan = status_canonico(linha["status"])
                        status_atual = next(iter(statuses))
                        if status_plan and status_atual and status_plan != status_atual:
                            observacoes.append(
                                f"mudança de status, de {status_plan} para {status_atual}"
                            )
                    if any(_servico_divergente(linha, x) for x in atuais):
                        observacoes.append("Divergencia na Descrição do Serviço")
        elif identificacao.numero and matricula:
            outras_matriculas = [
                x for x in por_num.get(identificacao.numero, [])
                if x["matricula_norm"] != matricula
                and (not identificacao.ano
                     or x["identificacao"].ano == identificacao.ano)
            ]
            alternativas = [
                x for x in por_matricula.get(matricula, [])
                if x["identificacao"].numero != identificacao.numero
            ]
            if outras_matriculas:
                observacoes.append(
                    "Divergencia de matrícula para a O.S.; conferir identificação"
                )
            elif alternativas:
                # Uma outra O.S. com mesmo serviço lógico, mudando somente
                # o gerador, NÃO pode ser apontada como descrição divergente.
                # Não atribui automaticamente uma O.S. a outra.
                if geradores_divergentes:
                    os_geradoras = {
                        (x["identificacao"].numero, x["identificacao"].ano)
                        for x in geradores_divergentes
                    }
                    if len(os_geradoras) > 1:
                        observacoes.append(
                            "Múltiplas O.S. com dígito gerador diferente "
                            "na mesma matrícula; verificar correspondência"
                        )
                else:
                    # Serviços realmente diferentes continuam sujeitos à
                    # regra anterior de divergência de O.S./descrição.
                    numeros_alternativos = {
                        (x["identificacao"].numero, x["identificacao"].ano)
                        for x in alternativas
                    }
                    divergencia_servico = any(
                        _servico_divergente(linha, x) for x in alternativas
                    )
                    if len(numeros_alternativos) == 1:
                        if divergencia_servico:
                            observacoes.append(
                                "Divergencia no número da O.S e Descrição do Serviço"
                            )
                        else:
                            observacoes.append(
                                "Divergencia no número da O.S; verificar vínculo do serviço"
                            )
                    else:
                        observacoes.append(
                            "Matrícula contém múltiplas O.S. diferentes; "
                            "verificar se houve substituição do serviço"
                        )
                        if divergencia_servico:
                            observacoes.append(
                                "Possível Divergencia no número da O.S e "
                                "Descrição do Serviço; múltiplos candidatos"
                            )
            else:
                observacoes.append(
                    "O.S não localizada nas bases enviadas; consultar outras fontes"
                )
        else:
            observacoes.append(
                "Não foi possível identificar a O.S nas bases; conferir dados"
            )

        # Um registro pode exigir várias providências; a mesma observação
        # aparece uma única vez, sem gerar múltiplas linhas de lote.
        observacoes = list(dict.fromkeys(observacoes))
        saida = {
            "Matrícula": matricula_original,
            "N. O.S": os_original,
            "Descrição do Serviço": linha["servico"],
            "Observação": "; ".join(observacoes),
        }
        if observacoes:
            lote.append(saida)
            for mensagem in observacoes:
                _registrar_contagem(contagens, mensagem)
        else:
            sem_alteracao.append(saida)

    return {
        "lote": pd.DataFrame(lote, columns=COLUNAS_LOTE),
        "sem_alteracao": pd.DataFrame(sem_alteracao, columns=COLUNAS_LOTE),
        "total_original": len(planilha),
        "total_analisado": len(plan),
        "registros_duplicados": duplicadas,
        "total_bases": len(base),
        "contagens": dict(contagens),
    }


def _texto_excel(valor):
    texto = _limpo(valor)
    # Evita que textos externos sejam interpretados como fórmulas ao abrir.
    return "'" + texto if texto.startswith(("=", "+", "-", "@")) else texto


def gerar_lote_xlsx(lote):
    """Gera SOMENTE quatro colunas, mesmo para um lote vazio."""
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill, Border, Side

    wb = Workbook()
    ws = wb.active
    ws.title = "Lote de Acompanhamento"
    ws.append(COLUNAS_LOTE)
    for linha in lote.reindex(columns=COLUNAS_LOTE).fillna("").itertuples(
        index=False, name=None
    ):
        ws.append([_texto_excel(v) for v in linha])

    ws.freeze_panes = "A2"
    ws.auto_filter.ref = f"A1:D{max(2, ws.max_row)}"
    ws.sheet_view.showGridLines = False
    larguras = {"A": 19, "B": 26, "C": 32, "D": 95}
    for coluna, largura in larguras.items():
        ws.column_dimensions[coluna].width = largura
    fill_cab = PatternFill("solid", fgColor="193C65")
    borda = Side(style="hair", color="DDE5EE")
    for celula in ws[1]:
        celula.font = Font(name="Aptos", size=11, bold=True, color="FFFFFF")
        celula.fill = fill_cab
        celula.alignment = Alignment(vertical="center", wrap_text=True)
    ws.row_dimensions[1].height = 30

    for indice, linha in enumerate(ws.iter_rows(min_row=2), 2):
        fundo = "FFFFFF" if indice % 2 == 0 else "F3F7FB"
        for celula in linha:
            celula.number_format = "@"
            celula.font = Font(name="Aptos", size=10, color="20334A")
            celula.fill = PatternFill("solid", fgColor=fundo)
            celula.alignment = Alignment(vertical="top", wrap_text=True)
            celula.border = Border(bottom=borda)
        ws.row_dimensions[indice].height = min(
            72, 30 + max(0, len(_limpo(linha[3].value)) - 115) // 90 * 15
        )
    buffer = BytesIO()
    wb.save(buffer)
    return buffer.getvalue()
