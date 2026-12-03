"""Regressões offline da credencial de escrita e da importação do Farol M3.

Não consulta Google Sheets, Streamlit Cloud nem usa credenciais reais.
"""
import ast
from pathlib import Path
from unittest import TestCase, main
from unittest.mock import Mock

import gspread
import pandas as pd


ROOT = Path(__file__).resolve().parents[1]
PAGINA = ROOT / "pages" / "3_Farol_Operacional.py"
CODIGO = PAGINA.read_text(encoding="utf-8")
ARVORE = ast.parse(CODIGO, filename=str(PAGINA))


def extrair_funcao(nome, ambiente):
    selecionadas = [
        node for node in ARVORE.body
        if isinstance(node, ast.FunctionDef) and node.name == nome
    ]
    assert len(selecionadas) == 1, nome
    node = selecionadas[0]
    node.decorator_list = []
    exec(compile(ast.Module(body=[node], type_ignores=[]), str(PAGINA), "exec"), ambiente)
    return ambiente[nome]


class TesteEscoposEscritaM3(TestCase):
    def test_escopos_de_edicao_e_nova_credencial_a_cada_escrita(self):
        self.assertIn(
            'ESCOPO_SHEETS_EDICAO = "https://www.googleapis.com/auth/spreadsheets"',
            CODIGO,
        )
        self.assertIn(
            'ESCOPO_DRIVE_EDICAO = "https://www.googleapis.com/auth/drive"',
            CODIGO,
        )
        credenciais = [object(), object()]
        criador = Mock(side_effect=credenciais)
        autorizador = Mock()
        conexao1 = Mock()
        conexao2 = Mock()
        autorizador.side_effect = [conexao1, conexao2]
        auth_fake = Mock(authorize=autorizador)
        ambiente = {"gspread": auth_fake, "_credenciais_google_farol_edicao": criador}
        escrita = extrair_funcao("obter_planilha_para_escrita", ambiente)
        self.assertIs(escrita("planilha-teste"), conexao1.open_by_key.return_value)
        self.assertIs(escrita("planilha-teste"), conexao2.open_by_key.return_value)
        self.assertEqual(criador.call_count, 2)
        self.assertEqual(autorizador.call_count, 2)
        self.assertIs(autorizador.call_args_list[0].args[0], credenciais[0])
        self.assertIs(autorizador.call_args_list[1].args[0], credenciais[1])

    def test_credencial_edicao_nao_herda_escopo_readonly(self):
        codigo = ast.get_source_segment(
            CODIGO, next(node for node in ARVORE.body if isinstance(node, ast.FunctionDef)
                         and node.name == "_credenciais_google_farol_edicao")
        )
        self.assertIn('scopes=list(ESCOPOS_GOOGLE_EDICAO_FAROL)', codigo)
        self.assertIn('credenciais.has_scopes([ESCOPO_SHEETS_EDICAO])', codigo)
        self.assertNotIn('spreadsheets.readonly', codigo)

    def test_escrita_da_aba_e_registro_usam_cliente_novo(self):
        for nome in ("substituir_aba", "registrar_atualizacao_base"):
            node = next(node for node in ARVORE.body
                        if isinstance(node, ast.FunctionDef) and node.name == nome)
            source = ast.get_source_segment(CODIGO, node)
            self.assertIn("obter_planilha_para_escrita(SPREADSHEET_ID)", source)

    def test_falha_no_update_nao_apaga_registros_anteriores(self):
        ws = Mock()
        ws.row_count = 1000
        ws.col_count = 20
        ws.update.side_effect = PermissionError("OAuth 403")
        ambiente = {
            "exigir_edicao_farol": Mock(),
            "obter_planilha_para_escrita": Mock(return_value=object()),
            "garantir_cabecalho_exato": Mock(return_value=ws),
            "SPREADSHEET_ID": "planilha-teste",
            "NOME_ABA_PONTOS": "PONTOS",
            "limpar_valor": str,
            "invalidar_cache": Mock(),
        }
        substituir = extrair_funcao("substituir_aba", ambiente)
        base = pd.DataFrame([{"Nº da O.S": "123", "Latitude": "-5.123456"}])
        with self.assertRaises(PermissionError):
            substituir("PONTOS", ["Nº da O.S", "Latitude"], base)
        ws.update.assert_called_once()
        ws.clear.assert_not_called()
        ws.batch_clear.assert_not_called()
        ws.resize.assert_not_called()
        ambiente["invalidar_cache"].assert_not_called()

    def test_limpeza_so_apos_gravacao_confirmada(self):
        ws = Mock()
        ws.row_count = 1000
        ws.col_count = 20
        chamadas = []
        ws.update.side_effect = lambda *a, **k: chamadas.append("update")
        ws.batch_clear.side_effect = lambda *a, **k: chamadas.append("batch_clear")
        ambiente = {
            "exigir_edicao_farol": Mock(),
            "obter_planilha_para_escrita": Mock(return_value=object()),
            "garantir_cabecalho_exato": Mock(return_value=ws),
            "SPREADSHEET_ID": "planilha-teste",
            "NOME_ABA_PONTOS": "PONTOS",
            "limpar_valor": str,
            "invalidar_cache": Mock(),
        }
        substituir = extrair_funcao("substituir_aba", ambiente)
        base = pd.DataFrame([{"Nº da O.S": "001", "Latitude": "-5.123456"}])
        substituir("PONTOS", ["Nº da O.S", "Latitude"], base)
        self.assertEqual(chamadas, ["update", "batch_clear"])
        ws.clear.assert_not_called()
        self.assertEqual(ws.update.call_args.kwargs["value_input_option"], "RAW")
        self.assertEqual(ws.update.call_args.args[1][1], ["001", "-5.123456"])
        ambiente["invalidar_cache"].assert_called_once()

    def test_importacao_distingue_etapas_do_erro_403(self):
        codigo = CODIGO
        self.assertIn('"insufficient authentication scopes" in str(erro_google).lower()', codigo)
        self.assertIn('etapa_importacao_os = "gravação de PONTOS"', codigo)
        self.assertIn('etapa_importacao_os = "registro da última atualização"', codigo)
        self.assertIn("Antes de repetir a importação, confira a aba PONTOS", codigo)
        self.assertIn("Não compartilhe o conteúdo de gcp_json.", codigo)

    def test_pydeck_do_modulo3_intacto(self):
        self.assertIn('motor_mapa = st.radio(', CODIGO)
        self.assertIn('options=("PyDeck", "Folium")', CODIGO)
        self.assertIn('mapa_webgl = preparar_mapa_pydeck(', CODIGO)


if __name__ == "__main__":
    main()
