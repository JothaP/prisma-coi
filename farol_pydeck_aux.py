"""Leitura NÃO DESTRUTIVA dos gráficos temporários do Farol no laboratório.

O método de produção apaga gráficos expirados durante leitura. O laboratório
jamais executa tal limpeza; apenas filtra imagens do dia em memória.
"""
from __future__ import annotations
import base64
import gspread
from farol_graficos_temporarios import ABA, chave_logger, rotulo_logger, filtrar_loggers, data_hoje
from farol_v3_fontes_m3 import _cliente_sheets_readonly, _exigir_permissao_m3, _identificador_planilha


def indice_do_dia(planilha_id, hoje):
    _exigir_permissao_m3()
    if str(planilha_id) != _identificador_planilha():
        raise PermissionError("Fonte gráfica não corresponde ao Farol autorizado.")
    try:
        aba = _cliente_sheets_readonly().open_by_key(planilha_id).worksheet(ABA)
        linhas = aba.get_all_values()
    except gspread.WorksheetNotFound:
        return {}
    registros = {}
    for linha in linhas[1:]:
        if len(linha) < 5 or linha[0] != hoje or not linha[1]:
            continue
        try:
            imagem = base64.b64decode("".join(linha[4:]), validate=True)
        except (ValueError, TypeError):
            continue
        registros[linha[1]] = {
            "logger": linha[2],
            "atualizado_em": linha[3],
            "imagem": imagem,
        }
    return registros


def salvar_grafico(*args, **kwargs):
    raise PermissionError("Gravação indisponível no Ambiente de Teste.")


def excluir_grafico(*args, **kwargs):
    raise PermissionError("Exclusão indisponível no Ambiente de Teste.")
