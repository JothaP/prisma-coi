"""Interface e persistência exclusivas do Ambiente de Teste."""
from datetime import datetime
from math import cos, radians, hypot
from zoneinfo import ZoneInfo
from copy import deepcopy
import streamlit as st
from auth import pode_executar_acao, tem_acesso_modulo
from prisma_backend import ErroPRISMA, _tabela
from lab_farol_nucleo import STATUS, atualizar, identidade, revisar, salvar, situacao

TABELA = "lab_farol_ocorrencias"
REGIONAIS = ["Semiárido Norte", "Semiárido Sul", "Cerrado", "Litoral", "Meio Norte", "Teresina", "Timon"]
UNIDADES = ["Águas do Piauí", "Águas de Teresina", "Águas de Timon"]


def agora():
    return datetime.now(ZoneInfo("America/Fortaleza")).strftime("%d/%m/%Y %H:%M")


def autor():
    return str(st.session_state.get("usuario_logado") or st.session_state["prisma_usuario_id"])


def editar():
    return tem_acesso_modulo("teste") and pode_executar_acao("3", "editar")


def montar_grupos(concentracoes, pontos):
    grupos = {}
    if concentracoes.empty:
        return grupos
    blocos = {k: v for k, v in pontos.groupby("_grupo")}
    for _, c in concentracoes.iterrows():
        bloco = blocos[c["GRUPO"]]
        cidades = sorted(set(str(x).strip().upper() for x in bloco["Cidade"]))
        ordens = sorted({identidade(r["Cidade"], r["Nº da O.S"]) for _, r in bloco.iterrows()} - {""})
        locais = {identidade(r["Cidade"],r["Nº da O.S"]):
                  (float(r["_lat"]),float(r["_lon"]),str(r["Bairro"]),str(r.get("Dt. Emissão","")))
                  for _,r in bloco.iterrows()}
        grupos[c["ID_CONCENTRACAO"]] = dict(os=ordens, municipio=", ".join(cidades), locais=locais,
            seguro=len(cidades)==1 and bool(cidades[0]) and len(ordens)==len(bloco),
            bairros=c["BAIRROS"], latitude=float(c["LATITUDE"]), longitude=float(c["LONGITUDE"]))
    return grupos


def evidencias(grupo, fichas, ids, livres):
    for ordem in livres:
        y,x,bairro,hora = grupo["locais"][ordem]
        linha = {"O.S.":ordem, "Bairro":bairro, "Emissão":hora}
        eventos = {k for k, numeros in grupo.get("evento_os",{}).items() if ordem.split(" · ")[-1] in numeros}
        for i in ids:
            f = fichas[i]
            metros = 111195*hypot(y-f["latitude"],(x-f["longitude"])*cos(radians(y)))
            texto = f"{metros:.0f} m"
            if bairro.strip().upper() in f["bairros"].upper().split(", "):
                texto += " · mesmo bairro"
            if eventos.intersection(f.get("eventos",[])):
                texto += " · evento em comum"
            linha[f"Ficha {f['numero']:03}"] = texto
        yield linha


