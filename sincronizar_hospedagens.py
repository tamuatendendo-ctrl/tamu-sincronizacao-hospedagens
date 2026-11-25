import os
import json
import re

from datetime import datetime, date, timedelta
from zoneinfo import ZoneInfo



import gspread
import google.auth

import requests

from google_auth_oauthlib.flow import InstalledAppFlow

from google.auth.transport.requests import Request

from google.oauth2.credentials import Credentials
from google.oauth2 import service_account

from google.auth.exceptions import RefreshError





# ============================================================

# CONFIGURAÇÃO

# ============================================================



PLANILHA = "Controle_Hospedagens_Airbnb"



ABA_APTOS = "apto_thiago"

ABA_HOSPEDAGENS = "hospedagens_thiago"

ABA_LOG = "LOG_SINCRONIZACAO"



# JANELA MÓVEL:

# O script sempre busca reservas com check-in:

#   início = hoje, mas nunca antes de 25/09/2026

#   fim    = início + 7 dias

#

# Exemplo:

#   25/09 -> 02/10

#   26/09 -> 03/10

#   27/09 -> 04/10

DATA_INICIO_MINIMO = date(2026, 9, 25)

JANELA_DIAS = 7



# Primeiro execute em True para conferir o que será inserido.

# Depois, altere para False para efetivar.

SIMULACAO = os.getenv("SIMULACAO", "true").strip().lower() in ("1", "true", "yes", "sim")
# Estrutura da hospedagens_thiago:

# linha 1 = informação/estrutura da planilha

# linha 2 = cabeçalho

# linha 3 em diante = reservas

LINHA_CABECALHO = 2



# Abaixo desta linha começa a área operacional da Thiago.

# NADA acima ou na própria linha 3364 pode ser alterado pelo robô.

LINHA_LIMITE_NAO_MEXER = 3364

LINHA_INICIAL_DADOS = LINHA_LIMITE_NAO_MEXER + 1



# Colunas automáticas que o script preenche.

# As demais colunas ficam vazias na nova linha para preenchimento manual.

COLUNAS_AUTOMATICAS = 4



# Quantidade mínima de colunas da nova linha.

# A:J são usadas atualmente na planilha; K é mantida para Observações.

MIN_COLUNAS = 11



SCOPES = [

    "https://www.googleapis.com/auth/spreadsheets",

    "https://www.googleapis.com/auth/drive",

]



BASE_STAYS = "https://mdc.stays.com.br"

ENDPOINT_RESERVAS = f"{BASE_STAYS}/external/v1/booking/reservations-export"



PASTA_PROJETO = os.path.dirname(os.path.abspath(__file__))

CREDENTIALS_FILE = os.path.join(PASTA_PROJETO, "credentials.json")

TOKEN_FILE = os.path.join(PASTA_PROJETO, "token.json")





# ============================================================

# UTILITÁRIOS

# ============================================================



def normalizar_apto(valor):

    """Normaliza código do apartamento para comparação."""

    if valor is None:

        return ""



    texto = str(valor).strip().upper()

    texto = texto.replace(" ", "")



    # Remove .0 quando uma célula numérica veio como 161007.0

    if texto.endswith(".0"):

        texto = texto[:-2]



    return texto





def chave_apto(valor):

    """

    Ordenação dos apartamentos.

    Primeiro compara a parte numérica e depois eventual sufixo.

    Ex.: 161174 < 161174B < 161176B.

    """

    texto = normalizar_apto(valor)



    match = re.match(r"^(\d+)(.*)$", texto)



    if not match:

        return (10**20, texto)



    numero = int(match.group(1))

    sufixo = match.group(2)



    return (numero, sufixo)





