"""Exercita a seleção e os alertas sem gravar no banco real."""
import importlib.util
import sys
import unittest
from contextlib import nullcontext
from pathlib import Path
from unittest.mock import MagicMock, patch


def carregar():
    st = MagicMock()
    st.session_state = {"prisma_usuario_id": "ana"}
    st.form.return_value = st.container.return_value = nullcontext()
    st.button.return_value = False
    def decorador(*args, **kwargs):
        def envolver(func):
            func.clear = lambda: None
            return func
        return envolver
    st.cache_data = st.dialog = st.fragment = decorador
    auth = MagicMock()
    backend = MagicMock()
    backend.ErroPRISMA = RuntimeError
    arquivo = Path(__file__).resolve().parents[1] / "pendencias.py"
    spec = importlib.util.spec_from_file_location("m10_testado", arquivo)
    modulo = importlib.util.module_from_spec(spec)
    with patch.dict(sys.modules, {"streamlit": st, "auth": auth, "prisma_backend": backend}):
        spec.loader.exec_module(modulo)
    return modulo


class Destino(unittest.TestCase):
    def setUp(self):
        self.m = carregar()

    def test_cor_pessoal(self):
        m = self.m
        m._tabela.return_value = [{"total": 3, "destinatarios": ["ana"]}]
        m.aviso_no_sino()
        m.st.container.assert_called_with(key="m10_aviso_pessoal")
        m.st.session_state["prisma_usuario_id"] = "bia"
        m.aviso_no_sino()
        m.st.container.assert_called_with(key="m10_aviso")
        m._tabela.return_value = [{"total": 0, "destinatarios": []}]
        m.aviso_no_sino()
        self.assertEqual(m.st.button.call_count, 2)

    def test_formulario(self):
        m = self.m
        m._tabela.return_value = [{"id": "bia", "nome": "Bia"}]
        m.st.selectbox.return_value = "bia"
        m.st.text_input.return_value = "Verificar"
        m.st.text_area.return_value = ""
        m.formulario()
        dados = m._tabela.call_args.kwargs["payload"]
        self.assertEqual(dados["direcionado_a"], "bia")
        self.assertEqual(dados["criado_por"], "ana")
        m.salvar({"id": "p", "versao": 1, "direcionado_a": "bia"}, "Editar")
        self.assertIsNone(m._tabela.call_args.kwargs["payload"]["direcionado_a"])

    def test_atender_preserva_destino(self):
        m = self.m
        m.salvar({"id": "p", "versao": 1}, atender=True)
        self.assertNotIn("direcionado_a", m._tabela.call_args.kwargs["payload"])

    def test_destino_invalido(self):
        m = self.m
        m._tabela.return_value = []
        with self.assertRaises(ValueError):
            m.salvar(titulo="Verificar", direcionado_a="inativo")
