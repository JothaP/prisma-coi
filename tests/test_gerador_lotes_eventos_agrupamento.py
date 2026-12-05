"""Regressão do lote de Eventos (Módulo 4.1).

Verifica cruzamento real por área, agrupamento de bairros, O.S. distintas,
datas/horários e layout de exportação sem iniciar Streamlit ou Sheets.
"""
import ast
from datetime import datetime
from pathlib import Path
import re
import unicodedata
import unittest
from types import SimpleNamespace

import pandas as pd


FONTE = (Path(__file__).resolve().parents[1]
         / "gerador_lotes" / "ferramentas" / "eventos.py")
ARVORE = ast.parse(FONTE.read_text(encoding="utf-8"), filename=str(FONTE))
FUNCOES = {
    "normalizar_texto", "encontrar_coluna", "converter_datetime_evento",
    "normalizar_matricula", "eh_todo_municipio",
    "separar_areas_impactadas", "normalizar_nome_area_com_qualificadores",
    "tokenizar_area", "areas_evento_correspondem", "preparar_eventos",
    "formatar_periodo_evento", "limpar_texto_observacao", "montar_observacao",
    "limpar_bairro_lote_eventos", "consolidar_linhas_lote_eventos",
    "cruzar_eventos_com_backlog", "filtrar_os_por_chaves",
}
CONSTANTES = {
    "REGRA_PADRAO", "REGRAS_JANELA", "PADROES_TODO_MUNICIPIO",
    "SINONIMOS_AREAS", "COLUNAS_LOTE",
}
ambiente = {
    "pd": pd, "re": re, "datetime": datetime, "unicodedata": unicodedata,
}
funcs = []
for no in ARVORE.body:
    if isinstance(no, ast.Assign):
        nomes = {x.id for x in no.targets if isinstance(x, ast.Name)}
        for nome in nomes & CONSTANTES:
            ambiente[nome] = ast.literal_eval(no.value)
    if isinstance(no, ast.FunctionDef) and no.name in FUNCOES:
        funcs.append(no)
assert {x.name for x in funcs} == FUNCOES
exec(compile(ast.Module(body=funcs, type_ignores=[]), str(FONTE), "exec"), ambiente)

COLUNAS_LOTE = ambiente["COLUNAS_LOTE"]


def evento(area, *, cidade="Teresina", inicio="13/11/2026 18:00",
           fim="14/11/2026 09:08", servico="Falta de Energia Elétrica",
           ativo="PL-THE-EAT0022"):
    return {
        "Cidade": cidade,
        "Áreas Impactadas": area,
        "Início": inicio,
        "Término Real": fim,
        "Serviço": servico,
        "Código do Ativo": ativo,
    }


def ordem(numero, bairro, *, cidade="Teresina", inicio_sla="13/11/2026 19:00",
          matricula=None):
    return {
        "CIDADE": cidade,
        "BAIRRO": bairro,
        "INÍCIO DO SLA": inicio_sla,
        "COD. PROTOCOLO ORIGEM": str(numero),
        "MATRICULA": str(matricula if matricula is not None else numero),
    }


def gerar(eventos, ordens):
    preparados, avisos, estatisticas = ambiente["preparar_eventos"](
        pd.DataFrame(eventos)
    )
    assert not avisos, avisos
    assert estatisticas["validos"] == len(eventos), estatisticas
    return ambiente["cruzar_eventos_com_backlog"](
        preparados, pd.DataFrame(ordens), "THE"
    )