def parse_data(valor):
    """Converte datas da planilha/API para date.

    Para datas sem ano (dd/mm), escolhe o ano mais próximo da data atual
    em America/Sao_Paulo, considerando ano anterior, atual e seguinte.
    """
    if valor is None:
        return None
    if isinstance(valor, datetime):
        return valor.date()
    if isinstance(valor, date):
        return valor
    texto = str(valor).strip()
    if not texto:
        return None
    match_dia_mes = re.fullmatch(r"(\d{1,2})/(\d{1,2})", texto)
    if match_dia_mes:
        dia, mes = int(match_dia_mes.group(1)), int(match_dia_mes.group(2))
        hoje = datetime.now(ZoneInfo("America/Sao_Paulo")).date()
        candidatos = []
        for ano in (hoje.year - 1, hoje.year, hoje.year + 1):
            try:
                candidatos.append(date(ano, mes, dia))
            except ValueError:
                continue
        return min(candidatos, key=lambda d: abs((d - hoje).days)) if candidatos else None
    formatos = [
        "%d/%m/%Y", "%d/%m/%y", "%Y-%m-%d",
        "%Y-%m-%dT%H:%M:%S", "%Y-%m-%dT%H:%M:%S.%f",
    ]
    for formato in formatos:
        try:
            return datetime.strptime(texto[:26], formato).date()
        except ValueError:
            continue
    return None


def formatar_data(valor):

    data = parse_data(valor)



    if not data:

        return ""



    return data.strftime("%d/%m")





def chave_reserva(data_checkin, codigo_apto):

    """Chave usada para ordenar: data e depois apartamento."""

    return (data_checkin, chave_apto(codigo_apto))





def extrair_data_stays(valor):

    """

    Extrai somente a data de uma data recebida pela API Stays.

    """

    if valor is None:

        return None



    texto = str(valor).strip()



    # Caso normal: 2026-09-25...

    match = re.search(r"(\d{4}-\d{2}-\d{2})", texto)



    if match:

        return datetime.strptime(match.group(1), "%Y-%m-%d").date()



    # Fallback para dd/mm/yyyy

    return parse_data(texto)





# ============================================================

# GOOGLE SHEETS

# ============================================================



def conectar_google():
    """Conecta ao Sheets usando service account no GitHub Actions ou OAuth local."""
    service_account_json = os.getenv("GOOGLE_SERVICE_ACCOUNT_JSON")
    if service_account_json:
        try:
            info = json.loads(service_account_json)
        except json.JSONDecodeError as erro:
            raise RuntimeError("GOOGLE_SERVICE_ACCOUNT_JSON não contém JSON válido.") from erro
        creds = service_account.Credentials.from_service_account_info(info, scopes=SCOPES)
        cliente = gspread.authorize(creds)
        return cliente.open(PLANILHA)

    # GitHub Actions: autenticação sem chave privada via Workload Identity Federation.
    # A action google-github-actions/auth cria o arquivo de credenciais externas
    # e define GOOGLE_APPLICATION_CREDENTIALS para esta etapa.
    if os.getenv("GOOGLE_APPLICATION_CREDENTIALS"):
        creds, _ = google.auth.default(scopes=SCOPES)
        cliente = gspread.authorize(creds)
        return cliente.open(PLANILHA)

    # Compatibilidade com execução local via OAuth já utilizado nos BATs.
    creds = None
    if os.path.exists(TOKEN_FILE):
        creds = Credentials.from_authorized_user_file(TOKEN_FILE, SCOPES)
    if not creds or not creds.valid:
        if creds and creds.expired and creds.refresh_token:
            try:
                creds.refresh(Request())
            except RefreshError as erro:
                if "invalid_scope" not in str(erro).lower():
                    raise
                print("  Token OAuth incompatível com os escopos atuais; renovando autorização.")
                try:
                    os.remove(TOKEN_FILE)
                except OSError:
                    pass
                creds = None
        if not creds or not creds.valid:
            if not os.path.exists(CREDENTIALS_FILE):
                raise FileNotFoundError(
                    f"Arquivo não encontrado: {CREDENTIALS_FILE}. Configure Workload Identity Federation no GitHub Actions ou GOOGLE_SERVICE_ACCOUNT_JSON."
                )
            flow = InstalledAppFlow.from_client_secrets_file(CREDENTIALS_FILE, SCOPES)
            creds = flow.run_local_server(port=0)
        with open(TOKEN_FILE, "w", encoding="utf-8") as arquivo:
            arquivo.write(creds.to_json())
    cliente = gspread.authorize(creds)
    return cliente.open(PLANILHA)


