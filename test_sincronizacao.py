"""Testes locais sem chamadas à Stays ou ao Google Sheets."""
import importlib.util
import os
import random
import sys
import types
from datetime import date, timedelta
from pathlib import Path

gspread = types.ModuleType("gspread")
gspread.WorksheetNotFound = type("WorksheetNotFound", (Exception,), {})
gspread.authorize = lambda creds: None
sys.modules["gspread"] = gspread
sys.modules["requests"] = types.ModuleType("requests")
mods = {name: types.ModuleType(name) for name in [
    "google_auth_oauthlib", "google_auth_oauthlib.flow", "google.auth",
    "google.auth.transport", "google.auth.transport.requests", "google.oauth2",
    "google.oauth2.credentials", "google.oauth2.service_account", "google.auth.exceptions"
]}
sys.modules.update(mods)
mods["google_auth_oauthlib.flow"].InstalledAppFlow = object
mods["google.auth.transport.requests"].Request = object
mods["google.oauth2.credentials"].Credentials = object
mods["google.oauth2.service_account"].Credentials = object
mods["google.auth.exceptions"].RefreshError = type("RefreshError", (Exception,), {})

def load(path, name):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module

os.environ.pop("SIMULACAO", None)
base = Path(__file__).parent
scripts = [
    load(base / "sincronizar_hospedagens.py", "thiago"),
    load(base / "sincronizacao_evellyn.py", "evellyn"),
]
for mod in scripts:
    assert mod.SIMULACAO is True
    assert mod.parse_data("01/01") == date(2027, 1, 1)
    assert mod.parse_data("31/12") == date(2026, 12, 31)
    assert mod.parse_data("2027-02-03") == date(2027, 2, 3)
    assert mod.LINHA_INICIAL_DADOS == mod.LINHA_LIMITE_NAO_MEXER + 1

    class FakeLog:
        def get_all_values(self): return []
        def append_row(self, *args, **kwargs): raise AssertionError("append_row em simulação")
        def insert_row(self, *args, **kwargs): raise AssertionError("insert_row em simulação")
    mod.garantir_log(FakeLog())

    rng = random.Random(20261118)
    for case in range(1000):
        start = mod.LINHA_INICIAL_DADOS
        count = rng.randint(1, 40)
        first_day = date(2026, 11, 18)
        existing = []
        for i in range(count):
            day = first_day + timedelta(days=i * 2)
            existing.append({"linha":start+i*2,"apto":str(1000+i%9),"nome":f"old-{i}","checkin":day,"checkout":day+timedelta(days=2)})
        new = []
        for j in range(rng.randint(1, 30)):
            day = first_day + timedelta(days=rng.randint(0, count*2+5))
            new.append({"id":f"{case}-{j}","apto":str(1000+rng.randrange(9)),"nome":f"new-{j}","checkin":day,"checkout":day+timedelta(days=2)})
        operations = mod.planejar_insercoes(existing, new)
        mapping = mod.mapa_linhas_simulacao(operations)
        assert set(mapping) == {r["id"] for r in new}
        assert all(line >= mod.LINHA_INICIAL_DADOS for line in mapping.values())
        rows = {r["linha"]:("old",r["nome"]) for r in existing}
        for op in operations:
            line, amount = op["linha_original"], op["quantidade"]
            rows = {(row+amount if row>=line else row):value for row,value in rows.items()}
            for offset, reservation in enumerate(op["reservas"]):
                rows[line+offset] = ("new",reservation["id"])
        old_rows = [v for v in rows.values() if v[0]=="old"]
        assert len(old_rows) == len(existing)
        assert {v[1] for v in old_rows} == {r["nome"] for r in existing}
        for reservation in new:
            assert rows[mapping[reservation["id"]]] == ("new",reservation["id"])

    # Fixa a janela para que os testes cronológicos não dependam do dia
    # em que o GitHub Actions executar a suíte.
    calcular_periodo_original = mod.calcular_periodo
    mod.calcular_periodo = lambda: (date(2026, 11, 18), date(2026, 11, 25))

    d1,d2=date(2026,11,20),date(2026,11,19)
    bad=[
        {"linha":mod.LINHA_INICIAL_DADOS,"apto":"100","checkin":d1,"checkout":d1,"nome":"a"},
        {"linha":mod.LINHA_INICIAL_DADOS+1,"apto":"100","checkin":d2,"checkout":d2,"nome":"b"},
    ]
    # Regressão: inversão na ordem das datas não pode bloquear a
    # sincronização. As linhas existentes são preservadas; a nova reserva
    # deve ser planejada dentro da área operacional protegida.
    operacoes_fora_de_ordem = mod.planejar_insercoes(
        bad,
        [{"id":"x","apto":"100","checkin":d1,"checkout":d1,"nome":"x"}],
    )
    assert operacoes_fora_de_ordem, "ordem preexistente não deve bloquear a sincronização"
    assert all(
        op["linha_original"] >= mod.LINHA_INICIAL_DADOS
        for op in operacoes_fora_de_ordem
    )

    # Regressão: histórico anterior à janela pode estar fora de ordem sem
    # bloquear a sincronização das reservas atuais/futuras.
    historico_fora_de_ordem = [
        {"linha": start, "apto": "100", "checkin": date(2026, 11, 16),
         "checkout": date(2026, 11, 18), "nome": "historico-mais-recente"},
        {"linha": start + 1, "apto": "101", "checkin": date(2026, 11, 14),
         "checkout": date(2026, 11, 17), "nome": "historico-mais-antigo"},
        {"linha": start + 2, "apto": "102", "checkin": date(2026, 11, 20),
         "checkout": date(2026, 11, 22), "nome": "futura-1"},
        {"linha": start + 3, "apto": "103", "checkin": date(2026, 11, 22),
         "checkout": date(2026, 11, 24), "nome": "futura-2"},
    ]
    nova_futura = [{
        "id": f"historico-{mod.__name__}",
        "apto": "104",
        "nome": "nova-futura",
        "checkin": date(2026, 11, 21),
        "checkout": date(2026, 11, 23),
    }]
    operacoes_historico = mod.planejar_insercoes(historico_fora_de_ordem, nova_futura)
    assert operacoes_historico, "histórico fora de ordem não deve bloquear reservas futuras"
    assert all(op["linha_original"] >= mod.LINHA_INICIAL_DADOS for op in operacoes_historico)

    # Restaura a função original antes de testar o próximo script.
    mod.calcular_periodo = calcular_periodo_original

print("OK: 2 scripts, 2.002 cenários aleatórios, parse de datas, tolerância a inversões cronológicas e proteção de escrita em simulação.")
