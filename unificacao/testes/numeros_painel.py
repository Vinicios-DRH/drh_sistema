"""Números dos painéis do SIGDP (para comparar antes/depois de uma migração).
Uso: python unificacao/testes/numeros_painel.py saida.json"""
import json, logging, os, sys, warnings
logging.disable(logging.CRITICAL); warnings.filterwarnings("ignore")
sys.path.insert(0, os.getcwd())
from src import app
import src.routes  # noqa
from src.querys import obter_estatisticas_militares, efetivo_oficiais_por_obm
from src.routes.helpers import _estatisticas_operacional_capital


def limpa(v):
    if isinstance(v, dict):
        return {str(k): limpa(x) for k, x in v.items()}
    if isinstance(v, (list, tuple)):
        return [limpa(x) for x in v]
    if isinstance(v, (int, float, str)) or v is None:
        return v
    return str(v)


with app.test_request_context("/"):
    from flask_login import login_user
    from src.models import User
    from src import database
    login_user(database.session.get(User, 1))
    dados = {
        "estatisticas": limpa(obter_estatisticas_militares()),
        "oficiais_por_obm": limpa(efetivo_oficiais_por_obm()),
        "operacional_capital": limpa(_estatisticas_operacional_capital({})),
    }
json.dump(dados, open(sys.argv[1], "w", encoding="utf-8"), ensure_ascii=False, indent=1, sort_keys=True, default=str)
print("ok", sys.argv[1])