class TesteLotesEventosConsolidados(unittest.TestCase):
    def test_amostra_quatro_bairros_uma_linha_seis_os(self):
        eventos = [
            evento("MORROS"),
            evento("NOVO URUGUAI"),
            evento("SATELITE PARCIAL"),
            evento("VALE QUEM TEM"),
        ]
        ordens = [
            ordem(1001, "Morros"), ordem(1002, "Morros"),
            ordem(1003, "Novo Uruguai"),
            ordem(1004, "Satélite"),
            ordem(1005, "Vale Quem Tem"), ordem(1006, "Vale Quem Tem"),
        ]
        lote, qtd_backlog, avisos, qtd_os, protocolos = gerar(eventos, ordens)
        self.assertEqual(len(lote), 1)
        self.assertEqual(lote.columns.tolist(), COLUNAS_LOTE)
        linha = lote.iloc[0]
        self.assertEqual(int(linha["Quant. de O.S"]), 6)
        self.assertEqual(linha["Cidade"], "TERESINA")
        self.assertEqual(
            linha["Bairro"], "MORROS, NOVO URUGUAI, SATELITE, VALE QUEM TEM"
        )
        self.assertNotIn("PARCIAL", linha["Bairro"])
        self.assertEqual(linha["Ano"], 2026)
        self.assertEqual(linha["Mês"], 11)
        self.assertEqual(linha["Dia"], "13 a 14")
        self.assertEqual(linha["Hora Inicial"], "18:00")
        self.assertEqual(linha["Hora Final"], "09:08")
        self.assertEqual(
            linha["Observação"], "Falta de Energia Elétrica/PL-THE-EAT0022"
        )
        self.assertEqual(qtd_os, 6)
        self.assertEqual(qtd_backlog, 6)
        self.assertEqual(len(protocolos), 6)
        self.assertTrue(all("Falta de Energia Elétrica/PL-THE-EAT0022" in p
                            for p in protocolos))

    def test_os_repetida_em_areas_equivalentes_conta_uma_vez(self):
        lote, _, _, qtd_os, protocolos = gerar(
            [evento("MORROS, MORROS (PARCIAL), MORROS PARCIALMENTE")],
            [ordem(2001, "Morros"), ordem(2002, "Morros")]
        )
        self.assertEqual(len(lote), 1)
        self.assertEqual(lote.iloc[0]["Bairro"], "MORROS")
        self.assertEqual(int(lote.iloc[0]["Quant. de O.S"]), 2)
        self.assertEqual(qtd_os, 2)
        self.assertEqual(len(protocolos), 2)

    def test_mesma_observacao_mas_horario_diferente_nao_agrupa(self):
        eventos = [
            evento("MORROS"),
            evento("NOVO URUGUAI", inicio="13/11/2026 18:01"),
        ]
        ordens = [ordem(3001, "Morros"), ordem(3002, "Novo Uruguai")]
        lote, *_ = gerar(eventos, ordens)
        self.assertEqual(len(lote), 2)
        self.assertEqual(lote["Hora Inicial"].tolist(), ["18:00", "18:01"])

    def test_mesma_observacao_diferente_data_nao_agrupa(self):
        eventos = [
            evento("MORROS", inicio="13/11/2026 18:00",
                   fim="14/11/2026 09:08"),
            evento("NOVO URUGUAI", inicio="14/11/2026 18:00",
                   fim="15/11/2026 09:08"),
        ]
        ordens = [
            ordem(3101, "Morros", inicio_sla="13/11/2026 19:00"),
            ordem(3102, "Novo Uruguai", inicio_sla="14/11/2026 19:00"),
        ]
        lote, *_ = gerar(eventos, ordens)
        self.assertEqual(len(lote), 2)

    def test_mesma_data_mas_observacao_diferente_nao_agrupa(self):
        eventos = [
            evento("MORROS"),
            evento("NOVO URUGUAI", ativo="PL-THE-OUTRO"),
        ]
        ordens = [ordem(3201, "Morros"), ordem(3202, "Novo Uruguai")]
        lote, *_ = gerar(eventos, ordens)
        self.assertEqual(len(lote), 2)
        self.assertEqual(lote["Observação"].nunique(), 2)

    def test_mesmo_evento_em_cidades_diferentes_nao_agrupa(self):
        eventos = [
            evento("MORROS", cidade="Teresina"),
            evento("MORROS", cidade="Timon"),
        ]
        ordens = [
            ordem(3301, "Morros", cidade="Teresina"),
            ordem(3302, "Morros", cidade="Timon"),
        ]
        lote, *_ = gerar(eventos, ordens)
        self.assertEqual(len(lote), 2)
        self.assertEqual(set(lote["Cidade"]), {"TERESINA", "TIMON"})

    def test_sem_os_na_area_nao_adiciona_bairro_ao_agrupamento(self):
        lote, _, _, qtd_os, _ = gerar(
            [evento("MORROS"), evento("SATELITE PARCIAL")],
            [ordem(3401, "Morros")]
        )
        self.assertEqual(len(lote), 1)
        self.assertEqual(lote.iloc[0]["Bairro"], "MORROS")
        self.assertEqual(qtd_os, 1)

    def test_preserva_ordem_dos_eventos_e_dos_bairros(self):
        eventos = [
            evento("VALE QUEM TEM"), evento("MORROS"),
            evento("NOVO URUGUAI"),
        ]
        ordens = [
            ordem(3501, "Vale Quem Tem"), ordem(3502, "Morros"),
            ordem(3503, "Novo Uruguai"),
        ]
        lote, *_ = gerar(eventos, ordens)
        self.assertEqual(lote.iloc[0]["Bairro"],
                         "VALE QUEM TEM, MORROS, NOVO URUGUAI")

    def test_qualificador_parcial_sem_nome_vazio(self):
        f = ambiente["limpar_bairro_lote_eventos"]
        self.assertEqual(f("SATÉLITE (PARCIAL)"), "SATELITE")
        self.assertEqual(f("VALE QUEM TEM PARCIALMENTE"), "VALE QUEM TEM")
        self.assertEqual(f("MORROS - PARCIAL"), "MORROS")
        self.assertEqual(f("MORROS"), "MORROS")

    def test_vinculo_transfere_exatamente_seis_os_quatro_bairros(self):
        eventos = [
            evento("MORROS"), evento("NOVO URUGUAI"),
            evento("SATELITE PARCIAL"), evento("VALE QUEM TEM"),
        ]
        ordens = [
            ordem(5101, "Morros"), ordem(5102, "Morros"),
            ordem(5103, "Novo Uruguai"), ordem(5104, "Satélite"),
            ordem(5105, "Vale Quem Tem"), ordem(5106, "Vale Quem Tem"),
        ]
        preparados, _, _ = ambiente["preparar_eventos"](pd.DataFrame(eventos))
        lote, _, _, quantidade, _, vinculos = ambiente[
            "cruzar_eventos_com_backlog"
        ](preparados, pd.DataFrame(ordens), "THE", retornar_vinculos=True)

        self.assertEqual(len(lote), 1)
        self.assertEqual(quantidade, 6)
        self.assertEqual(len(vinculos), 1)
        self.assertEqual(vinculos[0]["quantidade"], 6)
        self.assertEqual(len(vinculos[0]["chaves_os"]), 6)
        selecionadas, faltantes, repetidos = ambiente[
            "filtrar_os_por_chaves"
        ](pd.DataFrame(ordens), vinculos[0]["chaves_os"])
        self.assertEqual(len(selecionadas), 6)
        self.assertEqual(faltantes, set())
        self.assertEqual(repetidos, 0)
        self.assertEqual(
            set(selecionadas["COD. PROTOCOLO ORIGEM"]),
            {str(i) for i in range(5101, 5107)},
        )
        self.assertEqual(lote.columns.tolist(), COLUNAS_LOTE)
        self.assertNotIn("chaves_os", lote.columns)

    def test_vinculo_respeita_janela_que_atravessa_meia_noite(self):
        eventos = [
            evento("MORROS", inicio="13/11/2026 23:30",
                   fim="14/11/2026 00:40"),
        ]
        ordens = [
            ordem(6101, "Morros", inicio_sla="13/11/2026 22:45"),
            ordem(6102, "Morros", inicio_sla="14/11/2026 02:30"),
            ordem(6103, "Morros", inicio_sla="13/11/2026 20:00"),
            ordem(6104, "Morros", inicio_sla="14/11/2026 04:00"),
        ]
        preparados, _, _ = ambiente["preparar_eventos"](pd.DataFrame(eventos))
        resultado = ambiente["cruzar_eventos_com_backlog"](
            preparados, pd.DataFrame(ordens), "THE", retornar_vinculos=True
        )
        lote, _, _, total, _, vinculos = resultado
        self.assertEqual(total, 2)
        self.assertEqual(int(lote.iloc[0]["Quant. de O.S"]), 2)
        selecionadas, ausentes, _ = ambiente["filtrar_os_por_chaves"](
            pd.DataFrame(ordens), vinculos[0]["chaves_os"]
        )
        self.assertEqual(ausentes, set())
        self.assertEqual(set(selecionadas["COD. PROTOCOLO ORIGEM"]),
                         {"6101", "6102"})

    def test_vinculo_respeita_dia_inteiro_entre_meses(self):
        eventos = [
            evento("MORROS", inicio="30/11/2026 23:30",
                   fim="01/12/2026 02:00"),
        ]
        ordens = [
            ordem(6201, "Morros", inicio_sla="30/11/2026 00:01"),
            ordem(6202, "Morros", inicio_sla="01/12/2026 23:59"),
            ordem(6203, "Morros", inicio_sla="02/12/2026 00:00"),
        ]
        preparados, _, _ = ambiente["preparar_eventos"](
            pd.DataFrame(eventos), regra_janela="dia_inteiro"
        )
        resultado = ambiente["cruzar_eventos_com_backlog"](
            preparados, pd.DataFrame(ordens), "THE", retornar_vinculos=True
        )
        self.assertEqual(resultado[3], 2)
        _, vinculos = resultado[0], resultado[5]
        selecionadas, ausentes, repetidos = ambiente["filtrar_os_por_chaves"](
            pd.DataFrame(ordens), vinculos[0]["chaves_os"]
        )
        self.assertEqual(ausentes, set())
        self.assertEqual(repetidos, 0)
        self.assertEqual(set(selecionadas["COD. PROTOCOLO ORIGEM"]),
                         {"6201", "6202"})

    def test_vinculo_contabiliza_os_unica_com_duplicatas_no_backlog(self):
        eventos = [evento("MORROS")]
        ordens = [
            ordem(7101, "Morros"), ordem(7101, "Morros"),
            ordem(7102, "Morros"),
        ]
        preparados, _, _ = ambiente["preparar_eventos"](pd.DataFrame(eventos))
        resultado = ambiente["cruzar_eventos_com_backlog"](
            preparados, pd.DataFrame(ordens), "THE", retornar_vinculos=True
        )
        self.assertEqual(resultado[3], 2)
        selecionadas, ausentes, repetidos = ambiente["filtrar_os_por_chaves"](
            pd.DataFrame(ordens), resultado[5][0]["chaves_os"]
        )
        self.assertEqual(len(selecionadas), 2)
        self.assertEqual(len(ausentes), 0)
        self.assertEqual(repetidos, 1)

    def test_vinculo_revela_os_ausente_sem_substituir_por_similar(self):
        eventos = [evento("MORROS")]
        ordens = [ordem(7201, "Morros"), ordem(7202, "Morros")]
        preparados, _, _ = ambiente["preparar_eventos"](pd.DataFrame(eventos))
        resultado = ambiente["cruzar_eventos_com_backlog"](
            preparados, pd.DataFrame(ordens), "THE", retornar_vinculos=True
        )
        selecionadas, ausentes, _ = ambiente["filtrar_os_por_chaves"](
            pd.DataFrame(ordens[:1]), resultado[5][0]["chaves_os"]
        )
        self.assertEqual(len(selecionadas), 1)
        self.assertEqual(ausentes, {("7202", "7202")})

    def test_vinculo_isola_eventos_distintos_com_os_sobrepostas(self):
        eventos = [
            evento("MORROS", inicio="13/11/2026 18:00",
                   fim="14/11/2026 09:08"),
            evento("MORROS", inicio="13/11/2026 19:00",
                   fim="14/11/2026 10:00"),
        ]
        ordens = [ordem(7301, "Morros"), ordem(7302, "Morros")]
        preparados, _, _ = ambiente["preparar_eventos"](pd.DataFrame(eventos))
        resultado = ambiente["cruzar_eventos_com_backlog"](
            preparados, pd.DataFrame(ordens), "THE", retornar_vinculos=True
        )
        self.assertEqual(len(resultado[0]), 2)
        self.assertEqual(len(resultado[5]), 2)
        self.assertEqual(resultado[3], 4)  # vínculo em dois eventos
        for vinculo in resultado[5]:
            self.assertEqual(vinculo["quantidade"], 2)
            selecionadas, ausentes, _ = ambiente["filtrar_os_por_chaves"](
                pd.DataFrame(ordens), vinculo["chaves_os"]
            )
            self.assertEqual(len(selecionadas), 2)
            self.assertFalse(ausentes)

    def test_selecao_vinculada_gera_lote_de_cancelamento_sem_perder_os(self):
        fonte_filtragem = FONTE.with_name("filtragem.py")
        arvore_filtragem = ast.parse(
            fonte_filtragem.read_text("utf-8"), filename=str(fonte_filtragem)
        )
        nomes = {
            "localizar_coluna", "parse_protocolo", "gerar_lote_cancelamento"
        }
        funcoes = [
            funcao for funcao in arvore_filtragem.body
            if isinstance(funcao, ast.FunctionDef) and funcao.name in nomes
        ]
        self.assertEqual(len(funcoes), 3)
        contexto = {
            "pd": pd,
            "re": re,
            "normalizar_texto": ambiente["normalizar_texto"],
            "obter_zona": lambda cidade: 1,
        }
        exec(
            compile(ast.Module(body=funcoes, type_ignores=[]),
                    str(fonte_filtragem), "exec"),
            contexto,
        )

        dados = [
            ordem("8101/2026-1", "Morros", matricula="8888"),
            ordem("8102/2026-1", "Satélite", matricula="9999"),
        ]
        preparados, _, _ = ambiente["preparar_eventos"](pd.DataFrame([
            evento("MORROS"), evento("SATELITE"),
        ]))
        resultado = ambiente["cruzar_eventos_com_backlog"](
            preparados, pd.DataFrame(dados), "THE", retornar_vinculos=True
        )
        self.assertEqual(resultado[3], 2)
        selecionadas, ausentes, _ = ambiente["filtrar_os_por_chaves"](
            pd.DataFrame(dados), resultado[5][0]["chaves_os"]
        )
        self.assertFalse(ausentes)
        lote, log = contexto["gerar_lote_cancelamento"](
            selecionadas, "THE", observacao="Evento operacional"
        )
        self.assertEqual(len(lote), 2)
        self.assertEqual(len(log), 0)
        self.assertEqual(set(lote["Numero Do Pedido"]), {8101, 8102})
        self.assertEqual(set(lote["Ano Do Pedido"]), {"2026"})
        self.assertEqual(set(lote["Tipo Encerramento"]), {6})
        self.assertEqual(set(lote["Observações"]), {"Evento operacional"})

    def test_vinculo_com_protocolo_invalido_e_separado_no_log(self):
        fonte_filtragem = FONTE.with_name("filtragem.py")
        arvore_filtragem = ast.parse(
            fonte_filtragem.read_text("utf-8"), filename=str(fonte_filtragem)
        )
        nomes = {
            "localizar_coluna", "parse_protocolo", "gerar_lote_cancelamento"
        }
        funcoes = [
            funcao for funcao in arvore_filtragem.body
            if isinstance(funcao, ast.FunctionDef) and funcao.name in nomes
        ]
        contexto = {
            "pd": pd, "re": re,
            "normalizar_texto": ambiente["normalizar_texto"],
            "obter_zona": lambda cidade: 1,
        }
        exec(
            compile(ast.Module(body=funcoes, type_ignores=[]),
                    str(fonte_filtragem), "exec"),
            contexto,
        )
        dados = [
            ordem("8101/2026-1", "Morros", matricula="8888"),
            ordem("8102", "Morros", matricula="9999"),
        ]
        preparados, _, _ = ambiente["preparar_eventos"](
            pd.DataFrame([evento("MORROS")])
        )
        resultado = ambiente["cruzar_eventos_com_backlog"](
            preparados, pd.DataFrame(dados), "THE", retornar_vinculos=True
        )
        self.assertEqual(resultado[3], 2)
        selecionadas, ausentes, _ = ambiente["filtrar_os_por_chaves"](
            pd.DataFrame(dados), resultado[5][0]["chaves_os"]
        )
        self.assertEqual(len(selecionadas), 2)
        self.assertFalse(ausentes)
        lote, log = contexto["gerar_lote_cancelamento"](
            selecionadas, "THE", observacao="Evento"
        )
        self.assertEqual(len(lote), 1)
        self.assertEqual(len(log), 1)
        self.assertIn("Protocolo inválido", log.iloc[0]["Motivo"])

    def test_fluxo_nao_substitui_filtros_manuais_e_transfere_modo(self):
        codigo_eventos = FONTE.read_text("utf-8")
        codigo_filtragem = FONTE.with_name("filtragem.py").read_text("utf-8")
        codigo_vinculado = FONTE.with_name(
            "filtragem_vinculada.py"
        ).read_text("utf-8")
        self.assertIn('retornar_vinculos=True', codigo_eventos)
        self.assertIn('"filtragem_evento_vinculado"', codigo_eventos)
        self.assertIn('st.session_state["ferramenta_atual"] = "filtragem"',
                      codigo_eventos)
        self.assertIn('st.session_state["filtragem_modo_api_the"] = modo_resultado',
                      codigo_eventos)
        self.assertIn('filtrar_os_por_chaves(df_base, vinculo["chaves_os"])',
                      codigo_vinculado)
        self.assertIn('id(df_base) != vinculo["id_base"]', codigo_vinculado)
        self.assertIn('if vinculo is not None:', codigo_filtragem)
        self.assertIn('render_filtragem_vinculada(', codigo_filtragem)
        self.assertLess(
            codigo_filtragem.index('if vinculo is not None:'),
            codigo_filtragem.index('arquivo_eventos_ativo = ('),
        )
        self.assertIn('def aplicar_filtros(', codigo_filtragem)
        self.assertIn('def aplicar_filtros_arquivo_eventos(', codigo_filtragem)

    def test_importacao_eventos_na_filtragem_nao_substitui_base_do_hub(self):
        fonte_filtragem = FONTE.with_name("filtragem.py")
        codigo = fonte_filtragem.read_text("utf-8")
        self.assertNotIn('st.session_state.df_eventos =', codigo)
        self.assertNotIn('st.session_state.get("df_eventos")', codigo)
        self.assertNotIn('st.session_state.pop(\n                    "df_eventos"', codigo)
        self.assertIn("df_eventos_importados_filtragem", codigo)

        ast_filtragem = ast.parse(codigo, filename=str(fonte_filtragem))
        funcoes = [
            funcao for funcao in ast_filtragem.body
            if isinstance(funcao, ast.FunctionDef)
            and funcao.name == "limpar_filtros_tela"
        ]
        self.assertEqual(len(funcoes), 1)
        fonte_eventos = object()
        estado = {
            "df_eventos": fonte_eventos,
            "df_eventos_importados_filtragem": object(),
            "filtragem_eventos_upload_versao": 3,
        }
        contexto = {
            "st": SimpleNamespace(session_state=estado),
            "limpar_resultado": lambda: None,
        }
        exec(
            compile(
                ast.Module(body=funcoes, type_ignores=[]),
                str(fonte_filtragem), "exec",
            ),
            contexto,
        )
        contexto["limpar_filtros_tela"]()
        self.assertIs(estado["df_eventos"], fonte_eventos)
        self.assertNotIn("df_eventos_importados_filtragem", estado)
        self.assertEqual(estado["filtragem_eventos_upload_versao"], 4)

    def test_vinculo_bloqueia_fontes_obsoletas_e_prefere_observacao_do_evento(self):
        fonte_eventos = FONTE.read_text("utf-8")
        fonte_vinculada = FONTE.with_name("filtragem_vinculada.py").read_text("utf-8")
        self.assertIn("eventos_fonte_assinatura", fonte_eventos)
        self.assertIn("eventos_fonte_id", fonte_eventos)
        self.assertIn('st.session_state["filtragem_vinculo_observacao"]', fonte_eventos)
        self.assertIn('assinaturas.get("eventos") != vinculo["assinatura_eventos"]',
                      fonte_vinculada)
        self.assertIn('id(obter_base("eventos")) != vinculo["id_eventos"]',
                      fonte_vinculada)
        self.assertIn('id(df_base) != vinculo["id_base"]', fonte_vinculada)

    def test_resultado_sem_eventos_compatibilidade(self):
        cols = COLUNAS_LOTE
        resultado = ambiente["consolidar_linhas_lote_eventos"]([])
        self.assertTrue(resultado.empty)
        self.assertEqual(resultado.columns.tolist(), cols)


if __name__ == "__main__":
    unittest.main()
