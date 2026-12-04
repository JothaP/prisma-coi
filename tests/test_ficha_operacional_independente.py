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

def test_competencia_automatica(tmp_path):
    from datetime import date
    p=new_project()
    p["competencia"]="01/2024"
    p["data_relatorio"]="15/01/2024"
    with fitz.open(generate_pdf(p,tmp_path/"emissao.pdf",emissao=date(2026,12,1))) as doc:
        assert "01/12/2026" in doc[0].get_text()
        assert "15/01/2024" in doc[1].get_text()
    assert p["competencia"]=="01/2024"

def test_historico_registro_apenas_mudancas():
    from ficha_operacional_core import historico_registro, formatar_instante
    p,sid=upsert_record(new_project(),resumo(["A"],data_atualizacao="01/12/2026"),collection="resumos")
    q,did=upsert_record(p,detalhe(["B"]))
    r,_=upsert_record(q,resumo(["A"],status="Concluído",data_atualizacao="02/12/2026"),sid,collection="resumos")
    t=delete_record(r,sid,"resumos")
    snaps=[{"revisao":i,"dados":v,"registrado_em":"2026-12-01T13:00:00+00:00"} for i,v in enumerate([p,q,r,t],1)]
    events=historico_registro(snaps,sid,"resumos")
    assert [e["revisao"] for e in events]==[4,3,1]
    assert events[0]["acao"]=="Exclusão"
    assert set(events[1]["campos"])=={"status","data_atualizacao"}
    assert events[1]["data_atualizacao"]=="02/12/2026"
    assert [e["revisao"] for e in historico_registro(snaps,did,"fichas")]==[2]
    assert formatar_instante(snaps[0]["registrado_em"])=="01/12/2026 10:00:00"

def test_data_calendario_sem_inventar_valores():
    from datetime import date
    from ficha_operacional_core import date_value, normalize_asset
    assert date_value(date(2026,12,1),"Data")=="01/12/2026"
    assert date_value(None,"Data")==""
    assert normalize_asset({"ativo":"A","verificado":"Não","data_verificacao":""})["data_verificacao"]==""

def test_logo_institucional_exclusiva_da_capa(tmp_path):
    from reportlab.lib.utils import ImageReader
    logo=Path(__file__).resolve().parents[1]/"assets"/"logos"/"logo_aguas_de_teresina.png"
    iw,ih=ImageReader(str(logo)).getSize()
    p,_=upsert_record(new_project(),resumo(["A"]),collection="resumos")
    p,_=upsert_record(p,detalhe(["B"]))
    with fitz.open(generate_pdf(p,tmp_path/"logo_capa.pdf")) as doc:
        assert len(doc)>=3
        # PyMuPDF também pode apresentar o gradiente rasterizado como imagem.
        # Identifica a logo pelas dimensões reais do PNG, não pelo total de imagens.
        def logos(page):
            return [im for im in page.get_image_info() if (im["width"],im["height"])==(iw,ih)]
        images=logos(doc[0])
        assert len(images)==1
        rect=fitz.Rect(images[0]["bbox"])
        assert rect.x0>=58 and rect.x1<=212
        assert rect.y0>=doc[0].rect.height-99
        assert rect.y1<=doc[0].rect.height-30
        assert abs(rect.width/rect.height-iw/ih)<0.01
        assert all(not logos(page) for page in doc[1:])
        # Renderização de todas as páginas para detectar falhas no PDF.
        for page in doc:
            assert page.get_pixmap().width>0


