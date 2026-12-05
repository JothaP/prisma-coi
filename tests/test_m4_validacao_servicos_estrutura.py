"""Verifica o cadastro inicial de Validação de Serviços sem acessar dados reais."""
from __future__ import annotations

import ast
from pathlib import Path
import unittest


RAIZ = Path(__file__).resolve().parents[1]
MENU = RAIZ / "pages" / "4_Ferramentas_Operacionais.py"
PAGINA = RAIZ / "pages" / "4_6_Validacao_de_Servicos.py"
OUTRAS = [
    "pages/4_1_Gerador_Lotes_Cancelamento.py",
    "pages/4_2_Gerador_de_Painel.py",
    "pages/4_3_Cards_Operacionais.py",
    "pages/4_4_Analise_de_Logger.py",
    "pages/4_5_Ficha_Operacional.py",
]


class TesteEstruturaValidacaoServicos(unittest.TestCase):
    def test_nova_pagina_usa_permissao_do_modulo_4(self):
        pagina = PAGINA.read_text(encoding="utf-8")
        ast.parse(pagina, filename=str(PAGINA))
        self.assertIn('exigir_acesso_modulo("4")', pagina)
        self.assertIn('if not verificar_autenticacao():', pagina)
        self.assertIn('st.stop()', pagina)
        self.assertIn('st.title("✅ Validação de Serviços")', pagina)
        self.assertIn('st.switch_page("pages/4_Ferramentas_Operacionais.py")', pagina)

    def test_menu_preserva_ferramentas_existentes_e_inclui_46(self):
        menu = MENU.read_text(encoding="utf-8")
        ast.parse(menu, filename=str(MENU))
        for pagina in OUTRAS:
            self.assertIn(pagina, menu)
        self.assertIn('col_logger, col_ficha, col_validacao = st.columns(3)', menu)
        self.assertIn('with col_validacao:', menu)
        self.assertIn('key="btn_validacao_servicos"', menu)
        self.assertIn('st.switch_page("pages/4_6_Validacao_de_Servicos.py")', menu)
        self.assertEqual(menu.count('st.switch_page("pages/4_6_Validacao_de_Servicos.py")'), 1)

    def test_estrutura_nao_processa_nem_altera_servicos(self):
        pagina = PAGINA.read_text(encoding="utf-8")
        arvore = ast.parse(pagina)
        chamadas = [
            ast.unparse(n.func) for n in ast.walk(arvore)
            if isinstance(n, ast.Call)
        ]
        self.assertFalse(any(
            nome.endswith((".write", ".update", ".insert", ".delete", ".upsert",
                             ".append_row", ".update_row", ".execute", ".rpc"))
            for nome in chamadas
        ))
        self.assertNotIn("file_uploader(", pagina)
        self.assertNotIn("st.download_button(", pagina)
        self.assertIn("Ferramenta em estruturação", pagina)


if __name__ == "__main__":
    unittest.main()
