from io import BytesIO
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
import sys
import unittest
from unittest.mock import MagicMock, patch

from PIL import Image


class Guia(unittest.TestCase):
    def setUp(self):
        modulos = {nome: MagicMock() for nome in (
            "streamlit", "auth", "alertas_farol", "direcionamento_dados",
            "farol_eventos_relatorio_integrado", "pendencias")}
        self.st = modulos["streamlit"]
        self.st.fragment = self.st.cache_data = lambda **kw: lambda f: f
        self.st.button.return_value = False
        self.st.session_state = {"pd_alertas": {"proxima_consulta": float("inf"), "pendentes": {}}}
        self.fila = {}
        modulos["alertas_farol"].receber.return_value = (self.fila, False)
        caminho = Path(__file__).resolve().parents[1] / "alertas_direcionamento.py"
        spec = spec_from_file_location("central_teste", caminho)
        self.m = module_from_spec(spec)
        contexto = patch.dict(sys.modules, modulos)
        contexto.start()
        self.addCleanup(contexto.stop)
        spec.loader.exec_module(self.m)

    def conferir(self, quantidade):
        self.m.central()
        config = self.st.set_page_config.call_args.kwargs
        self.assertEqual(self.st.popover.call_args.args[0], f"🔔 {quantidade}")
        prefixo = f"({quantidade}) " if quantidade else ""
        self.assertEqual(config["page_title"], prefixo + "PRISMA COI")
        icone = Image.open(BytesIO(config["page_icon"])).resize((16, 16))
        vermelho = any(r > 190 and g < 100 and a > 200 for r, g, b, a in (icone.getpixel((x, y)) for x in range(16) for y in range(16)))
        self.assertEqual(vermelho, quantidade > 0)

    def test_receber_consumir_limpar(self):
        self.conferir(0)
        self.fila["a"] = {"recebido": 1}
        self.st.session_state["pd_alertas"]["pendentes"]["THE", "Gurupi"] = 1
        self.conferir(2)
        self.fila.pop("a")
        self.conferir(1)
        limpar = self.st.button.call_args.kwargs
        limpar["on_click"](*limpar["args"])
        self.conferir(0)

    def test_contador_com_dois_digitos(self):
        self.fila.update({n: {"recebido": 1} for n in range(12)})
        self.conferir(12)
        self.conferir(12)

    def test_pisca_ate_confirmar_e_preserva_contador(self):
        aviso = sys.modules["pendencias"].aviso_no_sino
        self.st.session_state["prisma_usuario_id"] = "ana"
        self.fila["a"] = {"recebido": 1}
        aviso.return_value = True
        self.m.central()
        def titulo():
            return self.st.set_page_config.call_args.kwargs["page_title"]
        self.assertEqual(titulo(), "🔴 Pendência para visualizar")
        self.m._piscar_guia()
        self.assertEqual(titulo(), "(1) PRISMA COI")
        self.m._piscar_guia()
        self.assertEqual(titulo(), "🔴 Pendência para visualizar")
        aviso.assert_called_once()
        aviso.return_value = False
        self.conferir(1)
        self.st.set_page_config.reset_mock()
        self.m._piscar_guia()
        self.st.set_page_config.assert_not_called()

    def test_guia_sem_alertas_do_sino_e_troca_de_usuario(self):
        self.st.session_state["prisma_usuario_id"] = "ana"
        sys.modules["pendencias"].aviso_no_sino.return_value = True
        self.m.central()
        self.m._piscar_guia()
        self.assertEqual(self.st.set_page_config.call_args.kwargs["page_title"], "PRISMA COI")
        self.st.session_state["prisma_usuario_id"] = "bia"
        self.st.set_page_config.reset_mock()
        self.m._piscar_guia()
        self.st.set_page_config.assert_not_called()
