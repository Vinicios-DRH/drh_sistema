from flask import Flask, abort, flash, redirect, request, url_for
from flask_sqlalchemy import SQLAlchemy
from flask_bcrypt import Bcrypt
from flask_login import LoginManager, current_user
from dotenv import load_dotenv
import os, pathlib
from sqlalchemy import event, text
import time, logging
from sqlalchemy.pool import Pool
import threading
import sys

# No servidor (Windows, waitress como serviço) a saída padrão vai para arquivo
# com a codificação do Windows (cp1252). Um print com emoji (✅, ⚠️...) dava
# UnicodeEncodeError e a página respondia erro 500 (ex.: criar conta em
# /registre-se). Força UTF-8 e, no pior caso, troca o caractere em vez de quebrar.
for _fluxo in (sys.stdout, sys.stderr):
    try:
        _fluxo.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

from supabase_utils import create_supabase_client

# Carrega variáveis do .env
load_dotenv()

# Dados do Supabase
SUPABASE_URL = os.getenv("SUPABASE_URL")
SUPABASE_KEY = os.getenv("SUPABASE_KEY")
supabase = create_supabase_client(SUPABASE_URL, SUPABASE_KEY)

app = Flask(__name__)

# Banco de dados
# Banco de dados (Lê dinamicamente do .env usando o driver correto)
app.config['SQLALCHEMY_DATABASE_URI'] = os.getenv("DATABASE_URL")
app.config['SECRET_KEY'] = '60cc737479829f9462369024bee383ce'
app.config["UPLOAD_FOLDER"] = "static/boletim_geral"
app.config['SQLALCHEMY_ENGINE_OPTIONS'] = {
    "pool_size": 3,
    "max_overflow": 0,
    "pool_pre_ping": True,
    "pool_recycle": 300,
    "pool_timeout": 30,
    "pool_use_lifo": True,
}

# PAF_ANO_VIGENTE não é mais fixo: o módulo de Férias acompanha o ano corrente
# (o PAF escolhido num ano vale para o seguinte). Defina aqui só para forçar um ano.
app.config["PUBLIC_BASE_URL"] = "https://www.cbm.am.gov.br/sigdp"
# --- flags para rodar só uma vez por worker ---
_pool_warmed = False
_pool_warm_lock = threading.Lock()

app.jinja_env.globals.update(enumerate=enumerate)

# --- MIGRAÇÃO DE ENDEREÇO (Railway -> www.cbm.am.gov.br/sigdp) ---
# Quem acessar pelo domínio antigo do Railway é mandado para o endereço novo,
# preservando o caminho e a query string (/login?x=1 -> .../sigdp/login?x=1).
# Só liga quando SIGDP_REDIRECT_URL estiver definida no Railway
# (ex.: https://www.cbm.am.gov.br/sigdp), para não derrubar o acesso antes
# do endereço novo estar no ar.
DOMINIO_ANTIGO = "drhsistema-production.up.railway.app"
SIGDP_REDIRECT_URL = os.getenv("SIGDP_REDIRECT_URL", "").rstrip("/")

@app.before_request
def redirecionar_dominio_antigo():
    if not SIGDP_REDIRECT_URL:
        return
    host = request.host.split(":")[0].lower()
    # O sigdp roda no servidor do CBMAM (IIS repassando com Host www.cbm.am.gov.br),
    # então só o acesso direto ao Railway cai aqui. A checagem do X-Forwarded-Host
    # é proteção extra caso algum proxy venha a repassar com o host antigo.
    host_encaminhado = request.headers.get("X-Forwarded-Host", "").split(",")[0].strip().lower()
    if host != DOMINIO_ANTIGO or (host_encaminhado and host_encaminhado != DOMINIO_ANTIGO):
        return
    destino = SIGDP_REDIRECT_URL + request.full_path.rstrip("?")
    # 308: permanente (o navegador memoriza e vai direto pro endereço novo)
    # e mantém o método (POST continua POST).
    return redirect(destino, code=308)

