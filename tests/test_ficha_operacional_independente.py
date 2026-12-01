"""Regressão do modelo independente de acompanhamento e ficha técnica."""
from pathlib import Path
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import pytest
import fitz
from ficha_operacional_core import (
    new_project, normalize_project, upsert_record, delete_record, find_record,
    generate_pdf, ValidationError,
)

def resumo(bairros, **kwargs):
    return {"bairros":bairros,"resumo":{"status":"Em andamento","atividades":["ATIVIDADE_EXCLUSIVA"],**kwargs}}

def detalhe(bairros, **kwargs):
    return {"bairros":bairros,"detalhes":{"observacoes":"OBSERVACAO_EXCLUSIVA",**kwargs}}

def test_independencia(tmp_path):
    p=new_project()
    assert p["schema_version"]==3 and p["resumos"]==p["fichas"]==[]
    p,sid=upsert_record(p,resumo(["BAIRRO_RESUMO_A","BAIRRO_RESUMO_B"]),collection="resumos")
    assert len(p["resumos"])==1 and not p["fichas"]
    p,did=upsert_record(p,detalhe(["BAIRRO_DETALHE_C"]),collection="fichas")
    assert len(p["resumos"])==len(p["fichas"])==1
    assert "detalhes" not in find_record(p,sid,"resumos")
    assert "resumo" not in find_record(p,did)
    assert normalize_project(p)==p
    path=generate_pdf(p,tmp_path/"independente.pdf")
    with fitz.open(path) as doc:
        assert len(doc)==3
        summary=doc[1].get_text(); detail=doc[2].get_text()
        assert "BAIRRO_RESUMO_A" in summary and "BAIRRO_RESUMO_B" in summary
        assert "ATIVIDADE_EXCLUSIVA" in summary and "BAIRRO_DETALHE_C" not in summary
        assert "BAIRRO_DETALHE_C" in detail and "OBSERVACAO_EXCLUSIVA" in detail
        assert "BAIRRO_RESUMO_A" not in detail and "ATIVIDADE_EXCLUSIVA" not in detail
    updated,_=upsert_record(p,resumo(["BAIRRO_RESUMO_D"]),sid,collection="resumos")
    assert updated["fichas"]==p["fichas"]
    assert delete_record(updated,sid,"resumos")["fichas"]==p["fichas"]
    assert delete_record(p,did)["resumos"]==p["resumos"]

def test_legado_sem_perda():
    old={"schema_version":2,"fichas":[{"id":"id-antigo","bairro":"Bairro antigo",
        "resumo":{"status":"Concluído","atividades":["Verificação"],"data_atualizacao":"01/12/2026"},
        "detalhes":{"pressao_media":12,"observacoes":"Informação anterior"}}]}
    p=normalize_project(old)
    assert p["resumos"][0]["id"]==p["fichas"][0]["id"]=="id-antigo"
    assert p["resumos"][0]["resumo"]==old["fichas"][0]["resumo"]
    assert p["fichas"][0]["detalhes"]["pressao_media"]==12
    assert p["fichas"][0]["detalhes"]["observacoes"]=="Informação anterior"
    assert old["schema_version"]==2 and "resumos" not in old
    assert normalize_project(delete_record(p,"id-antigo","resumos"))["resumos"]==[]

def test_mesmo_bairro_e_duplicidades():
    p,_=upsert_record(new_project(),resumo(["A","B"]),collection="resumos")
    p,_=upsert_record(p,detalhe(["A","B"]))
    assert len(p["resumos"])==len(p["fichas"])==1
    with pytest.raises(ValidationError):
        upsert_record(p,resumo(["B","A"]),collection="resumos")
    with pytest.raises(ValidationError):
        upsert_record(p,detalhe(["B","A"]))
    with pytest.raises(ValidationError):
        upsert_record(p,resumo([]),collection="resumos")

def test_pdf_apenas_uma_secao(tmp_path):
    p,_=upsert_record(new_project(),resumo(["BAIRRO_RESUMO_A"]),collection="resumos")
    with fitz.open(generate_pdf(p,tmp_path/"resumo.pdf")) as doc:
        assert "BAIRRO_RESUMO_A" in doc[1].get_text()
        assert "Nenhuma ficha detalhada registrada" in doc[2].get_text()
    p,_=upsert_record(new_project(),detalhe(["BAIRRO_DETALHE_C"]))
    with fitz.open(generate_pdf(p,tmp_path/"detalhe.pdf")) as doc:
        assert "Nenhum acompanhamento registrado" in doc[1].get_text()
        assert "BAIRRO_DETALHE_C" in doc[2].get_text()

def test_schema_incompleto():
    with pytest.raises(ValidationError):
        normalize_project({"schema_version":3,"fichas":[]})
