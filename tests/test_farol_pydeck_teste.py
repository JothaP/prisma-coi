"""Regressões do espelho PyDeck do Farol: isolamento, paridade e renderizadores."""
from __future__ import annotations

import ast
from pathlib import Path
import unittest

import folium
import pandas as pd
import pydeck as pdk

from farol_pydeck_nucleo_teste import (
    COLUNAS_PONTOS, validar_pontos, filtrar_periodo,
    criar_concentracoes, ordenar_os_proximas, coordenada_valida,
)
from farol_regionais_api import unidade_operacional_os

ROOT = Path(__file__).resolve().parents[1]
PAGINA = ROOT / "pages" / "Ambiente_de_Teste.py"
M3 = ROOT / "pages" / "3_Farol_Operacional.py"
FAROL_TESTE = ROOT / "farol_pydeck_teste.py"


def renderizadores_puros():
    arvore = ast.parse(FAROL_TESTE.read_text("utf-8"))
    nomes = {
        "_pontos_geograficos", "_os_para_mapa", "_ativo_para_mapa",
        "_concentracao_para_mapa", "_centro_e_zoom",
        "montar_pydeck", "montar_folium", "_selecionado_do_mapa",
    }
    funcs = [
        n for n in arvore.body
        if isinstance(n, ast.FunctionDef) and n.name in nomes
    ]
    assert {n.name for n in funcs} == nomes
    from farol_v3_nucleo_teste import numero_coord
    import math
    from html import escape
    ns = {
        "pd": pd, "pdk": pdk, "folium": folium, "math": math,
        "RAIO_M3": 750, "escapar": escape,
        "coordenada_valida": coordenada_valida,
    }
    exec(
        compile(ast.Module(body=funcs, type_ignores=[]), str(FAROL_TESTE), "exec"),
        ns,
    )
    return ns


def os_ficticias():
    dados = []
    conjuntos = [
        ("TERESINA", "CENTRO", "THE"),
        ("Teresina", "Chapadinha Sul", "API"),
        ("Timon", "Centro", "TIM"),
        ("Picos", "Centro", "API2"),
    ]
    for cidade, bairro, prefixo in conjuntos:
        base_lat, base_lon = (-5.09, -42.80) if prefixo != "API2" else (-7.09, -41.47)
        for numero in range(3):
            dados.append({
                "Nº da O.S": f"{prefixo}-{numero}",
                "Matrícula": f"MAT-{prefixo}-{numero}",
                "Cidade": cidade, "Bairro": bairro,
                "Latitude": base_lat + numero * .00005,
                "Longitude": base_lon + numero * .00005,
                "Status OS": "Aberta", "Dt. Emissão": "29/11/2026 10:30",
                "Serviço Executado": "146005" if numero == 1 else "Falta de água",
                "Endereço": "Exemplo",
            })
    return pd.DataFrame(dados, columns=COLUNAS_PONTOS)


