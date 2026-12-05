"""Regressões do princípio 'recipiente com etiqueta' do Farol Módulo 3.

Dados são sintéticos; não conecta ao Supabase, Google Sheets ou Streamlit.
"""
import ast
import copy
from pathlib import Path
import unittest

from farol_recipientes_identidade import reconhecer_recipientes


ROOT = Path(__file__).resolve().parents[1]
PAGE = ROOT / "pages" / "3_Farol_Operacional.py"


def vinculo(chave="antiga", evento_id="F001", os_origem="1001;1002;1003",
            latitude=-5.0900, longitude=-42.8000, bairro="Centro",
            municipio="Teresina"):
    return {
        "chave": chave, "evento_id": evento_id, "municipio": municipio,
        "bairros": bairro, "latitude": str(latitude),
        "longitude": str(longitude), "os_origem": os_origem,
        "criado_em": "01/10/2026 09:30",
    }


def atual(chave="nova", os=None, latitude=-5.0902, longitude=-42.8002,
          bairro="Centro", municipio="Teresina", misto=False):
    return {
        "chave": chave, "municipio": municipio, "bairros": bairro,
        "latitude": latitude, "longitude": longitude,
        "os": os if os is not None else ["1001", "1002", "1003", "1004"],
        "multiplos_municipios": misto,
    }


def fichas(concluida=False):
    return {
        "F001": {
            "id": "F001", "status": "Concluído" if concluida else "Em Andamento",
            "finalizado": "Sim" if concluida else "Não",
            "descricao": "Problema hidráulico registrado",
        }
    }