def test_status_individual_preserva_pdf_e_legado(tmp_path):
    from ficha_operacional_core import atividades_edicao,sugerir_status_atividades,historico_registro
    from datetime import date
    p,sid=upsert_record(new_project(),resumo(["A"],atividades=["Mapeamento","Validar ativo"]),collection="resumos")
    old=find_record(p,sid,"resumos")
    itens=atividades_edicao(old)
    assert all(x["status"]=="Não informado" and not x["data_atualizacao"] for x in itens)
    assert itens==atividades_edicao(old)
    itens[0]["status"]="Concluído";itens[1]["status"]="Pendente"
    assert sugerir_status_atividades(itens)=="Em andamento"
    r={**old,"resumo":{**old["resumo"],"atividades_detalhes":itens}}
    q,_=upsert_record(p,r,sid,collection="resumos")
    assert normalize_project(q)==q and q["fichas"]==p["fichas"]
    h=historico_registro([{"revisao":1,"dados":p},{"revisao":2,"dados":q}],sid,"resumos")
    assert h[0]["campos"]==["atividades_detalhes"]
    # Metadados mudam somente os marcadores da página de resumo.
    with fitz.open(generate_pdf(p,tmp_path/"antes.pdf",emissao=date(2026,12,4))) as a, fitz.open(generate_pdf(q,tmp_path/"depois.pdf",emissao=date(2026,12,4))) as b:
        assert len(a)==len(b)
        for i,(pa,pb) in enumerate(zip(a,b)):
            assert pa.get_text()==pb.get_text()
            if i==1:
                assert pa.get_pixmap().samples!=pb.get_pixmap().samples
                assert "Não informado" in pb.get_text()
            else:
                assert pa.get_pixmap().samples==pb.get_pixmap().samples


def test_pdf_marcadores_e_paginacao_extensa(tmp_path):
    from datetime import date
    from ficha_operacional_core import atividades_edicao,linhas_atividades_pdf,PW,LEAD,BOTTOM,STATUS_COLORS
    p=new_project()
    descricoes=["ATIVIDADE_%03d "%i+("verificação operacional detalhada "*8) for i in range(65)]
    p,sid=upsert_record(p,resumo(["AREA_EXTENSA"],atividades=descricoes),collection="resumos")
    r=find_record(p,sid,"resumos"); itens=atividades_edicao(r)
    for i,item in enumerate(itens):item["status"]=["Pendente","Em andamento","Concluído","Não informado"][i%4]
    p,_=upsert_record(p,{**r,"resumo":{**r["resumo"],"atividades_detalhes":itens}},sid,collection="resumos")
    linhas,marcas=linhas_atividades_pdf(find_record(p,sid,"resumos"),PW*.5)
    assert len(marcas)==65 and len(linhas)>65
    assert list(marcas.values())==[a["status"] for a in itens]
    ativos=[{"ativo":"ATIVO_%03d"%i+" descrição extensa "*8,"verificado":"Sim" if i%2==0 else "Não","data_verificacao":"04/12/2026" if i%2==0 else ""} for i in range(32)]
    p,_=upsert_record(p,detalhe(["AREA_DETALHADA"],ativos=ativos,pressao_minima=0,pressao_media=5,pressao_maxima=12,periodo_afericoes="28/11/2026 a 04/12/2026",observacoes="OBS_LONGA "+"registro operacional "*500))
    with fitz.open(generate_pdf(p,tmp_path/"extenso.pdf",emissao=date(2026,12,4))) as doc:
        assert len(doc)>5
        resumo_paginas=[pg for pg in doc if "RESUMO GERAL" in pg.get_text()]
        assert len(resumo_paginas)>1
        all_text="\n".join(pg.get_text() for pg in doc)
        for i in range(65):assert all_text.count("ATIVIDADE_%03d"%i)==1
        for i in range(32):assert all_text.count("ATIVO_%03d"%i)==1
        for pg in resumo_paginas:assert "Não informado" in pg.get_text()
        for pg in doc:
            assert pg.get_pixmap().width>0
            for x0,y0,x1,y1,*_ in pg.get_text("words"):
                assert 0<=x0<x1<=pg.rect.width+.1
                assert 0<=y0<y1<=pg.rect.height+.1

def test_pdf_nao_divide_acompanhamento_curto(tmp_path):
    from ficha_operacional_core import atividades_edicao
    p=new_project()
    # Vários acompanhamentos de tamanho intermediário exercitam a quebra.
    for i in range(12):
        p,_=upsert_record(p,resumo(["REGIAO_%02d"%i],atividades=["TAREFA_%02d_%02d"%(i,j) for j in range(9)]),collection="resumos")
    with fitz.open(generate_pdf(p,tmp_path/"curtos.pdf")) as doc:
        for i in range(12):
            paginas=[pg for pg in doc if "REGIAO_%02d"%i in pg.get_text()]
            assert len(paginas)==1
            assert all("TAREFA_%02d_%02d"%(i,j) in paginas[0].get_text() for j in range(9))
