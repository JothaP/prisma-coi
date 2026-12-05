"""Testes isolados da Validação de Serviços (Módulo 4.6)."""
from __future__ import annotations

from io import BytesIO
import zipfile
import unittest

import pandas as pd
from openpyxl import load_workbook

from validacao_servicos_core import (
    COLUNAS_LOTE, gerar_lote_xlsx, interpretar_os,
    normalizar_matricula, status_canonico, validar_servicos,
)
from validacao_servicos_leitura import (
    ErroValidacaoServicos, preparar_bases_os, preparar_planilha_servicos,
)


def plan(os, mat, serv="Desob. De Ramal", cod="121001",
         status="Backlog"):
    return dict(matricula=mat, os=os, servico=serv,
                codigo=cod, status=status)


def base(os, mat, serv="121001-DESOBSTRUÇÃO DE RAMAL", status="Pendente"):
    return dict(matricula=mat, os=os, servico=serv,
                codigo="", status=status)


def validar(p, b):
    return validar_servicos(pd.DataFrame(p), pd.DataFrame(b))


def xlsx_simples(cab, linhas):
    dados = pd.DataFrame(linhas, columns=cab)
    out = BytesIO()
    dados.to_excel(out, index=False, engine="openpyxl")
    return out.getvalue()


def xlsx_exportador_nao_padrao(cab, linhas):
    """Simula XLSX Oracle: workbook.xml e sheet1.xml na raiz."""
    from html import escape
    rows = []
    for i, linha in enumerate([cab] + linhas, 1):
        celulas = "".join(
            '<c r="%s%d" t="inlineStr"><is><t>%s</t></is></c>' %
            (chr(65 + j), i, escape(str(v), quote=False))
            for j, v in enumerate(linha)
        )
        rows.append('<row r="%d">%s</row>' % (i, celulas))
    xml = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        '<sheetData>%s</sheetData></worksheet>'
    ) % "".join(rows)
    out = BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as arq:
        arq.writestr("workbook.xml", "<workbook/>")
        arq.writestr("sheet1.xml", xml)
    return out.getvalue()


