"""Atualização cadastral obrigatória a cada 4 meses.

GRAVA no banco (sigdp_atualizacao_periodica_config, auditoria e a ficha do
militar usado no teste): use só banco de teste.
Rodar na raiz do drh_sistema:  ..\\venv\\Scripts\\python unificacao\\testes\\testar_atualizacao_periodica.py
"""
import logging, os, sys, warnings
logging.disable(logging.CRITICAL); warnings.filterwarnings("ignore")
sys.path.insert(0, os.getcwd())

from dateutil.relativedelta import relativedelta
from sqlalchemy import text
from src import app, database
import src.routes  # noqa
from src.models import AuditoriaAtualizacaoCadastral, Militar, User, now_manaus_naive
from src.services import atualizacao_periodica as ap

ok = True
def checa(cond, msg):
    global ok; ok &= bool(cond); print(("OK   " if cond else "FALHA"), msg)

app.config["WTF_CSRF_ENABLED"] = False
app.config["TESTING"] = True

def zera_cache():
    ap._cache_config.update(lido_em=0.0, valor=None)

from flask import g
from flask.testing import FlaskClient

class Cliente(FlaskClient):
    # O teste segura um app context aberto e o Flask reaproveita o mesmo `g`
    # em todas as requisições; sem isso o flask_login devolveria o usuário
    # da requisição anterior.
    def open(self, *a, **kw):
        g.pop("_login_user", None)
        return super().open(*a, **kw)

app.test_client_class = Cliente

def cliente(user):
    c = app.test_client()
    with c.session_transaction() as s:
        s["_user_id"] = str(user.id); s["_fresh"] = True
    return c

def destino(resp):
    return resp.headers.get("Location", "")

