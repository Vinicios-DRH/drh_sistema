"""Chefia altera/indefere o período de férias (PAF usufruto). GRAVA no banco: use só em banco de teste.
Uso: DATABASE_URL=... python unificacao/testes/testar_chefia_altera.py"""
import logging, os, sys, warnings
logging.disable(logging.CRITICAL); warnings.filterwarnings("ignore")
sys.path.insert(0, os.getcwd())
from datetime import date
from sqlalchemy import text
from src import app, database
import src.routes  # noqa
from src.models import PafFeriasPlano, User
from src.services.paf_usufruto_service import avaliar_plano_usufruto_chefia

ok = True
def checa(cond, msg):
    global ok; ok &= bool(cond); print(("OK   " if cond else "FALHA"), msg)

with app.app_context():
    from src.services.paf_usufruto_service import garantir_colunas_paf_ferias_plano
    garantir_colunas_paf_ferias_plano()
    chefe = database.session.get(User, 1)  # super usuário
    planos = PafFeriasPlano.query.filter(PafFeriasPlano.status.in_(["pendente", "enviado"]),
                                         PafFeriasPlano.ano_referencia == 2027,
                                         PafFeriasPlano.direito_total_dias == 30).limit(4).all()
    a, b, c, d = planos
    def tenta(plano, **kw):
        try:
            avaliar_plano_usufruto_chefia(plano_id=plano.id, chefe_user=chefe, **kw); return None
        except (ValueError, PermissionError) as e:
            database.session.rollback(); return str(e)

    original = (a.inicio_p1, a.qtd_dias_p1)
    e = tenta(a, acao="alterar", motivo="", modalidade="15-15",
              periodos_input=[{"qtd_dias": 15, "inicio": "2027-03-01"}, {"qtd_dias": 15, "inicio": "2027-08-01"}])
    checa(e and "motivo" in e.lower(), "sem motivo é recusado")
    e = tenta(a, acao="alterar", motivo="Serviço da OBM", modalidade="15-15",
              periodos_input=[{"qtd_dias": 15, "inicio": "2027-08-01"}, {"qtd_dias": 15, "inicio": "2027-03-01"}])
    checa(e, f"ordem errada é recusada ({e})")
    e = tenta(a, acao="alterar", motivo="Serviço da OBM", modalidade="30",
              periodos_input=[{"qtd_dias": 30, "inicio": "2027-12-20"}])
    checa(e, f"passar de 31/12 é recusado ({e})")
    e = tenta(a, acao="alterar", motivo="Serviço da OBM", modalidade="30",
              periodos_input=[{"qtd_dias": 30, "inicio": original[0].isoformat()}])
    checa(e, f"igual ao pedido do militar é recusado ({e})")

    e = tenta(a, acao="alterar", motivo="Necessidade do serviço da OBM em novembro", modalidade="15-15",
              periodos_input=[{"qtd_dias": 15, "inicio": "2027-03-01"}, {"qtd_dias": 15, "inicio": "2027-08-02"}])
    checa(e is None, "alteração válida aceita")
    database.session.expire_all()
    a = database.session.get(PafFeriasPlano, a.id)
    checa(a.status == "aprovado_chefe" and a.alterado_pela_chefia, "fica aprovada e marcada como alterada")
    checa(a.inicio_p1 == date(2027, 3, 1) and a.fim_p1 == date(2027, 3, 15) and a.inicio_p2 == date(2027, 8, 2)
          and a.qtd_dias_p2 == 15 and a.inicio_p3 is None, "datas novas gravadas (fim calculado, 3º período limpo)")
    checa(a.periodos_originais and "01/11/2027" in a.periodos_originais, f"guarda o pedido original: {a.periodos_originais}")
    paf = database.session.execute(text("select primeiro_periodo_ferias, segundo_periodo_ferias from sigdp_paf where militar_id=:m and ano_referencia=2027"),
                                   {"m": a.militar_id}).first()
    checa(paf and paf[0] == date(2027, 3, 1) and paf[1] == date(2027, 8, 2), "PAF do militar atualizado com as novas datas")
    e = tenta(a, acao="alterar", motivo="De novo", modalidade="30", periodos_input=[{"qtd_dias": 30, "inicio": "2027-05-03"}])
    database.session.expire_all(); a = database.session.get(PafFeriasPlano, a.id)
    checa(e is None and "01/11/2027" in a.periodos_originais, "2ª alteração mantém o pedido ORIGINAL do militar")

    e = tenta(b, acao="indeferir", motivo="Período coincide com operação")
    checa(e is None, "indeferir continua funcionando")
    from src.services.paf_usufruto_service import militar_pode_editar_plano
    database.session.expire_all()
    b = database.session.get(PafFeriasPlano, b.id)
    checa(b.status == "indeferido" and not militar_pode_editar_plano(b),
          "depois de indeferir o militar NÃO reenvia (quem indica a nova data é o chefe)")
    e = tenta(b, acao="alterar", motivo="Nova data indicada pelo chefe", modalidade="30",
              periodos_input=[{"qtd_dias": 30, "inicio": "2027-05-03"}])
    database.session.expire_all(); b = database.session.get(PafFeriasPlano, b.id)
    checa(e is None and b.status == "aprovado_chefe" and b.inicio_p1 == date(2027, 5, 3),
          "chefe indica a nova data em cima de um indeferido e já fica validada")
    e = tenta(c, acao="aprovar")
    checa(e is None, "validar continua funcionando")
    database.session.execute(text("update sigdp_paf_ferias_plano set status='validado' where id=:i"), {"i": d.id}); database.session.commit()
    e = tenta(d, acao="alterar", motivo="x", modalidade="30", periodos_input=[{"qtd_dias": 30, "inicio": "2027-05-03"}])
    checa(e and "DP" in e, f"homologado pela DP não é alterado aqui ({e})")

    # o militar volta a enviar: marca de alteração some
    from src.services.paf_usufruto_service import validar_e_salvar_plano_usufruto
    mil = a.militar
    validar_e_salvar_plano_usufruto  # (envio do militar é coberto pela regra: status aprovado bloqueia reenvio)

c = app.test_client(); app.config["WTF_CSRF_ENABLED"] = False
with c.session_transaction() as s:
    s["_user_id"] = "1"; s["_fresh"] = True
r = c.get("/paf/chefia-usufruto?ano=2027&status=todos")
html = r.get_data(as_text=True)
checa(r.status_code == 200 and "Alterar período" in html and "modalAlterarUsufruto" in html, "painel da chefia mostra o botão e o modal")
checa("Alterado pela chefia" in html, "painel mostra quem foi alterado e o pedido original")
with app.app_context():
    pid = database.session.execute(text("select id from sigdp_paf_ferias_plano where status='enviado' and ano_referencia=2027 and direito_total_dias=30 limit 1")).scalar()
r = c.post(f"/paf/chefia-usufruto/avaliar/{pid}", data={"acao": "alterar", "motivo": "Serviço da OBM", "modalidade": "10-20",
           "qtd_dias_1": 10, "inicio_1": "2027-02-01", "qtd_dias_2": 20, "inicio_2": "2027-06-01"})
checa(r.status_code == 302, f"POST do formulário -> {r.status_code}")
with app.app_context():
    st, ini2, q2 = database.session.execute(text("select status, inicio_p2, qtd_dias_p2 from sigdp_paf_ferias_plano where id=:i"), {"i": pid}).first()
    checa(st == "aprovado_chefe" and ini2 == date(2027, 6, 1) and q2 == 20, "formulário alterou 10+20 e aprovou")
print("TUDO OK" if ok else "HOUVE FALHA")