class Painel:
    def __init__(self, dia, grupos, simulacao=False):
        self.dia = dia.isoformat()
        self.grupos = grupos
        self.sessao = f"lab24_replay_{self.dia}_{st.session_state.get('prisma_usuario_id')}" if simulacao else None
        if not tem_acesso_modulo("teste") or not tem_acesso_modulo("3"):
            st.stop()
        if simulacao:
            linha = st.session_state.get(self.sessao, {})
        else:
            linhas = _tabela(TABELA, params={"dia":"eq."+self.dia, "select":"revisao,fichas"})
            linha = linhas[0] if linhas else {}
        self.rev = linha.get("revisao", 0)
        self.fichas = linha.get("fichas", {})
        if self.fichas and editar():
            novas = atualizar(self.fichas, grupos, agora())
            if novas != self.fichas:
                self.gravar(novas)
        self.contextos = {i: codigo for codigo,g in grupos.items() for i in self.estado(codigo)[0]}
        tag = (self.dia, self.sessao, self.rev, tuple((k,tuple(v["os"])) for k,v in grupos.items()))
        if st.session_state.get("lab24_relat") != tag:
            st.session_state["lab24_relat"] = tag
            for chave in list(st.session_state):
                if chave.startswith(("lab24_farol_pdf_", "lab24_farol_os_relatorio_")):
                    st.session_state.pop(chave, None)

    def gravar(self, fichas):
        if not editar():
            raise ValueError("Sem permissão para editar as ocorrências de teste.")
        dados = {"revisao":self.rev+1, "fichas":fichas}
        if self.sessao:
            if st.session_state.get(self.sessao, {}).get("revisao",0) != self.rev:
                raise ValueError("Simulação modificada. Atualize a tela.")
            st.session_state[self.sessao] = deepcopy(dados)
        else:
            filtros = {"select":"revisao"}
            if self.rev:
                filtros.update(dia="eq."+self.dia, revisao=f"eq.{self.rev}")
            else:
                dados["dia"] = self.dia
            resposta = _tabela(TABELA, method="PATCH" if self.rev else "POST", params=filtros,
                               payload=dados, prefer="return=representation")
            if not resposta:
                raise ValueError("Outra sessão atualizou as fichas. Recarregue antes de continuar.")
        self.rev += 1
        self.fichas = fichas

    def confirmar(self, func, *args):
        try:
            self.gravar(func(self.fichas, *args))
        except (ErroPRISMA, ValueError) as erro:
            st.error(str(erro) if isinstance(erro, ValueError) else "Falha ao salvar ou edição simultânea. Confira a lista antes de tentar novamente.")
            return
        st.session_state["lab24_sucesso"] = "Alteração salva na simulação." if self.sessao else "Alteração salva no Ambiente de Teste."
        st.rerun()

    def estado(self, codigo):
        return situacao(self.fichas, self.grupos[codigo])

    def titulo(self, i):
        f = self.fichas[i]
        return f"{f['numero']:03} · {f['titulo']}"

    def resumo(self, codigo):
        ids, livres = self.estado(codigo)
        if not ids:
            return "Sem direcionamento"
        if len(ids)>1:
            return f"{len(ids)} ocorrências · {len(livres)} O.S. a avaliar"
        f = self.fichas[ids[0]]
        aviso = " · Novas reclamações após conclusão" if livres and f["status"]==STATUS[-1] else (" · Revisar vínculo" if livres else "")
        return f"Ficha {f['numero']:03} · {f['status']}{aviso}"

    def botao(self, i, local):
        f = self.fichas[i]
        n = len(f["os"])
        detalhe = f"{n} O.S. (+{n-len(f['origem'])})"
        if f.get("incorporada"):
            detalhe += " · Consolidada em " + self.titulo(f["incorporada"])
        if st.button(f"{self.titulo(i)}  |  {f['status']}  ·  {detalhe}",
                     key=f"lab24_{local}_{i}", width="stretch", icon=":material/assignment:"):
            ficha(self, self.contextos.get(i), i)

    def cartao(self, codigo):
        ids, livres = self.estado(codigo)
        if len(ids)>1:
            st.info("A concentração reúne fichas independentes. Confira a causa antes de consolidar.")
        for i in ids:
            self.botao(i,codigo)
        if not self.grupos[codigo]["seguro"]:
            st.warning("Confira municípios e números de O.S. A incorporação automática está suspensa.")
        if livres and ids:
            st.warning(f"{len(livres)} nova(s) O.S. sem atribuição. Abra uma ficha para incorporar ou inicie outra.")
            st.caption("Distância aproximada até o centro original de cada ficha. A proximidade e os eventos em comum ajudam na avaliação da causa.")
            st.dataframe(list(evidencias(self.grupos[codigo],self.fichas,ids,livres)),hide_index=True,width="stretch")
        if not editar():
            return
        if livres and st.button("Iniciar acompanhamento" if not ids else "Nova ocorrência com O.S. disponíveis",
                                 key="lab24_nova_"+codigo):
            ficha(self,codigo,None)
        if ids and livres and st.button("Manter fichas como estão",key="lab24_ignorar_"+codigo):
            decisao(self,codigo,False)
        if len(ids)>1 and st.button("Consolidar ocorrências", key="lab24_juntar_"+codigo):
            decisao(self,codigo,True)

    def lista(self):
        st.subheader("Acompanhamentos")
        st.caption("Fichas de teste do dia selecionado. As quantidades entre parênteses indicam o acréscimo desde a criação.")
        atuais = [f for f in self.fichas.values() if not f.get("incorporada")]
        for col, status in zip(st.columns(3), STATUS):
            col.metric(status, sum(f["status"]==status for f in atuais))
        a,b = st.columns([2,1])
        busca = a.text_input("Buscar por título, município, bairro ou O.S.").strip().casefold()
        filtro = b.selectbox("Situação", ["Todas",*STATUS,"Consolidadas"])
        for codigo in self.grupos:
            ids, livres = self.estado(codigo)
            if ids and (livres or len(ids)>1):
                with st.expander(codigo+" · "+self.resumo(codigo), expanded=bool(livres)):
                    self.cartao(codigo)
        total = 0
        for i,f in sorted(self.fichas.items(), key=lambda par: par[1]["numero"]):
            estado = "Consolidadas" if f.get("incorporada") else f["status"]
            if filtro not in ("Todas",estado) or busca not in " ".join([self.titulo(i),f["municipio"],f["bairros"],*f["os"]]).casefold():
                continue
            self.botao(i,"lista")
            total += 1
        if not total:
            st.info("Nenhuma ficha encontrada. Inicie um acompanhamento em Concentrações.")