class TesteIdentidadeRecipiente(unittest.TestCase):
    def conferir_etiqueta(self, contexto, ficha=None):
        resultados, pendentes = reconhecer_recipientes(
            {"THE C001": contexto}, [vinculo()], fichas() if ficha is None else ficha
        )
        self.assertFalse(pendentes)
        self.assertEqual(resultados["THE C001"]["evento_id"], "F001")
        return resultados["THE C001"]

    def test_entrada_de_os_preserva_etiqueta(self):
        self.assertEqual(
            self.conferir_etiqueta(atual(os=["1001", "1002", "1003", "1004"]))["motivo"],
            "os",
        )

    def test_saida_de_os_preserva_etiqueta(self):
        self.assertEqual(
            self.conferir_etiqueta(atual(os=["1001", "1003"]))["motivo"],
            "os",
        )

    def test_substituicao_parcial_de_os_preserva_etiqueta(self):
        self.assertEqual(
            self.conferir_etiqueta(atual(os=["1001", "1002", "2001", "2002"]))["motivo"],
            "os",
        )

    def test_substituicao_total_perto_da_ancora_preserva_ficha_aberta(self):
        resp = self.conferir_etiqueta(atual(os=["2001", "2002", "2003"]))
        self.assertEqual(resp["motivo"], "ancora")
        self.assertLess(resp["distancia_m"], 120)

    def test_ficha_concluida_preservada_quando_os_comprovam_continuidade(self):
        resp = self.conferir_etiqueta(
            atual(os=["1001", "1002", "2001"]),
            ficha=fichas(concluida=True),
        )
        self.assertEqual(resp["evento_id"], "F001")

    def test_ficha_concluida_nao_reutilizada_apenas_por_proximidade(self):
        resolvidos, _ = reconhecer_recipientes(
            {"THE C001": atual(os=["2001", "2002", "2003"])},
            [vinculo()], fichas(concluida=True),
        )
        self.assertEqual(resolvidos, {})

    def test_cidade_ou_territorio_distintos_nao_compartilham_ficha(self):
        for contexto in [
            atual(municipio="Timon"),
            atual(os=["2001", "2002", "2003"], bairro="São Pedro"),
            atual(os=["2001", "2002", "2003"], latitude=-5.095, longitude=-42.8),
            atual(misto=True),
        ]:
            with self.subTest(contexto=contexto):
                resolvidos, _ = reconhecer_recipientes(
                    {"X": contexto}, [vinculo()], fichas(),
                )
                self.assertEqual(resolvidos, {})

    def test_mesma_ficha_nao_e_atribuida_a_duas_concentracoes(self):
        entradas = {
            "THE C001": atual(chave="a", os=["1001", "1002", "1003"]),
            "THE C002": atual(chave="b", os=["1001", "1002", "1003"],
                                latitude=-5.0910),
        }
        resolvidos, revisoes = reconhecer_recipientes(
            entradas, [vinculo()], fichas(),
        )
        self.assertEqual(resolvidos, {})
        self.assertEqual(set(revisoes), set(entradas))

    def test_uma_concentracao_nao_recebe_duas_fichas(self):
        antiga2 = vinculo(chave="antiga-2", evento_id="F002",
                          os_origem="1001;1002;1003")
        f = {**fichas(), "F002": {"status": "Em Andamento", "finalizado": "Não"}}
        resolvidos, revisoes = reconhecer_recipientes(
            {"THE C001": atual()}, [vinculo(), antiga2], f,
        )
        self.assertEqual(resolvidos, {})
        self.assertIn("THE C001", revisoes)

    def test_ficha_exata_reservada_nao_e_reutilizada_em_outro_recipiente(self):
        entradas = {
            "THE C001": atual(chave="antiga"),
            "THE C002": atual(chave="outra", os=["1001", "1002", "1003"]),
        }
        resolvidos, revisoes = reconhecer_recipientes(
            entradas, [vinculo()], fichas(),
        )
        self.assertEqual(resolvidos, {})
        self.assertEqual(revisoes, {})

    def test_outro_recipiente_proximo_impede_transferencia_apenas_espacial(self):
        entradas = {
            "THE C001": atual(chave="novo-1", os=["2001", "2002", "2003"]),
            "THE C002": atual(chave="novo-2", os=["3001", "3002", "3003"],
                                latitude=-5.0912, longitude=-42.801),
        }
        resolvidos, revisoes = reconhecer_recipientes(
            entradas, [vinculo()], fichas(),
        )
        self.assertEqual(resolvidos, {})
        self.assertIn("THE C001", revisoes)

    def test_nao_associa_os_em_outro_municipio_ou_ficha_ausente(self):
        v = vinculo(municipio="Timon")
        res, rev = reconhecer_recipientes({"THE C001": atual()}, [v], fichas())
        self.assertEqual(res, {})
        self.assertEqual(rev, {})
        res, rev = reconhecer_recipientes({"THE C001": atual()}, [vinculo()], {})
        self.assertEqual(res, {})

    def test_funcoes_nao_modificam_repositorios_de_entrada(self):
        c = {"THE C001": atual()}
        v = [vinculo()]
        f = fichas()
        antes = copy.deepcopy((c, v, f))
        reconhecer_recipientes(c, v, f)
        self.assertEqual((c, v, f), antes)

    def test_pagina_consulta_etiqueta_sem_gravar_e_passando_mesmo_id_ao_pdf(self):
        s = PAGE.read_text("utf-8")
        ast.parse(s)
        self.assertIn("from farol_recipientes_identidade import reconhecer_recipientes", s)
        self.assertIn("reconhecer_recipientes(\n                    contextos_ativos_acomp,", s)
        self.assertIn('vinculos_acomp_visiveis[chave_rec] = dict(', s)
        self.assertIn('"FICHA_ACOMPANHAMENTO_ID"', s)
        self.assertIn("def vinculo_recipiente_para_relatorio(concentracao):", s)
        self.assertIn("vinculo = vinculo_recipiente_para_relatorio(concentracao)", s)
        self.assertIn("or str(codigo) in recipientes_em_revisao", s)
        # A camada do recipiente não chama RPC, não grava, não apaga.
        bloco = s[
            s.index("            recipientes_reconhecidos, recipientes_em_revisao"):
            s.index("            # Uma mesma ficha pode ter várias chaves HISTÓRICAS", s.index(
                "            recipientes_reconhecidos, recipientes_em_revisao"))
        ]
        self.assertNotIn("continuar_vinculo_automaticamente(", bloco)
        self.assertNotIn("recuperar_vinculo_confirmado(", bloco)
        self.assertNotIn("registrar_vinculo(", bloco)
        self.assertNotIn("sb_criar(", bloco)


if __name__ == "__main__":
    unittest.main()
