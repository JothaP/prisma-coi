# Módulo 4.4 — Análise de Logger

## Estrutura

- **Monitor de Variação:** compara duas exportações em horários diferentes,
  vinculando medições pelo **Galaxia ID**.
- **Análise de Comportamento:** analisa um histórico individual para
  verificar se a **última medição do arquivo** é habitual para aquele
  horário e se houve movimento recente importante.

O acesso fica em **Ferramentas Operacionais > Análise de Logger**;
as modalidades são abas dentro de uma página Streamlit, incluindo a Análise de Faixa Operacional.

## Monitor de Variação — vários arquivos durante o dia

1. Selecione um ou vários XLSX/XLS/CSV no **único campo de upload**.
2. Clique **Adicionar bases ao monitoramento**.
3. Mais tarde, selecione novos arquivos no mesmo campo e adicione-os.
   As leituras anteriores continuam disponíveis **nesta sessão**.
4. A ferramenta cruza o **Galaxia ID + horário efetivo da medição**,
   removendo repetições exatas do mesmo logger no mesmo horário.
5. O painel calcula a variação entre as duas últimas medições cronológicas
   distintas por logger e mantém **todos os horários válidos** no gráfico
   individual, com pressão mínima, máxima, média e variação do período.
6. **Limpar monitoramento** reinicia a série, o contador de arquivos e
   os resultados da sessão.
7. O resultado pode ser exportado em CSV; filtros por regional, cidade,
   status, instalação, tipo de ponto e tendência são preservados.

**Importante:** um arquivo novo não significa uma leitura mais recente.
O programa usa **Data da última medição** de cada logger para ordenar
os pontos. Com um único horário, timestamp repetido ou pressão ausente,
o logger fica **Não comparável**, em vez de "Estável". Uma leitura mais
recente inválida não é substituída por uma leitura mais antiga. Para
gráficos, somente os pontos com data e pressão válidas são exibidos.

Um arquivo XLSX cujos metadados não possam ser interpretados pelo leitor
normal do Excel (erro como `invalid literal for int() with base 10:
'Infinity'`) recebe uma segunda tentativa usando as células XML
originais. Esse modo não interpreta fórmulas sem resultados calculados
nem realiza conversão de unidade. Se a recuperação falhar, o erro é
exibido para o arquivo específico e os demais arquivos válidos podem
ser adicionados sem descartá-los.

O tipo de ponto Ativo/Residência é estimado pelo nome/endereço, conforme
a heurística original; não constitui cadastro confirmado.

O mapeamento de 243 localidades e respectivas regionais, bases e zonas
foi preservado do Colab. Para municípios não mapeados, a
regional/base/zona pode vir da exportação.

## Análise de Comportamento — vários históricos, um seletor

A Análise de Comportamento possui **uma única modalidade de consulta**:

1. Selecione **um ou vários arquivos XLSX/XLS/CSV** no campo de upload.
   Um mesmo arquivo pode conter históricos de vários Galaxia ID.
2. A ferramenta organiza os arquivos por Galaxia ID, sem calcular
   antecipadamente todos os diagnósticos.
3. Escolha o equipamento no seletor **Selecione o logger para analisar
   (Galaxia ID)**. É possível localizar o ID digitando parte do nome.
4. O gráfico, a classificação histórica, a prioridade investigativa,
   os indicadores e a exportação TXT pertencem **somente ao equipamento
   selecionado**. Ao trocar a seleção, o diagnóstico é atualizado.
5. Se dois arquivos contêm medições do **mesmo Galaxia ID**, suas
   séries são combinadas e as datas repetidas são tratadas pelo
   analisador existente. IDs diferentes nunca são misturados.

Não há mais abas ou opções separadas **Individual / Em lote** nem painel
de resultados consolidados. A importação múltipla serve para evitar
que o operador tenha de reenviar o histórico ao alternar entre loggers.

Um arquivo sem Galaxia ID é rotulado como **Arquivo: nome** e permanece
isolado; o nome de arquivo não é considerado um ID verdadeiro. Se vários
arquivos sem ID tiverem o mesmo nome, cada um recebe opção própria no
seletor. Arquivos inválidos são indicados individualmente, sem bloquear
os demais. Limites técnicos do catálogo: **até 100 arquivos e 150
históricos** por upload.

