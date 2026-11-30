"""SIGDP no sistema unificado: serviço do SIGA, publicado em /sigdp.

Uso local e no servidor (atrás do IIS):
    python wsgi_unificado.py          # http://127.0.0.1:5001/sigdp/

O IIS (ou o portal local) repassa /sigdp/* para cá. Os cookies do SIGDP têm
nome e caminho próprios para não se misturarem com os do SIGA no mesmo
endereço.
"""
import os
import sys

PROJECT_DIR = os.path.dirname(os.path.abspath(__file__))
if PROJECT_DIR not in sys.path:
    sys.path.insert(0, PROJECT_DIR)
os.chdir(PROJECT_DIR)

from waitress import serve  # noqa: E402
from werkzeug.exceptions import NotFound  # noqa: E402
from werkzeug.middleware.dispatcher import DispatcherMiddleware  # noqa: E402
from werkzeug.middleware.proxy_fix import ProxyFix  # noqa: E402

from src import app  # noqa: E402

PREFIXO = "/sigdp"
app.config.update(
    APPLICATION_ROOT=PREFIXO,
    SESSION_COOKIE_NAME="sigdp_session",
    SESSION_COOKIE_PATH=PREFIXO,
    REMEMBER_COOKIE_NAME="sigdp_remember",
    REMEMBER_COOKIE_PATH=PREFIXO,
)

flask_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1, x_prefix=1)
application = DispatcherMiddleware(NotFound(), {PREFIXO: flask_app})

if __name__ == "__main__":
    porta = int(os.environ.get("SIGDP_PORT", 5001))
    print(f"SIGDP rodando em http://127.0.0.1:{porta}{PREFIXO}/")
    serve(application, host="127.0.0.1", port=porta, threads=8)
