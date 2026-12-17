# Grupos de acompanhamento e emissão seletiva

- Resumo Geral: três seções nativas com estado de sessão (pendentes e em andamento abertas, concluídos fechada), busca global, paginação separada; sem status só quando existente. As atividades concluídas continuam consultáveis em um popover compacto, evitando expansores aninhados.
- Histórico: somente três abas principais. A opção Consultar versões anteriores dentro do Relatório PDF carrega as revisões sob demanda; consulta individual e reexportação histórica integral preservadas.
- Emissão atual: seleção independente de IDs de resumo e ficha, filtro de status, todos/não concluídos/limpar; sugestão de fichas por interseção exata dos bairros selecionados no resumo, sem inferir subárea. Seleção inicial completa. Fichas multi-bairro sempre integrais. A cópia temporária recalcula KPIs/paginação no gerador existente. A prévia é identificada por hash do conteúdo efetivo, revisão e data; não há escrita no banco. Seleção vazia bloqueia a emissão.
- Gestão de projetos, modelo JSON, histórico persistido, integração e gerador PDF não alterados.