class TesteValidacaoM46(unittest.TestCase):
    def test_normalizacao_tramites_e_matriculas(self):
        self.assertEqual(normalizar_matricula("00123456.0"), "123456")
        self.assertEqual(normalizar_matricula("12.345.678"), "12345678")
        i = interpretar_os(" 12345\t/2026-2 ")
        self.assertEqual((i.numero, i.ano, i.tramite, i.completo),
                         ("12345", "2026", 2, True))
        self.assertEqual(interpretar_os("12345").completo, False)
        self.assertEqual(interpretar_os("12345/2026").completo, False)
        self.assertEqual(status_canonico("Backlog"), "Pendente")
        self.assertEqual(status_canonico("Encerrado Com Ocorrencia"),
                         "Encerrado com ocorrência")

    def test_os_sem_ano_ou_digito_entra_sempre_no_lote(self):
        ps = [
            plan("12345", "88888"),
            plan("22222/2026", "77777"),
        ]
        bs = [
            base("12345/2026-1", "88888"),
            base("22222/2026-1", "77777"),
        ]
        res = validar(ps, bs)
        self.assertEqual(len(res["lote"]), 2)
        self.assertIn("sem ano e dígito de trâmite", res["lote"].iloc[0]["Observação"])
        self.assertIn("sem dígito de trâmite", res["lote"].iloc[1]["Observação"])
        self.assertEqual(res["lote"].iloc[0]["N. O.S"], "12345")

    def test_mesma_os_pendente_e_mesmo_servico_nao_entra(self):
        res = validar(
            [plan("12345/2026-1", "88888")],
            [base("12345/2026-1", "88888")],
        )
        self.assertTrue(res["lote"].empty)
        self.assertEqual(len(res["sem_alteracao"]), 1)

    def test_retramitada_identifica_maior_digito_sem_perder_original(self):
        res = validar(
            [plan("12345/2026-1", "88888")],
            [base("12345/2026-1", "88888"),
             base("12345/2026-2", "88888")],
        )
        self.assertEqual(len(res["lote"]), 1)
        row = res["lote"].iloc[0]
        self.assertEqual(row["N. O.S"], "12345/2026-1")
        self.assertEqual(
            row["Observação"], "mudança no dígito de tramite, de 1 para 2"
        )

    def test_mudancas_de_status_e_tramite_na_mesma_observacao(self):
        res = validar(
            [plan("12345/2026-1", "88888")],
            [base("12345/2026-2", "88888",
                  "121001-DESOBSTRUÇÃO DE RAMAL", "Executada")],
        )
        nota = res["lote"].iloc[0]["Observação"]
        self.assertIn("mudança no dígito de tramite, de 1 para 2", nota)
        self.assertIn("mudança de status, de Pendente para Executada", nota)
        self.assertEqual(res["contagens"]["retramitacao"], 1)
        self.assertEqual(res["contagens"]["status_alterado"], 1)

    def test_outra_os_mesma_matricula_servico_distinto(self):
        res = validar(
            [plan("12345/2026-1", "12345")],
            [base("45678/2026-1", "12345",
                  "122001-SUBSTITUIÇÃO DE RAMAL")],
        )
        self.assertEqual(
            res["lote"].iloc[0]["Observação"],
            "Divergencia no número da O.S e Descrição do Serviço",
        )

    def test_outra_os_mesma_matricula_mesmo_servico(self):
        res = validar(
            [plan("12345/2026-1", "12345")],
            [base("45678/2026-1", "12345")],
        )
        self.assertIn(
            "Divergencia no número da O.S",
            res["lote"].iloc[0]["Observação"],
        )

    def test_codigo_com_gerador_diferente_mesma_os_entra_no_lote(self):
        for codigo_base in ("221001", "321001"):
            with self.subTest(codigo_base=codigo_base):
                resultado = validar(
                    [plan("12345/2026-1", "88888", cod="121001")],
                    [base("12345/2026-1", "88888",
                          codigo_base + "-DESOBSTRUÇÃO DE RAMAL")],
                )
                self.assertEqual(len(resultado["lote"]), 1)
                self.assertEqual(
                    resultado["lote"].iloc[0]["Observação"],
                    "O.S com dígito gerador diferente",
                )
                self.assertEqual(resultado["contagens"]["digito_gerador"], 1)
                self.assertEqual(resultado["contagens"].get("divergencia", 0), 0)

    def test_outra_os_na_mesma_matricula_com_gerador_diferente(self):
        resultado = validar(
            [plan("12345/2026-1", "88888", cod="121001")],
            [base("76543/2026-1", "88888",
                  "221001-DESOBSTRUÇÃO DE RAMAL")],
        )
        self.assertEqual(
            resultado["lote"].iloc[0]["Observação"],
            "O.S com dígito gerador diferente",
        )
        self.assertEqual(resultado["lote"].iloc[0]["N. O.S"], "12345/2026-1")

    def test_os_original_existe_mas_outra_os_tem_gerador_diferente(self):
        resultado = validar(
            [plan("12345/2026-1", "88888", cod="121001")],
            [base("12345/2026-1", "88888",
                  "121001-DESOBSTRUÇÃO DE RAMAL"),
             base("45678/2026-1", "88888",
                  "321001-DESOBSTRUÇÃO DE RAMAL")],
        )
        self.assertEqual(
            resultado["lote"].iloc[0]["Observação"],
            "O.S com dígito gerador diferente",
        )

    def test_primeiro_digito_da_os_nao_e_o_gerador_do_servico(self):
        # 12345/2026-1 -> -2 é trâmite, sem alteração no código de serviço.
        resultado = validar(
            [plan("12345/2026-1", "88888", cod="121001")],
            [base("12345/2026-2", "88888",
                  "121001-DESOBSTRUÇÃO DE RAMAL")],
        )
        self.assertEqual(
            resultado["lote"].iloc[0]["Observação"],
            "mudança no dígito de tramite, de 1 para 2",
        )
        self.assertEqual(resultado["contagens"].get("digito_gerador", 0), 0)

    def test_gerador_e_tramite_diferentes_geram_ambas_observacoes(self):
        resultado = validar(
            [plan("12345/2026-1", "88888", cod="121001")],
            [base("12345/2026-2", "88888",
                  "221001-DESOBSTRUÇÃO DE RAMAL")],
        )
        nota = resultado["lote"].iloc[0]["Observação"]
        self.assertIn("O.S com dígito gerador diferente", nota)
        self.assertIn("mudança no dígito de tramite, de 1 para 2", nota)
        self.assertNotIn("Divergencia na Descrição", nota)

    def test_nao_confunde_codigo_outro_servico_ou_matricula(self):
        # O sufixo diferente caracteriza serviço diferente, não gerador.
        resultado = validar(
            [plan("12345/2026-1", "88888", cod="121001")],
            [base("12345/2026-1", "88888",
                  "221002-SUBSTITUIÇÃO DE RAMAL")],
        )
        self.assertEqual(
            resultado["lote"].iloc[0]["Observação"],
            "Divergencia na Descrição do Serviço",
        )
        self.assertEqual(resultado["contagens"].get("digito_gerador", 0), 0)

        # Mesmo serviço e gerador diferente, mas matrícula distinta:
        # não associar as fichas.
        outro = validar(
            [plan("12345/2026-1", "88888", cod="121001")],
            [base("76543/2026-1", "99999",
                  "221001-DESOBSTRUÇÃO DE RAMAL")],
        )
        self.assertNotIn(
            "O.S com dígito gerador diferente",
            outro["lote"].iloc[0]["Observação"],
        )

    def test_codigos_geradores_iguais_nao_criam_alerta(self):
        resultado = validar(
            [plan("12345/2026-1", "88888", cod="121001")],
            [base("12345/2026-1", "88888",
                  "121001-DESOBSTRUÇÃO DE RAMAL")],
        )
        self.assertEqual(len(resultado["lote"]), 0)

    def test_gerador_multiplo_para_mesma_matricula_requer_revisao(self):
        resultado = validar(
            [plan("12345/2026-1", "88888", cod="121001")],
            [base("55555/2026-1", "88888", "221001-DESOBSTRUÇÃO DE RAMAL"),
             base("66666/2026-1", "88888", "321001-DESOBSTRUÇÃO DE RAMAL")],
        )
        self.assertEqual(len(resultado["lote"]), 1)
        nota = resultado["lote"].iloc[0]["Observação"]
        self.assertIn("O.S com dígito gerador diferente", nota)
        self.assertIn("Múltiplas O.S.", nota)

    def test_os_encontrada_com_matricula_incorreta(self):
        res = validar(
            [plan("12345/2026-1", "12345")],
            [base("12345/2026-1", "99999")],
        )
        self.assertIn("Divergencia de matrícula", res["lote"].iloc[0]["Observação"])

    def test_os_ausente_nao_afirma_encerramento(self):
        res = validar(
            [plan("12345/2026-1", "12345")],
            [base("99999/2026-1", "99999")],
        )
        nota = res["lote"].iloc[0]["Observação"]
        self.assertIn("não localizada", nota)
        self.assertNotIn("Executada", nota)
        self.assertNotIn("Cancelada", nota)

    def test_multiplas_bases_mesma_os_nao_duplicam_lote(self):
        res = validar(
            [plan("12345/2026-1", "12345")],
            [base("12345/2026-1", "12345"),
             base("12345/2026-1", "12345")],
        )
        self.assertTrue(res["lote"].empty)
        self.assertEqual(res["total_bases"], 2)

    def test_multiplas_bases_conflitantes_nao_escolhe_status(self):
        res = validar(
            [plan("12345/2026-1", "12345")],
            [base("12345/2026-1", "12345", status="Pendente"),
             base("12345/2026-1", "12345", status="Executada")],
        )
        nota = res["lote"].iloc[0]["Observação"]
        self.assertIn("Status conflitantes", nota)
        self.assertNotIn("mudança de status", nota)

    def test_planilha_com_registro_duplicado_gera_uma_linha(self):
        p = plan("12345", "12345")
        res = validar([p, p], [base("12345/2026-1", "12345")])
        self.assertEqual(len(res["lote"]), 1)
        self.assertEqual(res["registros_duplicados"], 1)

    def test_codigos_iguais_nao_confundem_variacao_na_descricao(self):
        res = validar(
            [plan("12345/2026-1", "12345",
                  serv="Reparo de Cavalete", cod="119001")],
            [base("12345/2026-1", "12345",
                  serv="119001-REPARO DE CAVALETE DE ÁGUA")],
        )
        self.assertTrue(res["lote"].empty)

    def test_xlsx_exclusivamente_quatro_colunas_texto_e_sem_formulas(self):
        res = validar(
            [plan("12345", "00088888")],
            [base("12345/2026-1", "88888")],
        )
        dados = gerar_lote_xlsx(res["lote"])
        planilha = load_workbook(BytesIO(dados))
        ws = planilha.active
        self.assertEqual(ws.max_column, 4)
        self.assertEqual([x.value for x in ws[1]], COLUNAS_LOTE)
        self.assertEqual(ws["A2"].value, "00088888")
        self.assertEqual(ws["B2"].value, "12345")
        self.assertEqual(ws["B2"].data_type, "s")
        self.assertEqual(ws.freeze_panes, "A2")
        self.assertIn("corrigir lançamento", ws["D2"].value)
        vazio = load_workbook(BytesIO(gerar_lote_xlsx(res["lote"].iloc[0:0])))
        self.assertEqual(vazio.active.max_row, 1)

    def test_leitura_excel_padrao_e_oracle_combinadas(self):
        cab1 = ["Matrícula", "Número da OS", "Serviço", "Código", "Status"]
        acompanhamento = xlsx_simples(
            cab1, [["88888", "12345/2026-1", "Desob. De Ramal",
                    "121001", "Backlog"]],
        )
        cab2 = ["Recurso", "Cód. Protocolo Origem", "Matrícula",
                "Código/Descrição", "Status da Atividade"]
        base_oracle = xlsx_exportador_nao_padrao(
            cab2, [["Equipe 1", "12345/2026-2", "88888",
                    "121001-DESOBSTRUÇÃO DE RAMAL", "Pendente"]],
        )
        base_padrao = xlsx_simples(
            cab2, [["Equipe 2", "12345/2026-1", "88888",
                    "121001-DESOBSTRUÇÃO DE RAMAL", "Pendente"]],
        )
        p = preparar_planilha_servicos("acomp.xlsx", acompanhamento)
        b = preparar_bases_os([
            ("oracle.xlsx", base_oracle), ("normal.xlsx", base_padrao)
        ])
        self.assertEqual(len(b), 2)
        resultado = validar_servicos(p, b)
        self.assertEqual(len(resultado["lote"]), 1)
        self.assertEqual(
            resultado["lote"].iloc[0]["Observação"],
            "mudança no dígito de tramite, de 1 para 2",
        )

    def test_arquivos_invalidos_falham_sem_alteracao_de_dados(self):
        with self.assertRaises(ErroValidacaoServicos):
            preparar_planilha_servicos("falso.xlsx", b"sem estrutura")
        with self.assertRaises(ErroValidacaoServicos):
            preparar_bases_os([("falso.txt", b"nada")])


if __name__ == "__main__":
    unittest.main()