def normalizar_nome_aba(nome):

    """Normaliza nome de aba para localizar variações de espaço/underscore/capitalização."""

    texto = str(nome or "").strip().lower()

    return re.sub(r"[^a-z0-9]", "", texto)





def obter_aba(planilha, nome):

    """Localiza a aba pelo nome exato ou por nome normalizado."""

    try:

        return planilha.worksheet(nome)

    except gspread.WorksheetNotFound:

        pass



    alvo = normalizar_nome_aba(nome)

    abas = planilha.worksheets()



    for aba in abas:

        if normalizar_nome_aba(aba.title) == alvo:

            print(f"  Aba localizada por nome normalizado: {aba.title}")

            return aba



    nomes = ", ".join(aba.title for aba in abas)

    raise RuntimeError(

        f'Aba "{nome}" não encontrada na planilha "{PLANILHA}". '

        f"Abas disponíveis: {nomes}"

    )





def ler_apartamentos(aba):

    valores = aba.col_values(1)



    apartamentos = []



    for valor in valores:

        apto = normalizar_apto(valor)



        if apto and apto not in apartamentos:

            apartamentos.append(apto)



    return apartamentos





def garantir_log(aba_log):

    """

    Cria o cabeçalho somente quando a execução é REAL.

    A simulação não altera a planilha.

    """

    valores = aba_log.get_all_values()



    if not valores:

        if not SIMULACAO:

            aba_log.append_row(

                ["ID_STAYS", "Data_Sincronizacao"],

                value_input_option="USER_ENTERED",

            )

        return



    cabecalho = [str(x).strip() for x in valores[0]]



    if "ID_STAYS" not in cabecalho:

        if not SIMULACAO:

            aba_log.insert_row(

                ["ID_STAYS", "Data_Sincronizacao"],

                1,

                value_input_option="USER_ENTERED",

            )





def ler_ids_log(aba_log):

    valores = aba_log.get_all_values()



    if not valores:

        return set()



    ids = set()



    for linha in valores[1:]:

        if linha and linha[0]:

            ids.add(str(linha[0]).strip())



    return ids





# ============================================================

# STAYS

# ============================================================



def calcular_periodo():

    """Calcula a janela móvel de sincronização."""

    hoje = datetime.now(ZoneInfo("America/Sao_Paulo")).date()

    inicio = max(hoje, DATA_INICIO_MINIMO)

    fim = inicio + timedelta(days=JANELA_DIAS)

    return inicio, fim





def consultar_stays(apartamentos, data_minima, data_maxima):

    login = os.getenv("STAYS_LOGIN")

    senha = os.getenv("STAYS_SENHA")



    if not login or not senha:

        raise RuntimeError(

            "As variáveis STAYS_LOGIN e STAYS_SENHA não estão configuradas."

        )



    payload = {

        "from": data_minima.strftime("%Y-%m-%d"),

        "to": data_maxima.strftime("%Y-%m-%d"),

        "dateType": "arrival",

    }



    print("\nConsultando Stays...")

    print(f"  Período: {data_minima.strftime('%d/%m/%Y')} até "

          f"{data_maxima.strftime('%d/%m/%Y')}")

    print("  dateType: arrival")



    resposta = requests.post(

        ENDPOINT_RESERVAS,

        json=payload,

        auth=(login, senha),

        timeout=60,

    )



    print(f"  HTTP: {resposta.status_code}")



    resposta.raise_for_status()



    dados = resposta.json()



    if isinstance(dados, dict):

        reservas = (

            dados.get("reservations")

            or dados.get("data")

            or dados.get("results")

            or []

        )

    elif isinstance(dados, list):

        reservas = dados

    else:

        reservas = []



    print(f"  Reservas retornadas pelo Stays: {len(reservas)}")



    apartamentos_set = set(apartamentos)



    filtradas = []



    for reserva in reservas:

        codigo = normalizar_apto(

            (reserva.get("listing") or {}).get("internalName")

        )



        if codigo not in apartamentos_set:

            continue



        checkin = extrair_data_stays(reserva.get("checkInDate"))



        if not checkin:

            continue



        # Garantia adicional mesmo que a API retorne algo fora do período.

        if checkin < data_minima or checkin > data_maxima:

            continue



        cliente = reserva.get("client") or {}



        nome = (

            cliente.get("name")

            or cliente.get("fullName")

            or ""

        )



        identificador = reserva.get("id")



        if not identificador:

            continue



        filtradas.append(

            {

                "id": str(identificador).strip(),

                "apto": codigo,

                "nome": str(nome).strip(),

                "checkin": checkin,

                "checkout": extrair_data_stays(

                    reserva.get("checkOutDate")

                ),

            }

        )



    # Remove possíveis duplicidades vindas da API.

    unicas = {}

    for reserva in filtradas:

        unicas[reserva["id"]] = reserva



    filtradas = list(unicas.values())



    filtradas.sort(

        key=lambda r: chave_reserva(r["checkin"], r["apto"])

    )



    print(

        f"  Reservas dos {len(apartamentos)} apartamentos no período: {len(filtradas)}"

    )



    return filtradas