Os arquivos são mantidos apenas no cache temporário do Streamlit durante
a sessão. O histórico selecionado não é enviado ao Supabase.


## Análise de Faixa Operacional — apoio à análise de alarmes

A ferramenta fornece informações históricas para que o analista avalie os
parâmetros de alarme de cada logger. **Não define limites críticos, não
configura alarmes e não dispara notificações automaticamente.**

- **Pressão mínima padrão:** percentil 5 (P05) do histórico válido.
- **Pressão média padrão:** média aritmética das medições válidas.
- **Pressão máxima padrão:** percentil 95 (P95) do histórico válido.
- **Frequência das quedas:** quantidade de episódios iniciados abaixo do P05,
  total e percentual de medições abaixo desse limite.
- **Perda total:** somente uma leitura exatamente igual a **0,00 mca** conta
  como perda total. Leituras positivas próximas de zero, como 0,1 ou 0,5 mca,
  não recebem essa classificação.
- **Trajetória com perda total:** começa na primeira medição abaixo do P05 e
  termina na primeira leitura de 0,00 mca, inclusive. Calcula-se a média das
  leituras dessa trajetória. Cada episódio tem o mesmo peso no cálculo da
  Pressão de Referência Crítica, que é a média das médias individuais.
- **Pressão de Referência Crítica:** quando o P05 é maior que 0,00 mca e existe
  pelo menos uma trajetória observável até zero, apresenta a média das
  trajetórias que terminaram em perda total. Episódios de recuperação cuja
  menor pressão seja igual ou inferior à referência permanecem na tabela e
  nas contagens, mas não entram nos indicadores temporais.
- **Logger com P05 igual a 0,00 mca:** a referência crítica não é calculada
  nem apresentada como valor para esse equipamento.
- **Progressão por patamar:** para cada pressão inteira, conta quantos
  episódios atingiram o patamar, quantos terminaram em 0,00 mca, quantos
  recuperaram antes de zero e quantos ficaram inconclusivos. A porcentagem
  usa somente os desfechos conhecidos.
- **Recuperação:** episódio termina quando uma medição alcança ou supera a
  média padrão. Assim, o tempo mede a volta ao patamar médio, e não apenas
  a volta ao mínimo.
- **Distribuição temporal:** média, mediana, percentil 90 e maior tempo de
  recuperação, calculados somente com episódios recuperados elegíveis e
  apresentados quando houver pelo menos três episódios.
- **Episódios inconclusivos:** uma lacuna superior a 30 minutos interrompe a
  observação. Não há interpolação nem extrapolação.

A tabela por episódio e os dados por patamar podem ser exportados para
conferência do analista. A ferramenta fornece subsídios históricos; a definição
dos parâmetros efetivos de alarme permanece sob responsabilidade do analista.

### Dimensões independentes

1. **Comportamento histórico:** `Dentro do padrão`, `Abaixo do padrão`,
   `Acima do padrão`, `Atípico dentro da faixa` ou
   `Referência insuficiente`. Acima do padrão não é alerta automático
   de falta de água. A referência usa somente dias anteriores e
   horários ±30 min da última leitura.
2. **Tendência recente:** variação líquida e amplitude entre os valores
   disponíveis na janela final de 90 minutos, com alerta para lacunas
   superiores a 30 minutos. A ausência de queda recente **não descarta**
   uma condição historicamente reduzida ou prolongada.
3. **Prioridade de investigação:** combinação de anomalia de pressão
   versus histórico, persistência próxima de zero e, opcionalmente,
   um limite mínimo operacional fornecido pelo operador. Não equivale
   a ocorrência de FA confirmada, diagnóstico de causa ou laudo hidráulico.

### Referência e parâmetros

Preserva a regra estatística original de comparação:
- Janela **±30 minutos** ao horário da última medição;
- **≥5 dias anteriores e ≥25 medições**;
- Quantis 5% e 95%, tolerância `max(0,8; 7% da amplitude)`;
- Ao menos 10% das medições de referência próximas à leitura;
- A média global do histórico não é utilizada para definir direção.
  Exibe-se a **mediana do horário**, a faixa de referência e o
  desvio da leitura final em relação à mediana.

