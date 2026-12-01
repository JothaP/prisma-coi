from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from ficha_operacional_economias import agregar_matriculas,totalizar,ler_base,consultar_grupos

def test_uniao_e_normalizacao():
    grupos=agregar_matriculas([("001","São José"),("001"," SAO  JOSE "),("001","Centro"),
        (2.0,"Centro"),("2","Centro"),("003","São José"),(None,"Centro"),("005","")])
    assert totalizar(grupos,["São José"])==(2,())
    assert totalizar(grupos,["Centro"])==(2,())
    assert totalizar(grupos,["Centro","São José"])==(3,())
    assert totalizar(grupos,["Centro","Outro"])==(None,("Outro",))
    assert totalizar(grupos,[])==(None,())

def test_planilha_multiplas_abas(tmp_path):
    from openpyxl import Workbook
    w=Workbook(); a=w.active
    a.append(["BAIRRO","NUM_LIGACAO","END_LIGACAO"])
    a.append(["A","001","não utilizado"]); a.append(["A","002","não utilizado"])
    b=w.create_sheet(); b.append(["NUM_LIGACAO","BAIRRO"])
    b.append(["001","B"]); b.append(["003","B"])
    c=w.create_sheet(); c.append(["sem cadastro"])
    path=tmp_path/"matriculas.xlsx"; w.save(path)
    assert totalizar(ler_base(path),["A","B"])==(3,())

def test_base_real():
    path=Path(__file__).resolve().parents[1]/"dados"/"matriculas.xlsx"
    grupos=ler_base(path)
    bairros={b for grupo in grupos for b in grupo}
    assert len(bairros)>1
    assert sum(grupos.values())>0
    total,_=totalizar(grupos,sorted(bairros))
    assert total==sum(grupos.values())

def test_variantes_cadastrais_e_ambiguidade():
    grupos=agregar_matriculas([("1","AROEIRA"),("2","STA MARIA DA CODIPI"),("3","N. SRA. DAS GRACAS"),
        ("4","JOCKEY"),("5","ITARARE"),("6","POTI VELHO"),("7","ITARARE II")])
    assert totalizar(grupos,["Bairro Aroeiras","Santa Maria da CODIPI","Nossa Senhora das Graças","Jóquei","Poty Velho"])==(5,())
    assert totalizar(grupos,["Itararé II"])==(1,())
    assert totalizar(grupos,["Dirceu Arcoverde II"])==(None,("Dirceu Arcoverde II",))
    r=consultar_grupos(grupos,["Aroeiras","Dirceu Arcoverde II"])
    assert r["total"] is None and r["parcial"]==1
    assert r["ausentes"]==("Dirceu Arcoverde II",)
    r=consultar_grupos(grupos,["Aroeiras","Dirceu Arcoverde II"],{"dirceu arcoverde ii":["itarare ii"]})
    assert r["total"]==2

def test_nomes_reais_conhecidos():
    path=Path(__file__).resolve().parents[1]/"dados"/"matriculas.xlsx"
    grupos=ler_base(path)
    for nome in ["Aroeiras","Santa Maria da CODIPI","Nossa Senhora das Graças","Jóquei","Bairro Buenos Aires","Poty Velho"]:
        total,ausentes=totalizar(grupos,[nome])
        assert total is not None and total>0 and not ausentes