with app.app_context():
    database.session.execute(text("DROP TABLE IF EXISTS sigdp_atualizacao_periodica_config"))
    database.session.commit()
    zera_cache()

    cfg = ap.config()
    checa(cfg and cfg["meses"] == 4, "tabela de configuração criada sozinha (4 meses, ligada)")

    def conta_com_militar(funcao_12):
        q = (User.query.join(Militar, Militar.id == User.militar_id)
             .filter(User.ativo.is_(True), Militar.inativo.is_(False), User.id != 1800))
        q = q.filter(User.funcao_user_id == 12) if funcao_12 else q.filter(User.funcao_user_id.in_((3, 4, 5, 6)))
        return q.order_by(User.id).first()

    militar_user = conta_com_militar(True)
    gestor = conta_com_militar(False)
    from src.formatar_cpf import get_militar_por_user
    with app.test_request_context():
        sem_ficha = next((x for x in User.query.filter(
            User.militar_id.is_(None), User.ativo.is_(True), User.funcao_user_id != 14, User.id != 1800)
            if get_militar_por_user(x) is None), None)
    print("contas:", militar_user.id, gestor and gestor.id, sem_ficha and sem_ficha.id)

    for u in filter(None, (militar_user, gestor)):
        c = cliente(u)
        r = c.get("/")
        checa(r.status_code == 302 and "/atualizacao-cadastral/" in destino(r),
              f"user {u.id} (funcao {u.funcao_user_id}): home leva para a atualização ({r.status_code} {destino(r)})")
        r = c.get("/atualizacao-cadastral/")
        html = r.get_data(as_text=True)
        checa(r.status_code == 200 and "modalAtualizacaoObrigatoria" in html, "  tela abre com o modal")

    if sem_ficha:
        r = cliente(sem_ficha).get("/")
        checa("/atualizacao-cadastral/" not in destino(r), f"user {sem_ficha.id} sem ficha não é cobrado ({r.status_code} {destino(r)} funcao {sem_ficha.funcao_user_id})")

    # ----- salvar a tela
    u = militar_user
    m = database.session.get(Militar, u.militar_id)
    dados = {
        "endereco": m.endereco or "Rua Teste, 1", "complemento": m.complemento or "",
        "cidade": m.cidade or "Manaus", "estado": m.estado or "AM", "cep": m.cep or "69000-000",
        "celular": m.celular or "(92) 99999-9999", "email": "",
        "estado_civil": str(m.estado_civil or ""), "grau_instrucao": m.grau_instrucao or "",
        "raca": m.raca or "",
    }
    antes = (m.grau_instrucao, m.raca, m.estado_civil)
    html = cliente(u).get("/atualizacao-cadastral/").get_data(as_text=True)
    if m.grau_instrucao:
        checa(f'selected value="{m.grau_instrucao}"' in html or f'value="{m.grau_instrucao}" selected' in html,
              f"grau de instrução do SIGA vem marcado ({m.grau_instrucao})")
    c = cliente(u)
    r = c.post("/atualizacao-cadastral/", data=dados)
    html = r.get_data(as_text=True)
    checa(r.status_code == 200 and "Confira os campos" in html and "E-mail" in html,
          "sem e-mail não salva e avisa o campo")
    checa("/atualizacao-cadastral/" in destino(c.get("/")), "continua bloqueado")

    dados["email"] = m.email if (m.email and "@" in m.email) else "teste@exemplo.com"
    r = c.post("/atualizacao-cadastral/", data=dados)
    checa(r.status_code == 302 and "/atualizacao-cadastral" not in destino(r),
          f"salvando, vai para a home ({destino(r)})")
    r = c.get("/")
    checa("/atualizacao-cadastral/" not in destino(r), f"depois de salvar a home abre ({r.status_code} {destino(r)})")
    database.session.expire_all()
    m = database.session.get(Militar, u.militar_id)
    checa((m.grau_instrucao, m.raca, m.estado_civil) == antes, f"salvar não apagou grau/raça/estado civil {antes}")
    sit = ap.situacao(m.id)
    checa(not sit["pendente"] and sit["vence_em"], f"em dia até {sit['vence_em']}")
    html = c.get("/atualizacao-cadastral/").get_data(as_text=True)
    checa("modalAtualizacaoObrigatoria" not in html and "Seu cadastro está em dia" in html,
          "tela sem modal e com a data da próxima")

    # ----- 4 meses depois: volta a cobrar (sessão nova; a sessão antiga guarda até o vencimento)
    antigo = now_manaus_naive() - relativedelta(months=4, days=1)
    database.session.execute(text(
        "UPDATE sigdp_atualizacao_periodica_config SET inicio_ciclo = :d WHERE id = 1"), {"d": antigo - relativedelta(days=1)})
    database.session.execute(text(
        "UPDATE sigdp_auditoria_atualizacao_cadastral SET criado_em = :d "
        "WHERE militar_id = :m AND acao = 'ATUALIZACAO_CADASTRAL' AND criado_em >= :lim"),
        {"d": antigo, "m": m.id, "lim": now_manaus_naive() - relativedelta(minutes=10)})
    database.session.commit(); zera_cache()
    checa(ap.situacao(m.id)["pendente"], "atualização de 4 meses e 1 dia atrás: pendente de novo")
    checa("/atualizacao-cadastral/" in destino(cliente(u).get("/")), "e a home volta a levar para a tela")

    # ----- desligado
    database.session.execute(text("UPDATE sigdp_atualizacao_periodica_config SET ativo = 0 WHERE id = 1"))
    database.session.commit(); zera_cache()
    checa("/atualizacao-cadastral/" not in destino(cliente(u).get("/")), "ativo = 0 desliga a cobrança")

    database.session.execute(text("UPDATE sigdp_atualizacao_periodica_config SET ativo = 1 WHERE id = 1"))
    database.session.commit(); zera_cache()
    r = cliente(u).get("/sair")
    checa(r.status_code == 302 and "/login" in destino(r), "sair continua liberado mesmo pendente")

    # deixa como no primeiro dia (todos pendentes)
    database.session.execute(text("DROP TABLE sigdp_atualizacao_periodica_config"))
    database.session.commit()

print("\nTUDO OK" if ok else "\nHOUVE FALHAS")
sys.exit(0 if ok else 1)
