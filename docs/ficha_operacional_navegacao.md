# Navegação e lista operacional
- Abas nativas com chave de sessão e destino explícito antes do rerun; manter todas renderizadas preserva os dois editores independentes.
- Pesquisa, filtro e paginação copiados para chaves não vinculadas aos widgets e separadas por projeto. Recarregar/fechar mantém a seção ativa.
- Menu lateral padronizado com usuário/perfil, navegação, gestão de projetos e JSON agrupado. Navegação é solicitada e processada após a coleta dos rascunhos: sem mudanças, segue; com mudanças, salvar, descartar ou cancelar. Gravação valida os rascunhos antes de gravar e mantém revisão otimista do backend. A saída não protege encerramento abrupto da aba/navegador.
- Atividades abertas em ordem pendente, em andamento, não informado. Concluídas agrupadas em expander; nenhuma descrição é removida dos dados, edição ou PDF.
