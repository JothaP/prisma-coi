"""Janela diária da análise comportamental, inclusive na virada do dia."""
from datetime import datetime
import pandas as pd


def limites(dia, hora_inicio, hora_fim, fuso=None, vistoria=False):
    if hora_inicio == hora_fim:
        raise ValueError("Escolha horários de início e fim diferentes.")
    inicio = pd.Timestamp(datetime.combine(dia, hora_inicio), tz=fuso)
    fim = pd.Timestamp(datetime.combine(dia, hora_fim), tz=fuso)
    if fim < inicio:
        if vistoria:
            inicio -= pd.Timedelta(days=1)
        else:
            fim += pd.Timedelta(days=1)
    return inicio, fim


def selecionar_janela(ultimo, prefixo, vistoria=False):
    import streamlit as st

    # Inclui a última leitura mesmo quando ela tem segundos.
    final = ultimo.floor("min") + pd.Timedelta(minutes=0 if vistoria else 1)
    inicial = final - pd.Timedelta(minutes=30)
    a, b, c = st.columns(3)
    dia = a.date_input("Data da vistoria" if vistoria else "Data da análise",
                       value=(final if vistoria else inicial).date(),
                       format="DD/MM/YYYY", key=prefixo+"_dia")
    hora_inicio = b.time_input("Início da faixa", value=inicial.time(), step=60,
                               key=prefixo+"_inicio")
    hora_fim = c.time_input("Hora da vistoria" if vistoria else "Fim da faixa",
                            value=final.time(), step=60, key=prefixo+"_fim",
                            help=("A vistoria encerra a faixa. Se o início for posterior, ele pertence ao dia anterior."
                                  if vistoria else "Um fim anterior ao início indica o dia seguinte."))
    if dia is None or hora_inicio is None or hora_fim is None:
        return None
    try:
        inicio, fim = limites(dia, hora_inicio, hora_fim, ultimo.tz, vistoria)
    except ValueError as erro:
        st.warning(str(erro))
        return None
    horas, minutos = divmod(int((fim-inicio).total_seconds() // 60), 60)
    rotulo = f"{inicio:%d/%m/%Y %H:%M} até {fim:%d/%m/%Y %H:%M} · {horas:02d}h{minutos:02d}min"
    return inicio, fim, rotulo