class TesteFarolPyDeck(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.f = renderizadores_puros()

    def test_permisoes_e_somente_leitura(self):
        pagina = PAGINA.read_text("utf-8")
        fonte = FAROL_TESTE.read_text("utf-8")
        self.assertIn('exigir_acesso_modulo("teste")', pagina)
        self.assertIn('runpy.run_path(str(copia), run_name="__main__")', pagina)
        self.assertNotIn("3_Farol_Operacional.py", pagina)
        self.assertIn("_exigir_permissao_m3()", fonte)
        self.assertIn("_valores_aba(ABA_PONTOS)", fonte)
        self.assertIn("ler_eventos_m3()", fonte)
        self.assertIn("ler_correcoes_espelho()", fonte)
        self.assertIn("dados_acompanhamento()", fonte)
        self.assertIn("listar_vinculos()", fonte)
        self.assertIn('on_select="rerun"', fonte)
        for perigoso in (
            "registrar_correcao(", "continuar_vinculo_automaticamente(",
            "excluir_fichas_acompanhamento_admin(", "limpar_dados_operacionais_admin(",
            ".append_row(", ".batch_update(", ".update(", ".delete_rows(",
            "execute_sql(", "sb_separar(", "salvar_grafico(", "upsert_pontos(",
        ):
            self.assertNotIn(perigoso, fonte)
        self.assertIn("from farol_regionais_api import", M3.read_text("utf-8"))

    def test_concentracoes_identicas_no_criterio_de_unidade(self):
        base = validar_pontos(os_ficticias())
        concs, pontos = criar_concentracoes(base, raio_m=750, minimo_os=3)
        self.assertEqual(len(concs), 4)
        self.assertEqual(
            set(concs["ID_CONCENTRACAO"]),
            {"THE C001", "API C001", "API C002", "TIM C001"},
        )
        self.assertEqual(pontos["_grupo"].nunique(), 4)
        self.assertEqual(unidade_operacional_os("Teresina", "Chapadinha Sul"), "API")
        self.assertEqual(unidade_operacional_os("Teresina", "Centro"), "THE")
        for _, conc in concs.iterrows():
            grupo = pontos[pontos["_grupo"] == conc["GRUPO"]]
            self.assertEqual(len(grupo), 3)
            unidade = {
                unidade_operacional_os(c, b)
                for c, b in zip(grupo["Cidade"], grupo["Bairro"])
            }
            self.assertEqual(len(unidade), 1)
            self.assertEqual(next(iter(unidade)), conc["ID_CONCENTRACAO"].split()[0])

    def test_mesmo_dataset_cria_mapa_webgl_e_leaflet(self):
        base = validar_pontos(os_ficticias())
        concs, _ = criar_concentracoes(base)
        os_mapa = self.f["_os_para_mapa"](base)
        vazio = pd.DataFrame()
        camadas = ["O.S.", "Concentrações"]
        deck = self.f["montar_pydeck"](
            os_mapa, concs, vazio, vazio, camadas, 750,
        )
        js = deck.to_json()
        self.assertIn("os_pydeck", js)
        self.assertIn("concentracoes_pydeck", js)
        self.assertIn("raios_pydeck", js)
        self.assertIn("ScatterplotLayer", js)
        self.assertIn("THE C001", js)
        self.assertIn("API C001", js)
        mapa_folium = self.f["montar_folium"](
            os_mapa, concs, vazio, vazio, camadas, 750,
        )
        html = mapa_folium.get_root().render()
        self.assertIn("leaflet", html.lower())
        self.assertIn("L.circle(", html)
        self.assertEqual(len(os_mapa), 12)

    def test_navegacao_e_inspecao_risco_zero(self):
        df = validar_pontos(os_ficticias())
        proximas = ordenar_os_proximas(df, -5.09, -42.80, 750)
        self.assertEqual(len(proximas), 9)
        self.assertTrue((proximas["distancia_m"] <= 750).all())
        self.assertEqual(
            self.f["_selecionado_do_mapa"]({
                "selection": {"objects": {"concentracoes_pydeck": [{
                    "ID_CONCENTRACAO": "API C001",
                }]}}
            }),
            ("concentracoes_pydeck", {"ID_CONCENTRACAO": "API C001"}),
        )

    def test_coordenadas_nulas_nao_aparecem_nos_mapas(self):
        dados = os_ficticias()
        dados["Latitude"] = dados["Latitude"].astype(object)
        dados["Longitude"] = dados["Longitude"].astype(object)
        dados.loc[0, ["Latitude", "Longitude"]] = [0, 0]
        validos = validar_pontos(dados)
        self.assertTrue(pd.isna(validos.loc[0, "Latitude"]))
        self.assertTrue(pd.isna(validos.loc[0, "Longitude"]))
        mapa = self.f["_os_para_mapa"](validos)
        self.assertEqual(len(mapa), 11)

    def test_diferentes_periodos_e_sem_coordenadas(self):
        from datetime import date
        base = os_ficticias()
        base["Latitude"] = base["Latitude"].astype(object)
        base.loc[0, "Latitude"] = ""
        base.loc[1, "Dt. Emissão"] = "15/11/2026 10:30"
        validada = validar_pontos(base)
        filtrada = filtrar_periodo(validada, date(2026, 11, 29), date(2026, 11, 29))
        self.assertEqual(len(filtrada), 11)
        concs, coordenadas = criar_concentracoes(filtrada)
        # A concentração THE perdeu 2 de 3 pontos: abaixo do mínimo,
        # sua O.S. restante continua válida mas NÃO entra no cluster.
        self.assertEqual(len(coordenadas), 9)
        self.assertIn("THE", set(filtrada["_unidade"]))
        self.assertNotIn("API C003", set(concs.get("ID_CONCENTRACAO", [])))


if __name__ == "__main__":
    unittest.main()