# ============================================================

# LEITURA DA HOSPEDAGENS_THIAGO

# ============================================================



def ler_reservas_existentes(aba):

    """

    Lê a planilha inteira sem considerar que a partir da linha 3

    esteja vazia.



    Preserva todos os dados existentes. A linha física da planilha

    é mantida em cada registro para que a inserção seja feita no

    ponto correto.

    """

    valores = aba.get_all_values()



    reservas = []



    for indice, linha in enumerate(

        valores[LINHA_INICIAL_DADOS - 1:],

        start=LINHA_INICIAL_DADOS,

    ):

        if not linha:

            continue



        # Garante acesso às colunas A-D.

        linha_expandida = linha + [""] * max(0, 4 - len(linha))



        apto = normalizar_apto(linha_expandida[0])

        nome = str(linha_expandida[1]).strip()

        checkin = parse_data(linha_expandida[2])

        checkout = parse_data(linha_expandida[3])



        # Uma linha só é considerada reserva se tiver apto + check-in.

        if not apto or not checkin:

            continue



        reservas.append(

            {

                "linha": indice,

                "apto": apto,

                "nome": nome,

                "checkin": checkin,

                "checkout": checkout,

            }

        )



    return reservas





def chave_identidade_reserva(reserva):

    """Identidade operacional usada para evitar duplicar uma reserva já na planilha."""

    return (

        normalizar_apto(reserva.get("apto")),

        reserva.get("checkin"),

        reserva.get("checkout"),

        str(reserva.get("nome") or "").strip().upper(),

    )





def chave_identidade_linha(reserva):

    return (

        normalizar_apto(reserva.get("apto")),

        reserva.get("checkin"),

        reserva.get("checkout"),

        str(reserva.get("nome") or "").strip().upper(),

    )





