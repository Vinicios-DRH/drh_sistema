"""Janela de alteração de férias configurada em /ferias/janela. GRAVA e APAGA
as tabelas da janela: use só em banco de teste.
Uso: DATABASE_URL=... python unificacao/testes/testar_ferias_janela.py <id_super> <id_chefe>"""
import logging, os, sys, warnings
logging.disable(logging.CRITICAL); warnings.filterwarnings("ignore")
sys.path.insert(0, os.getcwd())
from datetime import datetime
from unittest.mock import patch
from src import app, database
import src.routes  # noqa
from src.models import FeriasJanela, FeriasJanelaHistorico
from src.services import ferias_janela_service as svc

ID_SUPER, ID_CHEFE = sys.argv[1], sys.argv[2]
app.config["TESTING"] = True; app.config["WTF_CSRF_ENABLED"] = False
ok = True
def checa(cond, msg):
    global ok; ok &= bool(cond); print(("OK   " if cond else "FALHA"), msg)

def cliente(uid):
    c = app.test_client()
    with c.session_transaction() as s:
        s["_user_id"] = uid; s["_fresh"] = True
    return c

def em(ano, mes, dia, hora=12):
    return patch.object(svc, "now_manaus_naive", lambda: datetime(ano, mes, dia, hora))

def janela(ano, mes, dia, hora=12):
    with em(ano, mes, dia, hora), app.app_context():
        j = svc.janela_atual()
        return j.dia_inicio, j.dia_fim, j.aberta

def negado(r):
    return r.status_code == 403 or "acesso-negado" in (r.headers.get("Location") or "")

def apagar_tabelas():
    with app.app_context():
        FeriasJanelaHistorico.__table__.drop(database.engine, checkfirst=True)
        FeriasJanela.__table__.drop(database.engine, checkfirst=True)
    svc._tabela_verificada = False

# Primeiro acesso depois do deploy: a tabela nasce no meio de uma requisição que
# já leu o banco, e a exceção de dezembro tem que valer já nela.
for uid, url, esperado in ((ID_CHEFE, "/ferias-chefe", "window.CAN_EDIT = true"), (ID_CHEFE, "/", "dias 10 a 23"),
                           (ID_SUPER, "/ferias/janela", "Janela aberta hoje")):
    apagar_tabelas()
    with em(2026, 12, 21):
        checa(esperado in cliente(uid).get(url).get_data(as_text=True), f"primeiro acesso por {url}: {esperado}")

apagar_tabelas()

for data, esperado in {
    (2026, 12, 9): (10, 23, False), (2026, 12, 10): (10, 23, True), (2026, 12, 21): (10, 23, True),
    (2026, 12, 23, 23): (10, 23, True), (2026, 12, 24, 0): (10, 23, False),
    (2027, 1, 9): (10, 20, False), (2027, 1, 10): (10, 20, True), (2027, 1, 20, 23): (10, 20, True),
    (2027, 1, 21, 0): (10, 20, False), (2027, 12, 21): (10, 20, False),
}.items():
    checa(janela(*data) == esperado, f"{data}: {esperado}")

sup, chefe = cliente(ID_SUPER), cliente(ID_CHEFE)

with em(2026, 12, 21):
    r = chefe.post("/pafs/update", data={}); checa("do dia" not in r.get_data(as_text=True), "21/12: chefe passa pela janela")
    h = chefe.get("/ferias-chefe").get_data(as_text=True)
    checa("window.CAN_EDIT = true" in h, "21/12: /ferias-chefe liberado para o chefe")
    checa("Janela aberta: dias 10 a 23" in chefe.get("/").get_data(as_text=True), "21/12: início do chefe mostra 10 a 23")
with em(2026, 12, 24):
    r = chefe.post("/pafs/update", data={})
    checa(r.status_code == 403 and "do dia 10 ao dia 23 em dezembro/2026" in r.get_json()["message"], "24/12: chefe bloqueado, com aviso certo")
    h = chefe.get("/ferias-chefe").get_data(as_text=True)
    checa("window.CAN_EDIT = false" in h and "<b>23</b> em dezembro/2026" in h, "24/12: /ferias-chefe bloqueado com aviso")
    checa(sup.post("/pafs/update", data={}).status_code != 403, "24/12: super usuário continua podendo")

with em(2027, 1, 21):
    for rota in ("padrao", "excecao", "excecao/1/remover"):
        checa(negado(chefe.post(f"/ferias/janela/{rota}", data={"dia_inicio": 1, "dia_fim": 31})), f"chefe não acessa {rota}")
    checa(negado(chefe.get("/ferias/janela")), "chefe não abre a tela")
    checa(sup.get("/ferias/janela").status_code == 200, "super abre a tela")
    checa(sup.get("/ferias").status_code == 200, "/ferias abre")
    checa("Janela de Alteração de Férias" in sup.get("/ferias/janela").get_data(as_text=True), "item no menu do super")

    sup.post("/ferias/janela/excecao", data={"mes": "2027-01", "dia_inicio": 5, "dia_fim": 25, "motivo": "teste"})
    checa(janela(2027, 1, 21) == (5, 25, True), "exceção vale na hora")
    checa(janela(2027, 2, 21) == (10, 20, False), "exceção não vaza para outro mês")
    sup.post("/ferias/janela/excecao", data={"mes": "2027-01", "dia_inicio": 5, "dia_fim": 22})
    checa(janela(2027, 1, 21) == (5, 22, True), "nova exceção substitui a do mês")
    for mau in ({"mes": "2027-02", "dia_inicio": 10, "dia_fim": 30}, {"mes": "2027-02", "dia_inicio": 20, "dia_fim": 10},
                {"mes": "", "dia_inicio": 1, "dia_fim": 2}, {"mes": "2027-02", "dia_inicio": "", "dia_fim": 2},
                {"mes": "2026-11", "dia_inicio": 1, "dia_fim": 2}):
        sup.post("/ferias/janela/excecao", data=mau)
    with app.app_context():
        checa(FeriasJanela.query.count() == 3, "dados inválidos não gravam")
        jan = FeriasJanela.query.filter_by(ano=2027, mes=1).one().id
        pad = FeriasJanela.query.filter_by(mes=0).one().id
    sup.post(f"/ferias/janela/excecao/{pad}/remover"); sup.post(f"/ferias/janela/excecao/{jan}/remover")
    checa(janela(2027, 1, 21) == (10, 20, False), "exceção removida volta ao padrão (e o padrão não é removível)")
    sup.post("/ferias/janela/padrao", data={"dia_inicio": 8, "dia_fim": 21})
    checa(janela(2027, 1, 21) == (8, 21, True), "mudar o padrão vale para os meses sem exceção")
    checa(janela(2026, 12, 23) == (10, 23, True), "exceção de dezembro não muda com o padrão")
    sup.post("/ferias/janela/padrao", data={"dia_inicio": 10, "dia_fim": 20})
    with app.app_context():
        checa(FeriasJanelaHistorico.query.count() == 5, "histórico guarda as 5 mudanças")

with patch.object(svc, "garantir_tabela_janela", side_effect=RuntimeError("sem banco")):
    checa(janela(2027, 1, 15) == (10, 20, True), "falha ao ler a configuração: cai no padrão")
print("TUDO OK" if ok else "HOUVE FALHA"); sys.exit(not ok)
