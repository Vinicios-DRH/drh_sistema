"""Configuração de e-mail no banco + tela /admin/email + recuperação de senha.

GRAVA no banco (sigdp_email_config, sigdp_email_envio_log): use banco de teste.
Sobe um servidor SMTP falso em 127.0.0.1 (nenhum e-mail de verdade sai).
Rodar na raiz do drh_sistema:  ..\\venv\\Scripts\\python unificacao\\testes\\testar_email_config.py
"""
import base64, logging, os, socketserver, sys, threading, warnings
logging.disable(logging.CRITICAL); warnings.filterwarnings("ignore")
sys.path.insert(0, os.getcwd())
os.environ.setdefault("EMAIL_CONFIG_KEY", "chave-de-teste-" + "x" * 40)

from sqlalchemy import text
from src import app, database
import src.routes  # noqa
from src.models import User, PERFIL_MILITAR
from src.services import email_envio as ee

ok = True
def checa(cond, msg):
    global ok; ok &= bool(cond); print(("OK   " if cond else "FALHA"), msg)

# ---------------- servidor SMTP falso ----------------
RECEBIDOS, LOGINS = [], []
SENHA_CERTA = "senha-do-bm6"

class Smtp(socketserver.StreamRequestHandler):
    def w(self, s): self.wfile.write((s + "\r\n").encode())
    def handle(self):
        self.w("220 falso"); dados = None; rcpt = []
        while True:
            linha = self.rfile.readline()
            if not linha: return
            cmd = linha.decode().strip()
            up = cmd.upper()
            if up.startswith("EHLO"):
                self.w("250-falso"); self.w("250 AUTH PLAIN LOGIN")
            elif up.startswith("AUTH PLAIN"):
                partes = cmd.split(" ", 2)
                cred = partes[2] if len(partes) > 2 else (self.w("334 ") or self.rfile.readline().decode().strip())
                _, u, p = base64.b64decode(cred).decode().split("\x00")
                LOGINS.append(u)
                self.w("235 ok" if p == SENHA_CERTA else "535 5.7.139 Authentication unsuccessful, SmtpClientAuthentication is disabled for the Mailbox")
            elif up.startswith("AUTH LOGIN"):
                self.w("334 VXNlcm5hbWU6"); u = base64.b64decode(self.rfile.readline().strip()).decode()
                self.w("334 UGFzc3dvcmQ6"); p = base64.b64decode(self.rfile.readline().strip()).decode()
                LOGINS.append(u); self.w("235 ok" if p == SENHA_CERTA else "535 5.7.139 Authentication unsuccessful")
            elif up.startswith("MAIL"): self.w("250 ok")
            elif up.startswith("RCPT"): rcpt.append(cmd); self.w("250 ok")
            elif up == "DATA":
                self.w("354 manda"); corpo = []
                while True:
                    l = self.rfile.readline()
                    if l in (b".\r\n", b".\n", b""): break
                    corpo.append(l)
                RECEBIDOS.append((rcpt, b"".join(corpo).decode("utf-8", "replace"))); rcpt = []
                self.w("250 aceito")
            elif up == "QUIT": self.w("221 tchau"); return
            else: self.w("250 ok")

srv = socketserver.ThreadingTCPServer(("127.0.0.1", 0), Smtp); srv.daemon_threads = True
PORTA = srv.server_address[1]
threading.Thread(target=srv.serve_forever, daemon=True).start()

app.config["TESTING"] = True; app.config["WTF_CSRF_ENABLED"] = False
q = lambda sql, **p: database.session.execute(text(sql), p).scalar()

with app.app_context():
    ee.garantir_tabelas()
    database.session.execute(text("delete from sigdp_email_config"))
    database.session.execute(text("delete from sigdp_email_envio_log"))
    database.session.commit()
    militar = User.query.filter(User.tipo_perfil == PERFIL_MILITAR, User.funcao_user_id == 12,
                                User.email.like("%@%")).first()
    cpf_militar, email_militar = militar.cpf, militar.email

super_c = app.test_client()
with super_c.session_transaction() as s:
    s["_user_id"] = "1"; s["_fresh"] = True
comum = app.test_client()
with comum.session_transaction() as s:
    s["_user_id"] = "30"; s["_fresh"] = True

r = super_c.get("/admin/email"); h = r.get_data(as_text=True)
checa(r.status_code == 200 and "Configuração de e-mail" in h and "Ainda não configurado" in h, "tela abre para o super usuário")
r = comum.get("/admin/email")
checa(r.status_code == 403 or "acesso-negado" in (r.headers.get("Location") or ""), "usuário comum não abre a tela")
r = comum.post("/admin/email", data={"metodo": "smtp"})
checa(r.status_code == 403 or "acesso-negado" in (r.headers.get("Location") or ""), "usuário comum não salva")
r = comum.post("/admin/email/teste", data={"para": "a@b.com"})
checa(r.status_code == 403 or "acesso-negado" in (r.headers.get("Location") or ""), "usuário comum não dispara teste")