def planejar_insercoes(existentes, novas):
    """
    Calcula as inserções exclusivamente na área operacional.

    As linhas 1..3364 sao uma barreira absoluta.
    Reservas existentes abaixo da barreira nunca sao sobrescritas: quando
    uma nova reserva precisa entrar antes delas, uma linha inteira e criada
    naquele ponto, deslocando a reserva existente para baixo.

    O retorno e ordenado da maior linha para a menor, que e a ordem segura
    para aplicar as insercoes fisicas.
    """
    existentes_operacionais = sorted(
        [r for r in existentes if r["linha"] >= LINHA_INICIAL_DADOS],
        key=lambda r: r["linha"],
    )

    novas_ordenadas = sorted(
        novas,
        key=lambda r: (
            chave_reserva(r["checkin"], r["apto"]),
            str(r["id"]),
        ),
    )

    # O histórico anterior ao início da janela desta execução é preservado
    # como está. Somente reservas com check-in dentro/apos a janela atual
    # participam da validação e do posicionamento cronológico das novas.
    data_inicio_execucao, _ = calcular_periodo()
    existentes_sincronizacao = [
        r for r in existentes_operacionais
        if r["checkin"] >= data_inicio_execucao
    ]
    # A ordenação preexistente é apenas diagnóstica: nunca deve
    # interromper a sincronização nem provocar reordenação do conteúdo manual.
    # A comparação é somente pela data; apartamentos no mesmo dia podem
    # aparecer em qualquer ordem sem caracterizar erro cronológico.
    inversoes_data = []
    for primeira, segunda in zip(
        existentes_sincronizacao,
        existentes_sincronizacao[1:],
    ):
        if primeira["checkin"] > segunda["checkin"]:
            inversoes_data.append((primeira, segunda))

    if inversoes_data:
        print(
            f"\\nAVISO: encontradas {len(inversoes_data)} inversão(ões) "
            f"de data na área operacional a partir de "
            f"{data_inicio_execucao.strftime('%d/%m/%Y')}."
        )
        print(
            "  As reservas existentes serão preservadas exatamente "
            "nas linhas atuais; a sincronização continuará."
        )
        for primeira, segunda in inversoes_data[:5]:
            print(
                f"  Linhas {primeira['linha']} -> {segunda['linha']}: "
                f"{primeira['checkin'].strftime('%d/%m/%Y')} "
                f"({primeira['apto']}) -> "
                f"{segunda['checkin'].strftime('%d/%m/%Y')} "
                f"({segunda['apto']})"
            )
        if len(inversoes_data) > 5:
            print(f"  ... e mais {len(inversoes_data) - 5} inversão(ões).")

    if not existentes_sincronizacao:
        ultima_linha = max(
            (r["linha"] for r in existentes_operacionais),
            default=LINHA_INICIAL_DADOS - 1,
        )
        return [{
            "linha_original": ultima_linha + 1,
            "reservas": novas_ordenadas,
            "quantidade": len(novas_ordenadas),
        }] if novas_ordenadas else []

    # Monta a sequência virtual somente com reservas da janela atual
    # ou posteriores. O histórico anterior não interfere no ordenamento.
    virtual = [
        {
            "tipo": "existente",
            "registro": r,
            "chave": chave_reserva(r["checkin"], r["apto"]),
            "linha_original": r["linha"],
        }
        for r in existentes_sincronizacao
    ]

    for reserva in novas_ordenadas:
        nova_chave = chave_reserva(reserva["checkin"], reserva["apto"])

        # Inserir antes da primeira reserva existente cuja chave completa
        # (check-in + apartamento) seja maior. As linhas existentes não
        # são reordenadas; somente a posição das novas reservas é calculada.
        pos = len(virtual)
        for i, item in enumerate(virtual):
            if item["tipo"] == "existente" and item["chave"] > nova_chave:
                pos = i
                break

        virtual.insert(pos, {
            "tipo": "nova",
            "registro": reserva,
            "chave": nova_chave,
            "linha_original": None,
        })

    ultima_linha_existente = max(
        (r["linha"] for r in existentes_operacionais),
        default=LINHA_INICIAL_DADOS - 1,
    )

    operacoes_por_linha = {}

    for indice, item in enumerate(virtual):
        if item["tipo"] != "nova":
            continue

        # A nova reserva entra antes da primeira reserva EXISTENTE que
        # aparece depois dela na sequencia virtual.
        linha_insercao = None
        for posterior in virtual[indice + 1:]:
            if posterior["tipo"] == "existente":
                linha_insercao = posterior["linha_original"]
                break

        # Se nao existe reserva posterior, entra depois da ultima reserva
        # existente atualmente.
        if linha_insercao is None:
            linha_insercao = ultima_linha_existente + 1

        if linha_insercao < LINHA_INICIAL_DADOS:
            raise RuntimeError(
                f"ERRO DE SEGURANCA: tentativa de insercao na linha "
                f"{linha_insercao}. O minimo permitido e "
                f"{LINHA_INICIAL_DADOS}."
            )

        operacoes_por_linha.setdefault(linha_insercao, []).append(
            item["registro"]
        )

    operacoes = []
    for linha, reservas in operacoes_por_linha.items():
        reservas.sort(
            key=lambda r: (
                chave_reserva(r["checkin"], r["apto"]),
                str(r["id"]),
            )
        )
        operacoes.append({
            "linha_original": linha,
            "reservas": reservas,
            "quantidade": len(reservas),
        })

    # Maior para menor: uma insercao abaixo nao altera a linha de uma
    # insercao que sera feita acima.
    operacoes.sort(key=lambda op: op["linha_original"], reverse=True)
    return operacoes


