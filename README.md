# TAMU — Sincronização de Hospedagens

Duas automações independentes para sincronizar reservas da Stays com a planilha `Controle_Hospedagens_Airbnb`.

## Automações

| Processo | Script | Aba de apartamentos | Aba de hospedagens | Aba de log | Área protegida |
|---|---|---|---|---|---|
| Thiago | `sincronizar_hospedagens.py` | `apto_thiago` | `hospedagens_thiago` | `LOG_SINCRONIZACAO` | linhas 1–3364; dados a partir da 3365 |
| Evellyn | `sincronizacao_evellyn.py` | `apto_evellyn` | `hospedagens_evellyn` | `LOG_SINCRONIZACAO2` | linhas 1–1324; dados a partir da 1325 |

## Segurança inicial

**Os workflows começam em modo de simulação (`SIMULACAO=true`).** Consultam Stays e leem as abas da planilha, mas não inserem linhas, não escrevem valores e não gravam IDs no log. A simulação é também o padrão dos scripts locais.

A conta de serviço Google precisa ser compartilhada na planilha `Controle_Hospedagens_Airbnb` pelo e-mail `client_email` do JSON. As credenciais não devem ser incluídas nos arquivos do repositório.

## Secrets do GitHub

Em **Settings → Secrets and variables → Actions**, configure:

- `GOOGLE_SERVICE_ACCOUNT_JSON`: conteúdo integral do JSON da conta de serviço Google.
- `STAYS_LOGIN_THIAGO` e `STAYS_SENHA_THIAGO`: credenciais Stays do processo Thiago.
- `STAYS_LOGIN_EVELLYN` e `STAYS_SENHA_EVELLYN`: credenciais Stays do processo Evellyn.
- `HEALTHCHECKS_PING_URL_THIAGO`: URL privada de ping do check Healthchecks da sincronização Thiago.
- `HEALTHCHECKS_PING_URL_EVELLYN`: URL privada de ping do check Healthchecks da sincronização Evellyn.

Não inclua URLs privadas, tokens ou credenciais diretamente nos arquivos do repositório.

## Monitoramento de falhas

Cada processo possui um check independente no Healthchecks.io. O workflow envia sinais de início e sucesso; em caso de falha, envia um ping `/fail` com a identificação do processo e o link da execução do GitHub Actions. O sinal de início permite ao Healthchecks detectar uma execução que não termina dentro do período de tolerância. Configure a integração do Telegram nos dois checks para receber os alertas. Como as execuções são manuais, recomenda-se configurar o período do check para 365 dias e a tolerância (grace) para 30 minutos: assim, a ausência de execuções não gera alerta recorrente, mas uma execução iniciada sem conclusão é detectada.

Os workflows são iniciados manualmente pela aba **Actions**. Portanto, esse monitoramento avisa sobre falhas nas execuções realizadas; não representa um agendamento periódico nem alerta sobre ausência de execução.

## Execução

Cada workflow pode ser iniciado manualmente na aba **Actions**. A opção `executar_real` vem desmarcada por padrão: marque-a somente quando quiser efetivar gravações na planilha. Cálculo de datas e registros de horário usam `America/Sao_Paulo`. Cada processo tem seu próprio grupo de concorrência.

## Regras de preservação

- As inserções são feitas com linhas inteiras, deslocando registros existentes para baixo.
- A–D são preenchidas automaticamente; E–K das novas linhas ficam vazias para preenchimento manual.
- Cada processo consulta sua própria aba de log para evitar IDs já registrados.
- Inversões cronológicas preexistentes são registradas como aviso; não bloqueiam a sincronização nem provocam reordenação das reservas existentes.
- Evellyn: linhas 1–1324 protegidas; inserção a partir da 1325.
- Thiago: linhas 1–3364 protegidas; inserção a partir da 3365.

Para execução local, instale `requirements.txt`. Os scripts mantêm compatibilidade com OAuth local (`credentials.json` e `token.json`).