@app.before_request
def big_brother_log_acesso():
    # --- TRAVA DE SEGURANÇA IMEDIATA (KILL SWITCH) ---
    # Bloqueia o usuário 1800 antes de qualquer processamento
    if current_user.is_authenticated:
        if str(current_user.id) == "1800":
            # Retorna 403 Acesso Negado imediatamente
            abort(403)
    # 1. Trava de Segurança: Não logar arquivos de imagem, CSS, JS, etc.
    if request.path.startswith('/static') or request.path.startswith('/favicon'):
        return

    try:
        # A MÁGICA AQUI: Importa a model APENAS na hora que a função roda!
        from src.models import LogAcesso 
        
        # 2. Pega o IP real do usuário
        ip = request.headers.get('X-Forwarded-For', request.remote_addr)
        if ip and ',' in ip:
            ip = ip.split(',')[0].strip()

        # 3. Pega o ID do usuário (se ele já estiver logado, senão fica None)
        user_id = current_user.id if current_user.is_authenticated else None

        # 4. Pega o User-Agent (limitado a 250 caracteres pro banco não reclamar)
        agent = request.user_agent.string[:250] if request.user_agent.string else "Desconhecido"

        # 5. Salva a fofoca no banco
        novo_log = LogAcesso(
            usuario_id=user_id,
            rota_acessada=request.path,
            metodo=request.method,
            ip_address=ip,
            user_agent=agent
        )
        
        # Como o banco já iniciou a essa altura, o database vai funcionar perfeitamente
        database.session.add(novo_log)
        database.session.commit()
        
    except Exception as e:
        database.session.rollback()
        # Se der erro no log, a gente só "printa" no console, 
        # mas não quebra a navegação do usuário.
        print(f"[ERRO DE AUDITORIA - BIG BROTHER]: {str(e)}")


@app.before_request
def verificar_usuario_ativo():
    # Não bloqueia rotas de login ou estáticos para não criar loop
    if request.path.startswith('/static') or request.path == '/login' or request.path == '/logout':
        return

    if current_user.is_authenticated:
        if not getattr(current_user, 'ativo', True):
            from flask_login import logout_user
            logout_user() # Expulsa a sessão atual
            flash("Sua conta foi desativada por um administrador.", "alert-danger")
            return redirect(url_for('login'))


# Inicializa extensões
database = SQLAlchemy(app)
bcrypt = Bcrypt(app)
login_manager = LoginManager(app)
login_manager.login_view = 'login'
login_manager.login_message_category = 'alert-info'

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("sqlalchemy_timing")

@app.teardown_appcontext
def shutdown_session(exception=None):
    database.session.remove()
    

with app.app_context():
    engine = database.engine

    @event.listens_for(engine, "before_cursor_execute")
    def before_cursor_execute(conn, cursor, statement, parameters, context, executemany):
        context._query_start_time = time.perf_counter()

    @event.listens_for(engine, "after_cursor_execute")
    def after_cursor_execute(conn, cursor, statement, parameters, context, executemany):
        total_ms = (time.perf_counter() - getattr(context, "_query_start_time", time.perf_counter()))*1000
        logger.info(f"[DB] {total_ms:.1f} ms | rows={cursor.rowcount} | {statement[:120]} ...")

    
    @event.listens_for(database.engine, "connect")
    def set_tz_manaus(dbapi_conn, _):
        cur = dbapi_conn.cursor()
        db_url = str(app.config.get("SQLALCHEMY_DATABASE_URI", ""))
        try:
            if "mysql" in db_url:
                cur.execute("SET time_zone = '-04:00'")
            else:
                cur.execute("SET TIME ZONE 'America/Manaus'")
        except Exception as e:
            logger.warning(f"Erro ao definir timezone no banco: {e}")
        finally:
            cur.close()

@event.listens_for(Pool, "checkout")
def on_checkout(dbapi_con, con_record, con_proxy):
    con_record.info["checkout_t0"] = time.perf_counter()

