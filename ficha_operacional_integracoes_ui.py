"""Widgets das integrações — separados da edição principal."""
import streamlit as st
from ficha_operacional_territorio import FONTES,listar_equivalencias,salvar_equivalencia,excluir_equivalencia,normalizar_bairro
from ficha_operacional_integracoes import consultar_pressao,consultar_farol,consultar_ativos,mesclar_ativos

def cadastro_equivalencias(catalogo,can,k):
    try: eq=listar_equivalencias()
    except Exception:
        st.warning("Cadastro permanente de equivalências indisponível. As grafias padrão continuam reconhecidas.")
        return []
    with st.expander("Equivalências territoriais"):
        st.caption("Cadastro permanente por fonte. Somente nomes do mesmo território; não associe bairro inteiro a uma subárea.")
        if eq:
            st.dataframe([{"Fonte":FONTES[e["fonte"]],"Bairro":e["bairro"],"Nome alternativo":e["nome_alternativo"]} for e in eq],
                hide_index=True,use_container_width=True)
        if can and catalogo:
            fonte=st.selectbox("Fonte da equivalência",list(FONTES),format_func=lambda f:FONTES[f],key=k+"_fonte")
            bairro=st.selectbox("Bairro principal",catalogo,key=k+"_principal")
            alias=st.text_input("Nome alternativo na fonte",key=k+"_alternativo")
            confirma=st.checkbox("Confirmo que os nomes representam exatamente a mesma área, não uma subárea.",key=k+"_confirma")
            if st.button("Salvar equivalência permanente",key=k+"_gravar",disabled=not alias.strip() or not confirma):
                try:
                    salvar_equivalencia(fonte,bairro,alias)
                    st.success("Equivalência cadastrada.")
                    eq=listar_equivalencias()
                except (ValueError,PermissionError) as e: st.warning(str(e))
                except Exception: st.warning("Não foi possível salvar. Verifique se a equivalência já existe.")
        if can and eq:
            i=st.selectbox("Equivalência a remover",range(len(eq)),format_func=lambda i:FONTES[eq[i]["fonte"]]+" · "+eq[i]["nome_alternativo"]+" → "+eq[i]["bairro"],key=k+"_remover")
            confirma_ex=st.checkbox("Confirmar remoção da equivalência",key=k+"_confirma_ex")
            if st.button("Remover equivalência",key=k+"_excluir",disabled=not confirma_ex):
                try:
                    excluir_equivalencia(eq[i]["fonte"],eq[i]["alternativa_chave"])
                    st.success("Equivalência removida.");eq=listar_equivalencias()
                except Exception:st.warning("Não foi possível remover a equivalência.")
    return eq

