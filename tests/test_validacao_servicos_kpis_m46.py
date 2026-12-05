"""Regressões dos KPIs do Módulo 4.6 Validação de Serviços.

Testa a visão geral dos serviços (não apenas o lote) e as colunas
'Dias restantes', 'Dias em aberto' e 'Prazo (dias)' da planilha de origem.
"""
from __future__ import annotations

import ast
from copy import deepcopy
from html import escape as html_escape
from io import BytesIO
from pathlib import Path
import unittest

import pandas as pd

from validacao_servicos_indicadores import resumir_servicos
from validacao_servicos_leitura import preparar_planilha_servicos


ROOT = Path(__file__).resolve().parents[1]
PAGINA = ROOT / "pages" / "4_6_Validacao_de_Servicos.py"
LEITOR = ROOT / "validacao_servicos_leitura.py"


def linha(os, servico, codigo, restante="", aberto="", prazo=""):
    return {
        "os": os,
        "servico": servico,
        "codigo": codigo,
        "dias_restantes": restante,
        "dias_em_aberto": aberto,
        "prazo_dias": prazo,
    }


class KPIsServicosTeste(unittest.TestCase):
    def test_kpis_contam_todas_linhas_inclusive_duplicadas(self):
        a = linha("764855/2026-1", "Subst. De Ramal", "122001", "-184", "187", "3")
        base = pd.DataFrame([
            a, a,
            linha("1114656/2026-1", "Desob. De Ramal", "121001", "-124"),
            linha("998877/2026-1", "Desob. De Ramal", "121001", "8"),
            linha("123/2026-1", "Reparo de Ramal", "119001", "0"),
        ])
        resultado = resumir_servicos(base)
        self.assertEqual(resultado["total_servicos"], 5)
        self.assertEqual(resultado["tipos_desdobramento"], 3)
        self.assertEqual(resultado["servico_critico"], {
            "descricao": "Desob. De Ramal", "quantidade": 2,
        })
        self.assertEqual(resultado["maior_prazo_excedido"], {
            "os": "764855/2026-1", "dias": 184,
        })
        self.assertEqual(
            resultado["codigos_unicos"], ["119001", "121001", "122001"],
        )

    def test_ignora_variacoes_de_acentuacao_espacos_e_maiusculas(self):
        base = pd.DataFrame([
            linha("1/2026-1", "  Reparo de Ramal  ", "119001"),
            linha("2/2026-1", "reparo DE  ramal", "119001"),
            linha("3/2026-1", "REPARO DE RAMAL", "119001"),
            linha("4/2026-1", "Reparo de Cavalete", "119002"),
        ])
        resumo = resumir_servicos(base)
        self.assertEqual(resumo["servico_critico"]["quantidade"], 3)
        self.assertEqual(resumo["tipos_desdobramento"], 2)
        self.assertEqual(resumo["servico_critico"]["descricao"], "Reparo de Ramal")

    def test_usar_dias_restantes_negativos_nao_recalcular_em_aberto(self):
        base = pd.DataFrame([
            linha("1/2026-1", "Desob. De Ramal", "121001", "-184", "500", "3"),
            linha("2/2026-1", "Reparo de Ramal", "119001", "-9", "400", "3"),
        ])
        self.assertEqual(
            resumir_servicos(base)["maior_prazo_excedido"],
            {"os": "1/2026-1", "dias": 184},
        )

    def test_fallback_para_dias_aberto_menos_prazo(self):
        base = pd.DataFrame([
            linha("100/2026-1", "Desob. De Ramal", "121001", "", "25", "3"),
        ])
        self.assertEqual(
            resumir_servicos(base)["maior_prazo_excedido"],
            {"os": "100/2026-1", "dias": 22},
        )

    def test_sem_valores_de_prazo_nao_inventa_atraso(self):
        base = pd.DataFrame([
            {"os": "1/2026-1", "servico": "Desob. De Ramal", "codigo": "121001"},
            {"os": "2/2026-1", "servico": "Desob. De Ramal", "codigo": "121001"},
        ])
        resumo = resumir_servicos(base)
        self.assertIsNone(resumo["maior_prazo_excedido"])
        self.assertEqual(resumo["total_servicos"], 2)

    def test_dias_restantes_nao_vencidos_nao_sao_atraso(self):
        base = pd.DataFrame([
            linha("1/2026-1", "Desob. De Ramal", "121001", "8", "2", "10"),
            linha("2/2026-1", "Reparo de Ramal", "119001", "0", "3", "3"),
        ])
        self.assertIsNone(resumir_servicos(base)["maior_prazo_excedido"])

    def test_codigo_unico_numerico_e_lista_ordenada(self):
        base = pd.DataFrame([
            linha("1", "Subst. De Ramal", "122001"),
            linha("2", "Reparo de Ramal", "119002"),
            linha("3", "Reparo de Ramal", "119002"),
            linha("4", "Desob. De Ramal", "121001"),
            linha("5", "Outros", ""),
        ])
        self.assertEqual(resumir_servicos(base)["codigos_unicos"],
                         ["119002", "121001", "122001"])

    def test_ignora_dias_invalidos_sem_quebrar(self):
        base = pd.DataFrame([
            linha("1", "Subst. De Ramal", "122001", "—", "n/d", "3"),
            linha("2", "Desob. De Ramal", "121001", "abc", "", ""),
            linha("3", "Reparo de Ramal", "119001", "-1.500", "", ""),
        ])
        resumo = resumir_servicos(base)
        self.assertEqual(resumo["maior_prazo_excedido"]["os"], "3")

    def test_nunca_altera_dados_de_origem(self):
        base = pd.DataFrame([
            linha("1", "Desob. De Ramal", "121001", "-18")
        ])
        antes = deepcopy(base)
        resumir_servicos(base)
        pd.testing.assert_frame_equal(base, antes)

    def test_leitor_preserva_campos_adicionais_quando_presentes(self):
        dados = pd.DataFrame([
            {
                "Matrícula": "00012345", "Número da OS": "764855/2026-1",
                "Serviço": "Subst. De Ramal", "Código": "122001",
                "Status": "Backlog", "Prazo (dias)": 3,
                "Dias em aberto": 187, "Dias restantes": -184,
            }
        ])
        memoria = BytesIO()
        dados.to_excel(memoria, index=False)
        tabela = preparar_planilha_servicos("exemplo.xlsx", memoria.getvalue())
        self.assertEqual(tabela.iloc[0]["dias_restantes"], "-184")
        self.assertEqual(tabela.iloc[0]["prazo_dias"], "3")
        self.assertEqual(tabela.iloc[0]["dias_em_aberto"], "187")
        resumo = resumir_servicos(tabela)
        self.assertEqual(resumo["maior_prazo_excedido"], {
            "os": "764855/2026-1", "dias": 184,
        })

    def test_leitor_nao_exige_campos_de_prazo_em_planilhas_antigas(self):
        dados = pd.DataFrame([{
            "Matrícula": "12345", "Número da OS": "12345/2026-1",
            "Serviço": "Desob. De Ramal", "Código": "121001",
            "Status": "Backlog",
        }])
        memoria = BytesIO()
        dados.to_excel(memoria, index=False)
        tabela = preparar_planilha_servicos("antigo.xlsx", memoria.getvalue())
        self.assertEqual(resumir_servicos(tabela)["total_servicos"], 1)
        self.assertIsNone(resumir_servicos(tabela)["maior_prazo_excedido"])

    def test_layout_kpis_quatro_em_linha_com_quebra_de_texto(self):
        codigo = PAGINA.read_text("utf-8")
        self.assertIn("grid-template-columns: repeat(4, minmax(0, 1fr))", codigo)
        self.assertIn("overflow-wrap: anywhere", codigo)
        self.assertIn("min-height: 126px", codigo)
        self.assertIn("align-items: stretch", codigo)
        self.assertEqual(codigo.count('    + _caixa_kpi('), 4)
        self.assertEqual(codigo.count('    + _caixa_kpi("Total de Serviços"'), 1)
        self.assertLess(codigo.index("vs-kpis-grid"), codigo.index("**Códigos de serviços únicos:**"))
        arvore = ast.parse(codigo, filename=str(PAGINA))
        funcoes = [
            no for no in arvore.body if isinstance(no, ast.FunctionDef)
            and no.name == "_caixa_kpi"
        ]
        self.assertEqual(len(funcoes), 1)
        contexto = {"html_escape": html_escape}
        exec(
            compile(ast.Module(body=funcoes, type_ignores=[]),
                    str(PAGINA), "exec"),
            contexto,
        )
        caixa = contexto["_caixa_kpi"](
            "Serviço Crítico", "<script>serviço</script>",
            "85 registros & revisão",
        )
        self.assertNotIn("<script>", caixa)
        self.assertIn("&lt;script&gt;serviço&lt;/script&gt;", caixa)
        self.assertIn("85 registros &amp; revisão", caixa)

    def test_upload_de_servicos_libera_kpis_antes_das_bases(self):
        codigo = PAGINA.read_text("utf-8")
        arvore = ast.parse(codigo, filename=str(PAGINA))
        self.assertIn("if arquivo_servicos is None:", codigo)
        self.assertIn("if not arquivos_os:", codigo)
        self.assertNotIn("if arquivo_servicos is None or not arquivos_os:", codigo)
        self.assertLess(
            codigo.index('arquivo_servicos = st.file_uploader('),
            codigo.index('indicadores_servicos = _resumir_planilha('),
        )
        self.assertLess(
            codigo.index('indicadores_servicos = _resumir_planilha('),
            codigo.index('st.subheader("Panorama da planilha de serviços")'),
        )
        self.assertLess(
            codigo.index('st.code(",".join(codigos_unicos), language=None)'),
            codigo.index('arquivos_os = st.file_uploader('),
        )
        self.assertLess(
            codigo.index('if not arquivos_os:'),
            codigo.index('resultado = _validar_lote('),
        )
        # Executa apenas as duas funções puras, sem carregar uma base de O.S.
        funcoes = [
            no for no in arvore.body if isinstance(no, ast.FunctionDef)
            and no.name in {"_carregar_servicos", "_resumir_planilha"}
        ]
        self.assertEqual(len(funcoes), 2)
        for funcao in funcoes:
            funcao.decorator_list = []
        escopo = {
            "preparar_planilha_servicos": preparar_planilha_servicos,
            "resumir_servicos": resumir_servicos,
        }
        exec(compile(ast.Module(body=funcoes, type_ignores=[]), str(PAGINA), "exec"), escopo)
        arquivo = BytesIO()
        pd.DataFrame([
            {
                "Matrícula": "12345", "Número da OS": "100/2026-1",
                "Serviço": "Desob. De Ramal", "Código": "121001",
                "Status": "Backlog", "Dias restantes": "-21",
            },
            {
                "Matrícula": "12346", "Número da OS": "101/2026-1",
                "Serviço": "Desob. De Ramal", "Código": "121001",
                "Status": "Backlog", "Dias restantes": "-4",
            },
        ]).to_excel(arquivo, index=False)
        resumo = escopo["_resumir_planilha"]("servicos.xlsx", arquivo.getvalue())
        self.assertEqual(resumo["total_servicos"], 2)
        self.assertEqual(resumo["codigos_unicos"], ["121001"])
        self.assertEqual(resumo["servico_critico"]["quantidade"], 2)
        self.assertEqual(resumo["maior_prazo_excedido"]["dias"], 21)

    def test_cartoes_tem_contraste_explicito_para_tema_escuro_e_claro(self):
        codigo = PAGINA.read_text("utf-8")
        self.assertIn("grid-template-columns: repeat(4, minmax(0, 1fr))", codigo)
        self.assertIn("background: linear-gradient(145deg, #183655 0%, #10243d 100%)", codigo)
        self.assertIn("color: #f7faff !important;", codigo)
        self.assertIn("color: #ffffff !important;", codigo)
        self.assertIn("color: #cddff3 !important;", codigo)
        self.assertIn("color: #c5d9ed !important;", codigo)
        self.assertNotIn("var(--secondary-background-color, #f5f8fb)", codigo)

    def test_pagina_mostra_kpis_e_codigos_antes_do_resultado(self):
        codigo = PAGINA.read_text("utf-8")
        self.assertIn("resumir_servicos(_carregar_servicos(nome_servicos, conteudo_servicos))", codigo)
        for rotulo in (
            '"Total de Serviços"',
            '"Serviço Crítico"',
            '"Maior Prazo Excedido"',
            '"Tipos de Desdobramento"',
            '"**Códigos de serviços únicos:**"',
        ):
            self.assertIn(rotulo, codigo)
        self.assertLess(
            codigo.index('st.subheader("Panorama da planilha de serviços")'),
            codigo.index('st.subheader("Resultado do cruzamento")'),
        )
        self.assertIn('",".join(codigos_unicos)', codigo)
        self.assertIn("indicadores_servicos = _resumir_planilha(", codigo)
        self.assertIn("gerar_lote_xlsx(resultado)", codigo)
        self.assertIn("COLUNAS_LOTE =", (ROOT / "validacao_servicos_core.py").read_text("utf-8"))


if __name__ == "__main__":
    unittest.main()
