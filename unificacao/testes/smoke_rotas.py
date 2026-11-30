"""Smoke test: GET em toda rota sem parâmetro, logado como alguns perfis."""
import json, logging, os, sys, warnings
logging.disable(logging.CRITICAL); warnings.filterwarnings("ignore")
sys.path.insert(0, os.getcwd())
from src import app
import src.routes  # noqa
app.config["TESTING"] = True; app.config["WTF_CSRF_ENABLED"] = False
usuarios = [int(x) for x in sys.argv[1].split(",")]
saida = sys.argv[2]
regras = sorted({r.rule for r in app.url_map.iter_rules()
                 if "GET" in r.methods and not r.arguments and not r.rule.startswith("/static")
                 and "logout" not in r.rule and "sair" not in r.rule})
res = {}
for uid in usuarios:
    c = app.test_client()
    with c.session_transaction() as s:
        s["_user_id"] = str(uid); s["_fresh"] = True
    for rota in regras:
        try:
            r = c.get(rota)
            res[f"{uid} {rota}"] = r.status_code
        except Exception as e:
            res[f"{uid} {rota}"] = "EXC " + type(e).__name__ + ": " + str(e)[:200]
json.dump(res, open(saida, "w"), indent=0, ensure_ascii=False)
from collections import Counter
print(len(regras), "rotas", Counter(str(v)[:3] for v in res.values()))