Uma leitura pode estar **dentro da faixa dos quantis** e ainda ser pouco
frequente, caso menos de 10% dos registros estejam próximos dela. Nessa
situação, indica `Atípico dentro da faixa`, em vez de classificá-la
incorretamente como acima ou abaixo dos limites.

### Persistência, recuperação e lacunas

- Um patamar persistente abaixo da faixa daquele horário exige
  **pelo menos três medições** e **15 min**, sem lacunas superiores a
  **30 min**, dentro dos 90 minutos que precedem a leitura final.
  Esse indicador é **local à janela recente**: não prova uma
  interrupção de várias horas com os dados disponíveis.
- Pressão próxima de zero é definida para fins de **triagem** como
  `≤0,5 mca`. Uma ocorrência prolongada pode ser marcada como
  `Alta prioridade`, mas requer confirmação operacional e
  verificação da integridade do sensor.
- A detecção de recuperação busca valores próximos de zero nas
  últimas **12 horas**, seguidos de pelo menos duas leituras
  com valor `≥5 mca`, com a última atingindo a faixa de
  referência quando esta existir. É **sinal de recuperação
  nas medições**, não confirmação de abastecimento normalizado.
- Não extrapolar leituras por lacunas ou interpretar um único
  registro baixo como queda persistente.

O limite mínimo operacional específico é **opcional** e é informado
pelo operador; o sistema não assume uma pressão universal adequada.
O limite se aplica **somente ao logger selecionado** no momento da análise,
não a todos os históricos importados.

**Unidade:** a interface apresenta pressão em **mca**. A exportação deve
conter mca; não há conversão automática de bar.

**Atenção:** identificação de risco hidráulico ou impacto regional de
abastecimento exige avaliação contextual da rede, topografia, operação,
histórico de manutenções e, quando necessário, validação em campo. O
sistema não calcula interdependência hidráulica dos loggers nesta versão.

## Segurança e armazenamento

- Autenticação e autorização: acesso ao **Módulo 4** do PRISMA;
- As bases são processadas em memória e acumuladas no
  `st.session_state` do usuário, com cache temporário de leitura. **Nenhum
  registro é gravado no Supabase, Google Sheets ou em disco da aplicação**;
- O histórico acumulado fica disponível somente na sessão ativa do
  Streamlit: recarregamento profundo, expiração de sessão ou reinício do
  servidor podem apagar esses dados e exigir nova importação;
- Os dados vêm apenas dos arquivos enviados pelo operador;
- Nenhuma integração automática com Galax.ia/Andrômeda foi configurada;
- Não há monitoramento contínuo, agendamento nem captura de novas bases;
- Indicadores do Monitor calculam diferenças pontuais, não equivalem ao
  diagnóstico do padrão histórico do Analisador.
- Limite aplicado no backend de **40 MB por arquivo**, como proteção
  de desempenho; o limite global da instância Streamlit também se aplica.

## Testes

`.github/workflows/testar-analise-logger-m4.yml` verifica sintaxe e
`tests/test_analise_logger_m4.py` cobre leituras XLSX/CSV, normalização
de valores, integridade do mapeamento regional, variação versus
estabilidade, dados ausentes, timestamps repetidos/retrocedidos,
dias/mínimo histórico, padrão dentro/fora, salto persistente e
navegação/autorização do Módulo 4.

`tests/test_logger_seletor_historicos_m4.py` cobre importação múltipla,
seleção exclusiva por Galaxia ID, concatenação dos arquivos de um mesmo
logger, prevenção de mistura de IDs e manutenção da sidebar do manual.

`tests/test_logger_diagnostico_lote_m4.py` cobre direção de desvios,
permanência de baixa pressão, recuperação, referências insuficientes,
limiar operacional opcional, isolamento por Galaxia ID e falhas parciais
em lotes.

`tests/test_monitor_logger_incremental_m4.py` acrescenta regressões
para cinco coletas ao longo do dia, importações em lotes consecutivos,
série completa por logger, ausência de falso "Estável" e leitura de
contingência XLSX em caso de `Infinity`.

A avaliação visual deve ser feita no Streamlit após a publicação.