form = {"metodo": "smtp", "smtp_host": "127.0.0.1", "smtp_porta": str(PORTA), "seguranca": "nenhuma",
        "autenticacao": "senha", "usuario": "bm6@cbm.am.gov.br", "senha": "senha-errada",
        "remetente_email": "bm6@cbm.am.gov.br", "remetente_nome": "CBMAM | DP", "timeout": "10"}
super_c.post("/admin/email", data=form)
with app.app_context():
    cript = q("select senha_cript from sigdp_email_config where id=1")
    checa(cript and "senha-errada" not in cript and ee.descriptografar(cript) == "senha-errada",
          "senha gravada criptografada (e só abre com a chave)")
h = super_c.get("/admin/email").get_data(as_text=True)
checa("senha-errada" not in h and "gravada" in h, "a tela não devolve a senha")

r = super_c.post("/admin/email/teste", data={"para": "destino@teste.local"}, follow_redirects=True)
h = r.get_data(as_text=True)
checa("Falhou" in h and "5.7.139" in h and "SMTP AUTH" in h, "senha errada: erro aparece na tela com a dica do Microsoft 365")

form2 = dict(form); form2["senha"] = ""   # vazio = mantém
super_c.post("/admin/email", data=form2)
with app.app_context():
    checa(ee.descriptografar(q("select senha_cript from sigdp_email_config where id=1")) == "senha-errada",
          "salvar com senha vazia mantém a senha atual")
form2["senha"] = SENHA_CERTA
super_c.post("/admin/email", data=form2)

n = len(RECEBIDOS)
r = super_c.post("/admin/email/teste", data={"para": "destino@teste.local"}, follow_redirects=True)
checa("E-mail de teste enviado" in r.get_data(as_text=True) and len(RECEBIDOS) == n + 1
      and "destino@teste.local" in RECEBIDOS[-1][0][0] and LOGINS[-1] == "bm6@cbm.am.gov.br",
      "botão de teste envia pelo SMTP com a conta bm6")
checa("From: \"CBMAM | DP\" <bm6@cbm.am.gov.br>" in RECEBIDOS[-1][1] or "From: CBMAM | DP <bm6@cbm.am.gov.br>" in RECEBIDOS[-1][1],
      "remetente é o configurado")

# --- recuperação de senha do militar (/login-militar -> esqueci a senha) ---
publico = app.test_client()
n = len(RECEBIDOS)
r = publico.post("/esqueci-senha-militar", data={"cpf": cpf_militar}, follow_redirects=False)
checa(r.status_code == 302 and len(RECEBIDOS) == n + 1 and email_militar.lower() in RECEBIDOS[-1][0][0].lower(),
      "esqueci a senha do militar manda e-mail para o e-mail da conta")
corpo = RECEBIDOS[-1][1]
checa("resetar-senha/" in corpo.replace("=\r\n", "").replace("=\n", ""), "e-mail traz o link de redefinição")

# falha não fica mais silenciosa
with app.app_context():
    database.session.execute(text("update sigdp_email_config set smtp_porta=1 where id=1")); database.session.commit()
publico.post("/esqueci-senha-militar", data={"cpf": cpf_militar})
with app.app_context():
    ult = database.session.execute(text(
        "select finalidade, ok, erro from sigdp_email_envio_log order by id desc limit 1")).first()
    checa(ult and ult[0] == "reset_senha_militar" and not ult[1] and "Não conectou" in (ult[2] or ""),
          "falha de envio fica registrada no log")
    total = q("select count(*) from sigdp_email_envio_log")
h = super_c.get("/admin/email").get_data(as_text=True)
checa("Últimos envios" in h and "falhou" in h and "enviado" in h and "reset_senha_militar" in h,
      f"tela mostra os últimos envios ({total} no log)")

# gateway antigo: resposta ok=false agora é erro (antes passava como enviado)
class Resp:
    status_code = 200; text = "{}"
    def json(self): return {"ok": False, "error": "SMTP Error: teste"}
orig = ee.requests.get; ee.requests.get = lambda *a, **k: Resp()
with app.app_context():
    database.session.execute(text("update sigdp_email_config set metodo='gateway' where id=1")); database.session.commit()
    try:
        ee.enviar_email("x@teste.local", "a", "<p>a</p>", finalidade="t"); falhou = False
    except ee.EmailErro as e:
        falhou = "SMTP Error: teste" in str(e)
    checa(falhou, "gateway antigo com ok=false vira erro (antes era ignorado)")
ee.requests.get = orig

# chave errada: avisa em vez de quebrar
with app.app_context():
    database.session.execute(text("update sigdp_email_config set metodo='smtp', smtp_porta=:p where id=1"), {"p": PORTA})
    database.session.commit()
os.environ["EMAIL_CONFIG_KEY"] = "outra-chave"
r = super_c.post("/admin/email/teste", data={"para": "destino@teste.local"}, follow_redirects=True)
checa("Salve a senha de novo" in r.get_data(as_text=True), "chave trocada: mensagem clara")
del os.environ["EMAIL_CONFIG_KEY"]
h = super_c.get("/admin/email").get_data(as_text=True)
checa("Falta a chave de criptografia" in h, "sem a chave: tela avisa")

srv.shutdown()
print("\nTUDO OK" if ok else "\nHOUVE FALHAS")
sys.exit(0 if ok else 1)
