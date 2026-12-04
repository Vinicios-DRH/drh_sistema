"""Painel do PAF — datas de usufruto: quem mandou para a chefia, quem foi
indeferido, quem ainda não preencheu, com o percentual sobre o efetivo total
(militares + civis) e o telefone para contato.

Só super usuário e DRH (funcao_user: DRH, DIRETOR DRH, CHEFE DRH).
A tela busca `/paf/painel-usufruto/dados` a cada 10 s (ver
services/painel_usufruto_service.py para o que mantém isso leve).
"""
from flask import abort, render_template, request
from flask_login import current_user, login_required

from src import app
from src.authz import is_super
from src.services.paf_usufruto_service import ano_usufruto_padrao
from src.services.painel_usufruto_service import ROTULOS, dados_painel

FUNCOES_DRH = {5, 7, 13}  # DRH, DIRETOR DRH, CHEFE DRH (sigdp_funcao_user)
INTERVALO_SEGUNDOS = 10


def pode_ver_painel_usufruto() -> bool:
    if not getattr(current_user, "is_authenticated", False):
        return False
    if is_super():
        return True
    if int(getattr(current_user, "funcao_user_id", 0) or 0) in FUNCOES_DRH:
        return True
    ocupacao = (getattr(getattr(current_user, "funcao_user", None), "ocupacao", "") or "").upper()
    return "DRH" in ocupacao


def _ano() -> int:
    ano = request.args.get("ano", type=int)
    padrao = ano_usufruto_padrao()
    return ano if ano and padrao - 5 <= ano <= padrao + 1 else padrao


@app.route("/paf/painel-usufruto", methods=["GET"])
@login_required
def painel_usufruto():
    if not pode_ver_painel_usufruto():
        abort(403)
    ano = _ano()
    padrao = ano_usufruto_padrao()
    return render_template(
        "paf/painel_usufruto.html",
        ano=ano, anos=list(range(padrao + 1, padrao - 3, -1)),
        rotulos=ROTULOS, intervalo=INTERVALO_SEGUNDOS,
        pode_lancar=is_super(),  # super usuário lança as datas em nome do militar
    )


@app.route("/paf/painel-usufruto/dados", methods=["GET"])
@login_required
def painel_usufruto_dados():
    if not pode_ver_painel_usufruto():
        abort(403)
    pacote = dados_painel(_ano())
    if request.if_none_match and pacote.versao in request.if_none_match:
        resp = app.response_class(status=304)
    elif "gzip" in (request.headers.get("Accept-Encoding") or "").lower():
        resp = app.response_class(pacote.gzip, mimetype="application/json")
        resp.headers["Content-Encoding"] = "gzip"
    else:
        resp = app.response_class(pacote.json, mimetype="application/json")
    resp.set_etag(pacote.versao)
    resp.vary.add("Accept-Encoding")
    # private: o IIS/proxy não guarda; o navegador revalida sempre
    resp.headers["Cache-Control"] = "private, max-age=0, must-revalidate"
    return resp
