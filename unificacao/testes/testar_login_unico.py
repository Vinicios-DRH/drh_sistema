"""Login único: senha gravada pelo SIGDP vai para a conta do SIGA e o login confere com ela."""
import logging, os, sys, warnings
logging.disable(logging.CRITICAL); warnings.filterwarnings("ignore")
sys.path.insert(0, os.getcwd())
from sqlalchemy import text
from src import app, database, bcrypt
import src.routes  # noqa
from src.models import User, UsuarioSiga
app.config["TESTING"] = True; app.config["WTF_CSRF_ENABLED"] = False
ok = True
def checa(cond, msg):
    global ok; ok &= bool(cond); print(("OK   " if cond else "FALHA"), msg)

with app.app_context():
    # 1) perfil ligado a conta do SIGA
    u = database.session.get(User, 30)
    checa(u.usuario_id is not None, f"perfil 30 ligado à conta SIGA {u.usuario_id}")
    u.senha = bcrypt.generate_password_hash("Teste@123").decode()
    database.session.commit()
    h = database.session.execute(text("select senha_hash from usuario where id=:i"), {"i": u.usuario_id}).scalar()
    checa(bcrypt.check_password_hash(h, "Teste@123"), "senha nova gravada na conta do SIGA")
    checa(database.session.execute(text("select senha from sigdp_user where id=30")).scalar() is None,
          "SIGDP não guarda cópia da senha")
    cpf = u.cpf
    # 2) pessoa com ficha no SIGA e sem conta: a conta do SIGA nasce
    sem = database.session.execute(text(
        "select su.id from sigdp_user su join servidor_publico sp on sp.cpf = su.cpf_norm "
        "left join usuario us on us.servidor_publico_id = sp.id where su.usuario_id is null and us.id is null limit 1")).scalar()
    if sem:
        u2 = database.session.get(User, sem)
        u2.senha = bcrypt.generate_password_hash("Outra@123").decode()
        database.session.commit()
        checa(u2.usuario_id is not None, f"perfil {sem}: conta do SIGA criada ({u2.usuario_id})")
        h2 = database.session.execute(text("select senha_hash from usuario where id=:i"), {"i": u2.usuario_id}).scalar()
        checa(bcrypt.check_password_hash(h2, "Outra@123"), "senha da conta nova confere")
    # 3) sem ficha no SIGA (externo): senha fica no SIGDP
    ext = User(nome="TESTE EXTERNO", cpf="000.000.001-91", senha=bcrypt.generate_password_hash("Ext@1234").decode(),
               funcao_user_id=14, tipo_perfil="EXTERNO", ativo=True)
    database.session.add(ext); database.session.commit()
    checa(ext.usuario_id is None and ext.senha_local, "externo: senha guardada no SIGDP")
    checa(bcrypt.check_password_hash(ext.senha, "Ext@1234"), "externo: senha confere")
    database.session.delete(ext); database.session.commit()

c = app.test_client()
r = c.post("/login", data={"cpf": cpf, "senha": "Teste@123", "botao_submit_login": "Entrar"})
checa(r.status_code == 302, f"login com a senha do SIGA -> {r.status_code} {r.headers.get('Location')}")
c2 = app.test_client()
r = c2.post("/login", data={"cpf": cpf, "senha": "Errada@123", "botao_submit_login": "Entrar"})
checa(r.status_code == 200, "senha errada é recusada")
print("TUDO OK" if ok else "HOUVE FALHA")