def mapa_linhas_simulacao(operacoes):

    """

    Gera a linha final simulada de cada reserva nova.



    Se varias reservas entram no mesmo ponto, elas ocupam linhas

    consecutivas. Insercoes feitas abaixo deslocam os blocos que estao

    acima, por isso o deslocamento e calculado pelo numero de linhas

    inseridas em pontos inferiores.

    """

    mapa = {}



    for operacao in operacoes:

        linha_base = operacao["linha_original"]



        deslocamento_acima = sum(

            outra["quantidade"]

            for outra in operacoes

            if outra["linha_original"] < linha_base

        )



        linha_final = linha_base + deslocamento_acima



        for offset, reserva in enumerate(operacao["reservas"]):

            mapa[str(reserva["id"])] = linha_final + offset



    return mapa





def montar_linha(nova_reserva):

    """

    A-D recebem os dados automáticos.

    E-K ficam vazias para que os campos manuais continuem manuais.

    """

    checkout = ""

    if nova_reserva.get("checkout"):

        checkout = nova_reserva["checkout"].strftime("%d/%m")



    linha = [

        nova_reserva["apto"],

        nova_reserva["nome"],

        nova_reserva["checkin"].strftime("%d/%m"),

        checkout,

    ]



    linha.extend([""] * (MIN_COLUNAS - len(linha)))



    return linha





# ============================================================

# EXECUÇÃO

# ============================================================