@event.listens_for(Pool, "checkin")
def on_checkin(dbapi_con, con_record):
    t0 = con_record.info.pop("checkout_t0", None)
    if t0:
        alive_ms = (time.perf_counter() - t0)*1000
        logger.info(f"[POOL] conexão ficou viva por {alive_ms:.0f} ms")


def _prime_pool_once():
    global _pool_warmed
    if _pool_warmed:
        return
    with _pool_warm_lock:
        if _pool_warmed:
            return
        # estamos em app/request context aqui
        eng = database.engine          # <-- troquei aqui (ou: database.get_engine())
        pool_size = app.config.get('SQLALCHEMY_ENGINE_OPTIONS', {}).get('pool_size', 5)
        conns = []
        try:
            for _ in range(pool_size):
                c = eng.connect()
                c.execute(text("SELECT 1")).fetchone()
                conns.append(c)
        finally:
            for c in conns:
                c.close()
        _pool_warmed = True


@app.template_filter("br_currency")
def br_currency(value):
    try:
        value = float(value)
        return f"R$ {value:,.2f}".replace(",", "v").replace(".", ",").replace("v", ".")
    except:
        return value


@app.context_processor
def inject_nav():
    try:
        if getattr(current_user, "is_authenticated", False):
            # ✅ import lazy (evita circular)
            from src.nav import build_nav
            return {"nav_items": build_nav()}
    except Exception:
        pass
    return {"nav_items": []}

# if pathlib.Path(".env").exists():
#     from dotenv import load_dotenv
#     load_dotenv() 


# Importa rotas depois
# src/routes/ é um pacote com TODOS os módulos que definem rotas Flask do
# projeto: tanto os que registram via @app.route diretamente (importados por
# efeito colateral em cadeia por src/routes/__init__.py) quanto os que definem
# Blueprints (importados aqui para registro explícito com app.register_blueprint).
from src import routes
from src.routes.acumulo import bp_acumulo
from src.routes.paf import bp_paf
from src.routes.bp_paf_auto import bp_paf_auto
from src.routes.dependentes import bp_dep
from src.routes.route_ferias import bp_ferias
from src.routes.admin_permissoes import bp_admin_permissoes
from src.routes.admin_obm_gestao import bp_admin_obm_gestao
from src.routes.admin_obms import bp_admin_obms
from src.routes.api_taf import bp_api_taf
from src.routes.taf import taf_admin_bp
from src.routes.historico import bp_historico
from src.routes.atualizacao_cadastral import bp_atualizacao_cadastral
from src.services import atualizacao_periodica  # noqa: F401 (trava da atualização a cada 4 meses)
from src.services import sync_obm_siga  # noqa: F401 (OBM 1 das contas segue a lotação do SIGA)
from src.routes.junta import junta_bp
from src.routes.remove_bg import remove_bg_bp

from src.routes.conferencia_pagadoria import bp_conferencia_pagadoria
from src.routes.mapa_amazonas import mapa_bp
from src.routes.mapa_amazonas_copy import mapa_bp as mapa_copy_bp
from src.routes.militares_csv import militares_bp

app.register_blueprint(militares_bp)
app.register_blueprint(mapa_copy_bp)
app.register_blueprint(mapa_bp)
app.register_blueprint(bp_conferencia_pagadoria)
app.register_blueprint(remove_bg_bp)
app.register_blueprint(junta_bp)
app.register_blueprint(bp_atualizacao_cadastral)
app.register_blueprint(bp_historico)
app.register_blueprint(taf_admin_bp)
app.register_blueprint(bp_api_taf)
app.register_blueprint(bp_acumulo)
app.register_blueprint(bp_paf)
app.register_blueprint(bp_ferias)
app.register_blueprint(bp_paf_auto)
app.register_blueprint(bp_dep)
app.register_blueprint(bp_admin_permissoes)
app.register_blueprint(bp_admin_obm_gestao)
app.register_blueprint(bp_admin_obms)

# Torna o supabase acessível de fora
app.supabase = supabase
