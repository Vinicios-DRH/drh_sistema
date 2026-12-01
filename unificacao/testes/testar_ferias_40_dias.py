"""Direito a 40 dias no banco + painel do super usuário. GRAVA: use banco de teste."""
import logging, os, sys, warnings
logging.disable(logging.CRITICAL); warnings.filterwarnings("ignore")
sys.path.insert(0, os.getcwd())
from sqlalchemy import text
from src import app, database
import src.routes  # noqa
from src.models import Militar
from src.services.paf_service import MILITARES_40_DIAS_IDS, calcular_direito_dias_ferias, garantir_tabela_40_dias

ok = True
def checa(cond, msg):
    global ok; ok &= bool(cond); print(("OK   " if cond else "FALHA"), msg)
q = lambda sql, **p: database.session.execute(text(sql), p).scalar()
app.config["TESTING"] = True; app.config["WTF_CSRF_ENABLED"] = False

with app.app_context():
    garantir_tabela_40_dias()
    checa(q("select count(*) from sigdp_ferias_40_dias where ativo=1") == 19, "tabela criada com os 19 da lista antiga")
    checa(768 in MILITARES_40_DIAS_IDS and 821 not in MILITARES_40_DIAS_IDS and len(MILITARES_40_DIAS_IDS) == 19,
          "regra lê do banco (id in ..., len)")
    checa(calcular_direito_dias_ferias(database.session.get(Militar, 1)) == 40 and
          calcular_direito_dias_ferias(database.session.get(Militar, 821)) == 30, "direito: 40 para quem está, 30 para os outros")

super_c = app.test_client()
with super_c.session_transaction() as s:
    s["_user_id"] = "1"; s["_fresh"] = True
comum = app.test_client()
with comum.session_transaction() as s:
    s["_user_id"] = "30"; s["_fresh"] = True

r = super_c.get("/paf/40-dias"); h = r.get_data(as_text=True)
checa(r.status_code == 200 and "19 com direito" in h and "ABEL COLARES DE LIMA" in h, "painel abre para o super usuário com a lista")
r = comum.get("/paf/40-dias"); checa(r.status_code == 403 or "acesso-negado" in (r.headers.get("Location") or ""), "militar comum não acessa o painel (acesso negado)")
r = comum.post("/paf/40-dias/incluir", data={"militar_id": 821, "motivo": "x"}); checa(r.status_code == 403 or "acesso-negado" in (r.headers.get("Location") or ""), "militar comum não inclui (acesso negado)")
h = super_c.get("/paf/40-dias?q=CLOVIS").get_data(as_text=True)
checa("Adicionar" in h, "busca de militar funciona")
r = super_c.post("/paf/40-dias/incluir", data={"militar_id": 821, "motivo": ""})
with app.app_context():
    checa(q("select count(*) from sigdp_ferias_40_dias where militar_id=821") == 0, "sem motivo não inclui")
super_c.post("/paf/40-dias/incluir", data={"militar_id": 821, "motivo": "Técnico de RX (teste)"})
with app.app_context():
    checa(821 in MILITARES_40_DIAS_IDS and calcular_direito_dias_ferias(database.session.get(Militar, 821)) == 40,
          "incluído: passa a ter 40 dias na hora")
    reg = q("select id from sigdp_ferias_40_dias where militar_id=821 and ativo=1")
    checa(q("select incluido_por_user_id from sigdp_ferias_40_dias where id=:i", i=reg) == 1, "guarda quem incluiu")
super_c.post("/paf/40-dias/incluir", data={"militar_id": 821, "motivo": "de novo"})
with app.app_context():
    checa(q("select count(*) from sigdp_ferias_40_dias where militar_id=821 and ativo=1") == 1, "não duplica")
super_c.post(f"/paf/40-dias/{reg}/remover", data={"motivo": "Saiu do setor de RX (teste)"})
with app.app_context():
    checa(821 not in MILITARES_40_DIAS_IDS and calcular_direito_dias_ferias(database.session.get(Militar, 821)) == 30,
          "removido: volta a 30 dias")
    linha = database.session.execute(text("select ativo, removido_por_user_id, motivo_remocao from sigdp_ferias_40_dias where id=:i"), {"i": reg}).first()
    checa(linha[0] == 0 and linha[1] == 1 and linha[2] == "Saiu do setor de RX (teste)", "remoção fica no histórico (nada apagado)")
h = super_c.get("/paf/40-dias").get_data(as_text=True)
checa("Histórico de remoções" in h and "Saiu do setor de RX" in h, "painel mostra o histórico")
for url in ("/paf/chefia-usufruto?ano=2027", "/paf/usufruto?ano=2027"):
    checa(super_c.get(url).status_code in (200, 302), f"{url} continua abrindo")
checa("Direito a 40 dias" in super_c.get("/").get_data(as_text=True), "item no menu para o super usuário")
checa("Direito a 40 dias" not in comum.get("/").get_data(as_text=True), "item não aparece para o militar comum")
print("TUDO OK" if ok else "HOUVE FALHA")
