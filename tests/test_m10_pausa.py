import unittest
from unittest.mock import MagicMock

from test_m10_destino import carregar


class Pausa(unittest.TestCase):
    def setUp(self):
        m = self.m = carregar()
        m.monotonic = MagicMock(return_value=0)
        m._mostrar_lista = MagicMock()
        m.formulario = MagicMock()
        m.abertas = MagicMock(return_value=[])

    def abrir(self, item=None):
        m = self.m
        m._abrir_editor([], item)
        m.st.rerun.assert_called_once()
        m.st.rerun.reset_mock()
        m._painel()
        m.formulario.assert_called_once_with(item)
        m.abertas.assert_not_called()
        m.monotonic.return_value = 180

    def conferir_retomada(self):
        m = self.m
        m._painel()
        m.abertas.assert_not_called()
        m.monotonic.return_value = 184.99
        m._retomar(185)
        m.st.rerun.assert_not_called()
        m.monotonic.return_value = 185
        m._retomar(185)
        m.st.rerun.assert_called_once()
        m._painel()
        m.abertas.assert_called_once()
        self.assertNotIn("m10_pausa", m.st.session_state)

    def test_fechar_sem_salvar(self):
        self.abrir()
        self.m._fechar_editor()
        self.conferir_retomada()
        self.m._tabela.assert_not_called()

    def test_editar_e_salvar(self):
        item = {"id": "x", "versao": 1}
        self.abrir(item)
        m = self.m
        m.gravar("Salva", item, "Título", fechar_editor=True)
        self.assertEqual(m._tabela.call_args.kwargs["method"], "PATCH")
        m.st.rerun.reset_mock()
        self.conferir_retomada()

    def test_erro_nao_inicia_contagem(self):
        self.abrir()
        m = self.m
        m.gravar("Salva", None, "", fechar_editor=True)
        m.st.rerun.assert_not_called()
        self.assertNotIn("retomar", m.st.session_state["m10_pausa"])

    def test_nova_janela_cancela_retomada_anterior(self):
        self.abrir()
        m = self.m
        m._fechar_editor()
        m._abrir_editor([])
        m.st.rerun.reset_mock()
        m.monotonic.return_value = 186
        m._retomar(185)
        m.st.rerun.assert_not_called()
        m.abertas.assert_not_called()