@st.dialog("Revisar vínculos")
def decisao(painel,codigo,consolidar):
    ids, livres = painel.estado(codigo)
    if consolidar:
        st.warning("As demais fichas serão arquivadas com seus históricos. A principal receberá as O.S. vinculadas. As novas ainda sem atribuição ficarão para revisão.")
        for i in ids:
            st.text(painel.titulo(i))
        opcoes = [i for i in ids if painel.fichas[i]["status"]!=STATUS[-1]]
        if not opcoes:
            st.info("Reabra uma ficha para usá-la como principal.")
            return
        principal = st.selectbox("Ficha principal", opcoes, format_func=painel.titulo)
    else:
        principal = ids[0]
        st.write("Estas O.S. continuarão no mapa e ficarão sem vínculo. A decisão entrará no histórico de "+painel.titulo(principal))
        st.text("\n".join(livres))
    if st.button("Confirmar consolidação" if consolidar else "Confirmar sem vínculo", type="primary"):
        painel.confirmar(revisar,painel.grupos[codigo],principal,autor(),agora(),consolidar)


@st.dialog("Ocorrência operacional · Teste", width="large")
def ficha(painel,codigo,i):
    f = painel.fichas.get(i,{})
    g = painel.grupos.get(codigo,{})
    livres = painel.estado(codigo)[1] if codigo else []
    leitura = not editar() or bool(f.get("incorporada"))
    if i:
        st.subheader(painel.titulo(i))
        st.caption(f"Criada por {f['criado_por']} em {f['criado_em']} · {f['municipio']} · {f['bairros']}")
        n = len(f["os"])
        for col, rotulo, valor in zip(st.columns(3), ["Na identificação","Vinculadas","Incorporadas"],[len(f["origem"]),n,n-len(f["origem"])]):
            col.metric(rotulo,valor)
        with st.expander("O.S. e localização de origem"):
            st.text(f"{f['latitude']:.6f}, {f['longitude']:.6f}")
            st.text("Originais\n"+"\n".join(f["origem"]))
            st.text("Incorporadas\n"+"\n".join(sorted(set(f["os"])-set(f["origem"]))))
        with st.expander("Histórico de movimentações"):
            for mov in reversed(f["historico"]):
                st.text(f"{mov['quando']} · {mov['autor']} · {mov['acao']}")
                if mov.get("nota"):
                    st.text(mov["nota"])
                if mov.get("ordens"):
                    st.text(", ".join(mov["ordens"]))
                if mov.get("campos"):
                    st.caption(mov["campos"]["status"]+" · "+mov["campos"]["descricao"]+" · "+mov["campos"]["direcionamento"])
    if g:
        st.caption(f"{codigo} · {g['bairros']} · {len(g['os'])} O.S. na concentração")
    with st.form("lab24_ficha_"+(i or codigo)+"_"+str(painel.rev)):
        novas = []
        if livres and not leitura:
            novas = st.multiselect("O.S. para vincular", livres, default=[] if i else livres,
                                   help="As O.S. que você deixar de fora continuarão disponíveis para avaliação.")
        campos = {}
        campos["titulo"] = st.text_input("Título", f.get("titulo",g.get("bairros") or g.get("municipio","")), disabled=leitura)
        u,r,s = st.columns(3)
        indice = {"THE":1,"TIM":2}.get(str(codigo).split()[0],0)
        campos["unidade"] = u.selectbox("Unidade",UNIDADES,index=UNIDADES.index(f.get("unidade",UNIDADES[indice])),disabled=leitura)
        reg = f.get("regional", {1:"Teresina",2:"Timon"}.get(indice,"Cerrado"))
        campos["regional"] = r.selectbox("Regional",REGIONAIS,index=REGIONAIS.index(reg),disabled=leitura)
        campos["status"] = s.selectbox("Status",STATUS,index=STATUS.index(f.get("status",STATUS[0])),disabled=leitura)
        if f.get("status")==STATUS[-1]:
            st.caption("Para reabrir, selecione Pendente ou Em Andamento e salve.")
        campos["descricao"] = st.text_area("Descrição / Observação",f.get("descricao",""),disabled=leitura)
        campos["direcionamento"] = st.text_area("Direcionamento",f.get("direcionamento",""),disabled=leitura)
        for col,(k,rotulo) in zip(st.columns(5),[("causa_identificada","Causa identificada"),("arcgis","ArcGIS"),("sia","SIA"),("loggers","Loggers"),("retorno_operacao","Retorno operacional")]):
            campos[k] = "Sim" if col.checkbox(rotulo,value=f.get(k)=="Sim",disabled=leitura) else "Não"
        nota = st.text_input("Nova movimentação (opcional)",disabled=leitura)
        if st.form_submit_button("Salvar ocorrência",type="primary",disabled=leitura):
            painel.confirmar(salvar,g,i,campos,novas,autor(),agora(),nota)
