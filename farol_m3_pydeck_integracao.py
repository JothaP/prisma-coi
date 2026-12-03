"""Integração reversível do mapa WebGL no Módulo 3 de produção.

Este módulo renderiza apenas o mapa e interpreta a seleção. Todas as funções
de importação, registros, acompanhamentos, eventos e PDF continuam pertencendo
a pages/3_Farol_Operacional.py, sem alteração de persistência.
O mesmo componente PyDeck foi homologado em Ambiente de Teste.
"""
from __future__ import annotations

import math

from farol_pydeck_compat import st_folium as renderizar_pydeck
from farol_pydeck_estilos import icone_svg
from farol_pydeck_nativo import (
    COR_RAIO_OS, FUNDO_RAIO_OS,
    criar_mapa as criar_mapa_nativo,
    focar_concentracao,
)


MOTOR_PADRAO = "PyDeck"
MOTORES_DISPONIVEIS = ("PyDeck", "Folium")


def _latitude_longitude(os_em_analise):
    if os_em_analise is None:
        return None
    try:
        lat = float(os_em_analise.get("Latitude"))
        lon = float(os_em_analise.get("Longitude"))
    except (TypeError, ValueError):
        return None
    if not (math.isfinite(lat) and math.isfinite(lon)
            and -90 <= lat <= 90 and -180 <= lon <= 180
            and lat != 0 and lon != 0):
        return None
    return lat, lon


def preparar_mapa_pydeck(
    bairros, analise, pocos, loggers, concentracoes, proximidades,
    eventos, raio_concentracao, raio_operacional, *,
    os_em_analise=None, codigo_foco="",
):
    """Produz cena cartográfica única com raios e marcadores nativos.

    Não realiza escrita, não consulta banco, nem modifica os DataFrames.
    A marcação de um raio de O.S. só acrescenta feições na cena local.
    """
    mapa = criar_mapa_nativo(
        bairros, analise, pocos, loggers, concentracoes, proximidades,
        mostrar_bairros=True,
        eventos_mapeados=eventos,
        raio_circulo=raio_concentracao,
        rotulos_equipamentos=True,
    )
    if codigo_foco:
        focar_concentracao(mapa, concentracoes, codigo_foco, zoom=15)
    centro_os = _latitude_longitude(os_em_analise)
    if centro_os is not None:
        lat, lon = centro_os
        mapa.raios.append({
            "latitude": lat, "longitude": lon, "radius": float(raio_operacional),
            "cor": COR_RAIO_OS, "preenchimento": FUNDO_RAIO_OS,
            "grupo": "Raio da O.S.", "titulo": "Raio operacional da O.S.",
        })
        mapa.pontos.append({
            "latitude": lat, "longitude": lon,
            "titulo": "O.S. " + str(os_em_analise.get("Nº da O.S", "—")) + " — em análise",
            "grupo": "O.S. analisada",
            "detalhe": f"Raio operacional de {int(raio_operacional)} m",
            "camada": "O.S. em análise",
            "icone": icone_svg("os_em_analise"),
            "cor": COR_RAIO_OS,
        })
    return mapa


def exibir_mapa_pydeck_producao(mapa, versao_foco=0, altura=650):
    """Mesmo controle de camadas do laboratório, com chaves exclusivas do M3."""
    return renderizar_pydeck(
        mapa, width=None, height=altura,
        returned_objects=["last_object_clicked", "last_object_clicked_tooltip"],
        key="farol_m3_pydeck_unificado",
        versao_foco=int(versao_foco),
    )


def interpretar_selecao_pydeck(estado, codigos_validos):
    """Usa identificadores do marcador, sem heurística por proximidade."""
    if not isinstance(estado, dict):
        return None
    objeto = estado.get("objeto_selecionado")
    if not isinstance(objeto, dict):
        return None
    camada = str(estado.get("tipo_objeto") or objeto.get("camada") or "")
    codigo = str(objeto.get("codigo_concentracao") or "").strip()
    numero = str(objeto.get("numero_os") or "").strip()
    token = (camada, codigo, numero, objeto.get("latitude"), objeto.get("longitude"))
    if camada in {"Concentrações", "Outras concentrações"} and codigo in codigos_validos:
        return {"tipo": "concentracao", "codigo": codigo, "token": token}
    if camada == "O.S." and numero:
        return {"tipo": "os", "numero": numero, "token": token}
    if camada in {"Poço / Ativo", "Logger", "Eventos de desabastecimento",
                  "Limites dos bairros"}:
        return {
            "tipo": "elemento", "token": token,
            "titulo": str(objeto.get("titulo") or ""),
            "grupo": str(objeto.get("grupo") or camada),
            "detalhe": str(objeto.get("detalhe") or ""),
        }
    return None
