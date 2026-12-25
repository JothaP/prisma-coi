# Inteligência Operacional Regional — V0.1 experimental

A central do Ambiente de Teste mantém o Farol existente como uma opção independente.
A IOR exige acesso ao módulo de teste e perfil administrativo; as consultas ao cadastro
e à análise de loggers mantêm suas permissões de origem.

- Reclamações: tabela experimental privada `ior_teste_reclamacoes`; aplicar a migração
  `sql/ior_teste_v01.sql` antes de executar em outra instância. O histórico inicial
  é carregado à parte, sem colocar arquivos ou registros no repositório.
- Eventos: importar a exportação XLSX na barra lateral. Apenas os campos operacionais
  mínimos são lidos; não há persistência do arquivo ou gravação de eventos nesta versão.
- Equipamentos: leitura do cadastro compartilhado, sem duplicar ou atualizar cadastros.
- Logger: reuso da análise existente, sob demanda, sem gravar séries temporais na IOR.

Reclamações representam demanda registrada (inclusive O.S. canceladas). Eventos cancelados
não compõem os indicadores de recorrência. A correspondência de áreas usa nomes
normalizados reconhecidos no histórico de bairros; não substitui validação de subáreas
ou vinculação hidráulica. A contagem de O.S. coincidentes exige término real válido
e localidade reconhecida; eventos simultâneos podem compartilhar O.S. A distância
até um ponto de reclamação é geográfica, não de conexão na rede.

A próxima etapa, após validar a interface e decidir o armazenamento privado dos eventos,
é integrar a mesma rotina de importação manual do Farol a uma carga histórica idempotente
por O.S./ID de evento, com controle de pendências e validação. A V0.1 não modifica o Farol,
não sincroniza dados automaticamente e não altera os módulos homologados.

Testes unitários: `python -m unittest discover -s tests -p test_ior_core.py`.
