from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from datetime import date
import pytest
from ficha_operacional_territorio import resolver,validar_equivalencia
from ficha_operacional_integracoes import preparar_pressao,resumir_pressao,preparar_farol,resumir_farol,consultar_ativos,indexar_ativos,mesclar_ativos,_poligonos
from ficha_operacional_economias import consultar_grupos

def test_equivalencias():
    e=validar_equivalencia("pressao","Bairro X","Vila Antiga",["Bairro X","Itararé"])
    assert resolver(["Bairro X"],["vila antiga"],"pressao",[e])=={"Bairro X":["vila antiga"]}
    assert resolver(["Bairro X"],["vila antiga"],"farol",[e])=={"Bairro X":[]}
    assert resolver(["Santa Maria da Codipi"],["STA MARIA DA CODIPI"],"farol")=={"Santa Maria da Codipi":["STA MARIA DA CODIPI"]}
    with pytest.raises(ValueError):validar_equivalencia("matriculas","Itararé II","Itararé",["Itararé II","Itararé"])
    with pytest.raises(ValueError):validar_equivalencia("matriculas","Itararé II","Itararé",["Itararé II"])
    assert consultar_grupos({("vila antiga",):3},["Bairro X"],equivalencias=[{**e,"fonte":"matriculas"}])["total"]==3

def test_pressao():
    h=["ID","Data","Municipio","Bairro","Pressao_MCA"]
    hoje=date(2026,12,4)
    rows=[h,["a","28/11/2026","TERESINA","AROEIRA","0"],
        ["b","04/12/2026","Teresina","Primavera","10,5"],
        ["c","27/11/2026","TERESINA","AROEIRA","100"],["d","04/12/2026","Teresina","AROEIRA",""],
        ["e","04/12/2026","Timon","Primavera","90"]]
    grupos,invalidas=preparar_pressao(rows,[[h,rows[1],["f","01/12/2026","TERESINA","AROEIRA","4,5"]]],hoje)
    r=resumir_pressao(grupos,["Aroeiras","Primavera"])
    assert r["n"]==3 and r["valores"]["_med"]==5.0 and r["valores"]["_min"]==0.0 and r["valores"]["_max"]==10.5
    assert r["valores"]["_per"]=="28/11/2026 a 04/12/2026" and invalidas==1
    assert resumir_pressao(grupos,["Itararé"])["valores"] is None

def test_farol():
    h=["Nº da O.S","Cidade","Bairro","Dt. Emissão"]
    hoje=date(2026,12,4)
    rows=[h,["1","Teresina","AROEIRA","04/12/2026"],["1","Teresina","Primavera","04/12/2026"],
        ["2","Teresina","Primavera","03/12/2026"],["3","Timon","Primavera","04/12/2026"]]
    meta=[["BASE","ATUALIZADO_EM"],["PONTOS","04/12/2026 08:00:00"]]
    base=preparar_farol(rows,meta,hoje)
    assert resumir_farol(base,["Aroeiras","Primavera"])["total"]==1
    assert resumir_farol(base,["Aroeiras","Primavera"])["aplicavel"]
    assert not resumir_farol(base,["Itararé"])["aplicavel"]
    assert not resumir_farol(preparar_farol(rows,[],hoje),["Primavera"])["aplicavel"]

def test_ativos():
    from shapely.geometry import box
    linhas=[{"MUNICIPIO":"TERESINA","IDENTIFICACAO_ATIVO":"PL-THE-PCO0004","NOME_POCO":"THE-148","LATITUDE":"-5","LONGITUDE":"-42"}]
    idx=indexar_ativos([("a",box(-43,-6,-41,-4)),("b",box(-40,-6,-39,-4))],linhas)
    assert len(idx["a"])==1 and not idx["b"]
    antigos=[{"ativo":"PL-THE-PCO0004","verificado":"Sim","data_verificacao":"01/12/2026"}]
    assert mesclar_ativos(antigos,idx["a"])==antigos

def test_base_geografica_real():
    root=Path(__file__).resolve().parents[1]
    import csv
    geo=_poligonos(root/"geodados/municipios/NM_MUN_Teresina.gpkg")
    with (root/"dados/pocos.csv").open(encoding="utf-8-sig") as f:
        idx=indexar_ativos(geo,csv.DictReader(f))
    assert len(idx)>10 and sum(map(len,idx.values()))>0
