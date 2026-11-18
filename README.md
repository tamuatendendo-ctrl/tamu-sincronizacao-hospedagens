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

Os workflows ignoram a execução Stays se os secrets necessários ainda não estiverem configurados.

## Agendamento

Cada workflow executa a cada 30 minutos (`*/30 * * * *`, UTC) e pode ser iniciado manualmente na aba **Actions**. Cálculo de datas e registros de horário usam `America/Sao_Paulo`. Cada processo tem seu próprio grupo de concorrência.

## Regras de preservação

- As inserções são feitas com linhas inteiras, deslocando registros existentes para baixo.
- A–D são preenchidas automaticamente; E–K das novas linhas ficam vazias para preenchimento manual.
- Cada processo consulta sua própria aba de log para evitar IDs já registrados.
- Se encontrar reservas existentes fora da ordem cronológica, interrompe antes de gravar.
- Evellyn: linhas 1–1324 protegidas; inserção a partir da 1325.
- Thiago: linhas 1–3364 protegidas; inserção a partir da 3365.

Para execução local, instale `requirements.txt`. Os scripts mantêm compatibilidade com OAuth local (`credentials.json` e `token.json`).