def indicadores(bairros,eq,hoje,k,can,automatico=False):
    """Consulta explícita; resultados só alteram os widgets do rascunho."""
    S=st.session_state
    assinatura=(tuple(sorted(normalizar_bairro(b) for b in bairros)),hoje.isoformat(),tuple(sorted((e["fonte"],e["bairro_chave"],e["alternativa_chave"]) for e in eq)))
    anterior=S.get(k+"_integracao_resultado")
    if anterior and anterior[0][0]!=assinatura[0]:
        valores=S.pop(k+"_aplicados",{})
        S.pop(k+"_proposta",None)
        for campo,v in valores.items():
            if S.get(k+campo)==v:S[k+campo]="" if campo=="_per" else None
        S.pop(k+"_integracao_resultado",None)
        st.caption("Indicadores automáticos da seleção anterior foram limpos. Consulte os novos bairros.")
    auto=bool(automatico and can and bairros and S.get(k+"_auto_assinatura")!=assinatura)
    with st.container(border=True):
        st.caption("Módulo 1: últimos 7 dias · Farol: O.S. de hoje")
        atualizar=st.button("Atualizar dados integrados",key=k+"_integrar",disabled=not can or not bairros)
        if atualizar or auto:
            S[k+"_auto_assinatura"]=assinatura
            retorno={}
            with st.spinner("Consultando as bases operacionais..."):
                try:
                    p=consultar_pressao(bairros,eq,hoje)
                    retorno["pressao"]=p
                except PermissionError: retorno["pressao_erro"]="Sem acesso ao Módulo 1."
                except Exception: retorno["pressao_erro"]="Fonte de pressão indisponível; valores anteriores preservados."
                try:
                    f=consultar_farol(bairros,eq,hoje)
                    retorno["farol"]=f
                except PermissionError: retorno["farol_erro"]="Sem acesso ao Módulo 3."
                except Exception: retorno["farol_erro"]="Farol indisponível; valor anterior preservado."
            S[k+"_integracao_resultado"]=(assinatura,retorno)
            proposta=dict(retorno.get("pressao",{}).get("valores") or {})
            if retorno.get("farol",{}).get("aplicavel"):
                proposta["_dia"]=retorno["farol"]["total"]
            S[k+"_proposta"]=(assinatura,proposta)
        ass,proposta=S.get(k+"_proposta",(None,{}))
        if ass==assinatura and proposta and can:
            nomes={"_dia":"Reclamações do dia","_min":"Menor pressão","_med":"Pressão média","_max":"Maior pressão","_per":"Período"}
            dif=[{"Indicador":nomes[c],"Atual":str(S.get(k+c)),"Na base":str(v)} for c,v in proposta.items()
                 if S.get(k+c) not in (None,"",v)]
            aplicar=not dif
            if dif:
                st.dataframe(dif,hide_index=True,width="stretch")
                a,b=st.columns(2)
                aplicar=a.button("Aplicar atualização",key=k+"_aceitar",type="primary")
                if b.button("Manter valores atuais",key=k+"_manter"):
                    S.pop(k+"_proposta",None)
                    st.rerun()
            if aplicar:
                for campo,v in proposta.items():S[k+campo]=v
                S[k+"_aplicados"]=proposta
                S.pop(k+"_proposta",None)
        salvo=S.get(k+"_integracao_resultado")
        if salvo and salvo[0]!=assinatura:
            st.warning("A seleção ou a data mudou. Atualize os indicadores antes de salvar.")
        elif salvo:
            r=salvo[1]
            for fonte in ("pressao","farol"):
                if fonte+"_erro" in r: st.warning(r[fonte+"_erro"])
            if r.get("pressao",{}).get("sem") or r.get("farol",{}).get("cobertura_incerta") or ("farol" in r and not r["farol"]["aplicavel"]):
                st.warning("Cobertura parcial ou não confirmada. Confira os detalhes das fontes.")
            with st.expander("Detalhes das fontes",expanded=False):
                if "pressao" in r:
                    p=r["pressao"]
                    if p["n"]:
                        st.caption(f"Módulo 1: {p['n']} aferição(ões) válidas · {p['valores']['_per']}")
                    else: st.warning("Sem aferições válidas nos últimos sete dias. Valores anteriores não substituídos.")
                    if p["sem"]:st.caption("Sem aferição localizada: "+", ".join(p["sem"]))
                    if p["invalidas"]:st.caption(f"{p['invalidas']} medições inválidas descartadas na janela de Teresina.")
                if "farol" in r:
                    f=r["farol"]
                    st.caption("Farol: última importação "+(f["atualizado"] or "não informada"))
                    if f["aplicavel"]:
                        st.caption(f"{f['total']} O.S. distintas do dia localizadas na base.")
                        if f.get("cobertura_incerta"):
                            st.warning("Quantidade localizada na base; registros incompletos podem afetar a cobertura. Revise o total antes de salvar.")
                    else:
                        st.warning(f"{f['total']} O.S. localizadas (total não confirmado). Valor anterior preservado.")
                        if not f["fresco"]:st.caption("Não há confirmação de importação no dia.")
                        if f["sem"]:st.caption("Bairros não encontrados na base disponível: "+", ".join(f["sem"]))
                        if f.get("cobertura_incerta") and not f["total"]:st.caption("Zero não confirmado: há registros incompletos que podem pertencer à região.")
                    if f.get("sem_id") or f.get("sem_bairro") or f.get("sem_data"):
                        st.caption(f"Qualidade da base de Teresina: {f.get('sem_id',0)} registro(s) do dia sem O.S., "
                            f"{f.get('sem_bairro',0)} sem bairro e {f.get('sem_data',0)} com data inválida. "
                            "Registros não identificáveis foram desconsiderados.")

def seletor_ativos(bairros,eq,k,can,anteriores):
    S=st.session_state
    base_key=k+"_ativos_base"
    versao_key=k+"_ativos_versao"
    if base_key not in S:S[base_key]=anteriores
    if versao_key not in S:S[versao_key]=0
    if bairros and can:
        try:
            result=consultar_ativos(bairros,eq)
            if result["sem"]:st.caption("Sem polígono correspondente: "+", ".join(result["sem"]))
            opcoes=result["ativos"]
            if opcoes:
                st.caption(f"{len(opcoes)} ativo(s) localizado(s) nos polígonos selecionados.")
                # A chave depende dos bairros/opções: não mantém sugestões de outro território.
                import hashlib
                token=hashlib.sha256(repr(opcoes).encode()).hexdigest()[:12]
                sug_key=k+"_ativos_sug_"+token
                def adicionar():
                    escolhidos=S.get(sug_key,[])
                    if escolhidos:
                        anteriores=S.get(k+"_ativos_rascunho",S[base_key])
                        novos=mesclar_ativos(anteriores,escolhidos)
                        if novos!=anteriores:
                            S[base_key]=novos
                            S[versao_key]+=1
                        S[sug_key]=[]
                st.multiselect("Selecionar ativos dos bairros",opcoes,key=sug_key,
                    placeholder="Pesquisar nome ou código da planta",on_change=adicionar)
                st.caption("A seleção inclui diretamente na tabela. Remova pela própria tabela.")
            elif not result["sem"]: st.caption("Nenhum ativo localizado nos polígonos selecionados. Inclusão manual continua disponível.")
            else: st.caption("Não foi possível confirmar os ativos dos bairros sem polígono correspondente. Inclusão manual continua disponível.")
        except Exception:st.warning("Cadastro geográfico de ativos indisponível. Use a inclusão manual.")
    return S[base_key],k+"_assets_"+str(S[versao_key])