def main():

    data_minima, data_maxima = calcular_periodo()



    print("=" * 70)

    print("SINCRONIZAÇÃO STAYS -> HOSPEDAGENS_THIAGO")

    print("=" * 70)



    print("\nConfiguração:")

    print(f"  Planilha: {PLANILHA}")

    print(f"  Aba: {ABA_HOSPEDAGENS}")

    print(

        f"  Período: {data_minima.strftime('%d/%m/%Y')} "

        f"até {data_maxima.strftime('%d/%m/%Y')}"

    )

    print(f"  Janela: {JANELA_DIAS} dias para frente")

    print(f"  Simulação: {'SIM' if SIMULACAO else 'NÃO'}")



    # --------------------------------------------------------

    # Google

    # --------------------------------------------------------

    print("\nConectando ao Google Sheets...")



    planilha = conectar_google()



    aba_aptos = obter_aba(planilha, ABA_APTOS)

    aba_hospedagens = obter_aba(planilha, ABA_HOSPEDAGENS)

    aba_log = obter_aba(planilha, ABA_LOG)



    print(f"  Planilha encontrada: {planilha.title}")

    print(f"  Aba apartamentos: {ABA_APTOS}")

    print(f"  Aba hospedagens: {ABA_HOSPEDAGENS}")

    print(f"  Aba log: {ABA_LOG}")



    # --------------------------------------------------------

    # Apartamentos

    # --------------------------------------------------------

    apartamentos = ler_apartamentos(aba_aptos)



    print(f"\nApartamentos encontrados: {len(apartamentos)}")



    for apto in apartamentos:

        print(f"  - {apto}")



    # --------------------------------------------------------

    # Log

    # --------------------------------------------------------

    garantir_log(aba_log)

    ids_log = ler_ids_log(aba_log)



    print(f"\nIDs já registrados no LOG: {len(ids_log)}")



    # --------------------------------------------------------

    # Reservas existentes

    # --------------------------------------------------------

    existentes = ler_reservas_existentes(aba_hospedagens)



    print(

        f"Reservas existentes identificadas na "

        f"'{ABA_HOSPEDAGENS}': {len(existentes)}"

    )



    if existentes:

        datas = [r["checkin"] for r in existentes if r["checkin"]]

        print(

            "  Primeira data encontrada: "

            f"{min(datas).strftime('%d/%m/%Y')}"

        )

        print(

            "  Última data encontrada: "

            f"{max(datas).strftime('%d/%m/%Y')}"

        )



    # --------------------------------------------------------

    # Stays

    # --------------------------------------------------------

    reservas_stays = consultar_stays(apartamentos, data_minima, data_maxima)



    # --------------------------------------------------------

    # Filtrar IDs já sincronizados

    # --------------------------------------------------------

    # Além do LOG, conferimos o conteúdo atual da planilha.

    # Isso é importante no primeiro carregamento, pois o LOG pode ainda

    # estar vazio enquanto a aba já possui reservas futuras.

    identidades_existentes = {

        chave_identidade_linha(r)

        for r in existentes

    }



    novas = []
    ignoradas_log = 0
    ignoradas_planilha = 0

    for reserva in reservas_stays:
        if reserva["id"] in ids_log:
            ignoradas_log += 1
            continue

        if chave_identidade_reserva(reserva) in identidades_existentes:

            ignoradas_planilha += 1

            continue



        novas.append(reserva)



    print(f"\nReservas já registradas no LOG ignoradas: {ignoradas_log}")
    print(f"Reservas já existentes na planilha ignoradas: {ignoradas_planilha}")
    print(f"Novas reservas para sincronizar: {len(novas)}")



    if not novas:

        print("\nNenhuma nova reserva encontrada.")

        print("=" * 70)

        return



    # --------------------------------------------------------

    # Planejar o que será feito

    # --------------------------------------------------------

    # O mesmo plano é usado na simulação e na execução real.

    # Isso evita qualquer divergência entre "o que mostramos" e

    # "o que efetivamente será gravado".

    operacoes = planejar_insercoes(existentes, novas)



    mapa_linha_reserva = mapa_linhas_simulacao(operacoes)



    print("\nRESERVAS QUE SERÃO INSERIDAS:")



    novas_ordenadas = sorted(

        novas,

        key=lambda r: (

            chave_reserva(r["checkin"], r["apto"]),

            str(r["id"]),

        ),

    )



    for numero, reserva in enumerate(novas_ordenadas, start=1):

        checkout = (

            reserva["checkout"].strftime("%d/%m")

            if reserva.get("checkout")

            else ""

        )



        linha_insercao = mapa_linha_reserva.get(str(reserva["id"]))

        if linha_insercao is None:

            raise RuntimeError(

                f"Não foi possível determinar a linha de inserção da reserva {reserva['id']}."

            )



        # Barreira absoluta: nenhuma inserção pode ocorrer antes da primeira linha operacional.

        if linha_insercao < LINHA_INICIAL_DADOS:

            raise RuntimeError(

                f"ERRO DE SEGURANÇA: reserva {reserva['id']} foi planejada para "

                f"a linha {linha_insercao}, abaixo do limite permitido "

                f"({LINHA_INICIAL_DADOS}). Nenhuma alteração foi feita."

            )



        print(

            f"{numero:03d}. "

            f"Linha {linha_insercao} | "

            f"{reserva['checkin'].strftime('%d/%m')} -> {checkout} | "

            f"{reserva['apto']} | "

            f"{reserva['nome']} | "

            f"ID {reserva['id']}"

        )



    # --------------------------------------------------------

    # SIMULAÇÃO

    # --------------------------------------------------------

    if SIMULACAO:

        print("\n" + "=" * 70)

        print("SIMULAÇÃO CONCLUÍDA")

        print("=" * 70)

        print("Nenhuma reserva foi inserida.")

        print("Nenhuma linha existente foi alterada.")

        print("Nenhum campo manual foi modificado.")

        print("Nenhum ID foi gravado no LOG.")

        print(

            "\nPara efetivar exatamente este teste, "

            "altere SIMULACAO = False no início do arquivo."

        )

        return



    # --------------------------------------------------------

    # EXECUÇÃO REAL

    # --------------------------------------------------------

    print("\n" + "=" * 70)

    print("EXECUTANDO INSERÇÕES")

    print("=" * 70)



    # Mostrar o plano físico final.

    print("\nPLANO DE INSERÇÃO:")

    for operacao in sorted(operacoes, key=lambda op: op["linha_original"]):

        print(

            f"  Linha {operacao['linha_original']}: "

            f"inserir {operacao['quantidade']} reserva(s)"

        )

        for reserva in operacao["reservas"]:

            print(

                f"    - {reserva['checkin'].strftime('%d/%m')} | "

                f"{reserva['apto']} | {reserva['nome']} | ID {reserva['id']}"

            )



    # ========================================================

    # IMPORTANTE:

    # Não fazemos dezenas de insert_row()/append_row().

    # O Google Sheets possui limite de write requests por minuto.

    # Fazemos as inserções estruturais em UM batchUpdate.

    # ========================================================

    requests_batch = []



    for operacao in operacoes:

        linha = operacao["linha_original"]

        quantidade = operacao["quantidade"]



        # Sheets usa índice 0-based no dimension range.

        start_index = linha - 1

        end_index = start_index + quantidade



        requests_batch.append(

            {

                "insertDimension": {

                    "range": {

                        "sheetId": aba_hospedagens.id,

                        "dimension": "ROWS",

                        "startIndex": start_index,

                        "endIndex": end_index,

                    },

                    "inheritFromBefore": True,

                }

            }

        )



    if requests_batch:

        # As operações estão da maior linha para a menor, portanto as

        # posições continuam válidas enquanto o batch é aplicado.

        planilha.batch_update({"requests": requests_batch})



    # ========================================================

    # Depois de criar todas as linhas, escrevemos A:K em lote.

    # Para cada grupo, as novas linhas ficam consecutivas.

    # ========================================================

    dados_batch = []



    # A posição final de cada grupo precisa considerar inserções feitas

    # abaixo dele. Como cada operação é um bloco de linhas, calculamos

    # o deslocamento causado pelas inserções anteriores na planilha.

    operacoes_crescentes = sorted(

        operacoes,

        key=lambda op: op["linha_original"]

    )



    for indice_op, operacao in enumerate(operacoes_crescentes):

        linha_original = operacao["linha_original"]



        # Inserções abaixo desta posição não alteram sua linha. Somente

        # inserções acima dela alterariam, mas como estamos escrevendo no

        # estado final, somamos os blocos que ficaram acima.

        deslocamento_acima = sum(

            outra["quantidade"]

            for outra in operacoes_crescentes

            if outra["linha_original"] < linha_original

        )



        linha_final = linha_original + deslocamento_acima



        valores = [montar_linha(r) for r in operacao["reservas"]]

        linha_final_fim = linha_final + len(valores) - 1



        dados_batch.append(

            {

                "range": (

                    f"'{ABA_HOSPEDAGENS}'!A{linha_final}:"

                    f"K{linha_final_fim}"

                ),

                "values": valores,

            }

        )



    if dados_batch:

        planilha.values_batch_update(

            {

                "valueInputOption": "USER_ENTERED",

                "data": dados_batch,

            }

        )



    # ========================================================

    # LOG: uma única escrita em lote.

    # ========================================================

    agora = datetime.now(ZoneInfo("America/Sao_Paulo")).strftime("%d/%m/%Y %H:%M:%S")



    log_valores = [

        [reserva["id"], agora]

        for reserva in novas

    ]



    if log_valores:

        # Encontrar a próxima linha livre do LOG.

        valores_log = aba_log.get_all_values()

        proxima_linha_log = max(len(valores_log) + 1, 2)

        fim_log = proxima_linha_log + len(log_valores) - 1



        planilha.values_update(

            f"'{ABA_LOG}'!A{proxima_linha_log}:B{fim_log}",

            params={"valueInputOption": "USER_ENTERED"},

            body={"values": log_valores},

        )



    print("\n" + "=" * 70)

    print("SINCRONIZAÇÃO CONCLUÍDA")

    print("=" * 70)

    print(f"Reservas inseridas: {len(novas)}")

    print(f"Área protegida: linhas 1 até {LINHA_LIMITE_NAO_MEXER}.")

    print("Campos manuais das reservas existentes foram preservados.")

    print("IDs registrados no LOG_SINCRONIZACAO.")





if __name__ == "__main__":

    main()