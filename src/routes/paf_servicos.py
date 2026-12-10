"""Painel do super usuário para abrir e fechar os serviços do PAF de cada ano
(meses de pagamento, datas de usufruto e validação da chefia)."""
from datetime import datetime

from flask import abort, flash, redirect, render_template, request, url_for
from flask_login import current_user, login_required

from src import app
from src.authz import is_super
from src.services.paf_servicos_service import (
    SERVICOS_PAF,
    alterar_servico_paf,
    ano_paf_padrao,
    anos_servicos_paf,
    historico_servicos,
    situacao_servicos,
)


def _so_super():
    if not is_super():
        abort(403)


@app.route("/paf/servicos", methods=["GET"])
@login_required
def paf_servicos():
    _so_super()
    ano = request.args.get("ano", type=int) or ano_paf_padrao()
    anos = anos_servicos_paf()
    if ano not in anos:
        anos = sorted(set(anos) | {ano}, reverse=True)
    return render_template(
        "paf/paf_servicos.html",
        ano=ano,
        anos=anos,
        servicos=situacao_servicos(ano),
        historico=historico_servicos(ano),
        nomes_servicos={k: v["nome"] for k, v in SERVICOS_PAF.items()},
    )


@app.route("/paf/servicos/alterar", methods=["POST"])
@login_required
def paf_servicos_alterar():
    _so_super()
    ano = request.form.get("ano", type=int)
    servico = (request.form.get("servico") or "").strip()
    aberto = request.form.get("acao") == "abrir"
    fecha_em = None
    fecha_em_txt = (request.form.get("fecha_em") or "").strip()
    if aberto and fecha_em_txt:
        try:
            fecha_em = datetime.strptime(fecha_em_txt, "%Y-%m-%dT%H:%M")
        except ValueError:
            flash("Data/hora do prazo inválida.", "warning")
            return redirect(url_for("paf_servicos", ano=ano))
    try:
        alterar_servico_paf(servico=servico, ano=ano, aberto=aberto, fecha_em=fecha_em, user_id=current_user.id)
    except ValueError as e:
        flash(str(e), "warning")
        return redirect(url_for("paf_servicos", ano=ano))

    nome = SERVICOS_PAF[servico]["nome"]
    if not aberto:
        flash(f"{nome} do PAF {ano}: FECHADO.", "success")
    elif fecha_em:
        flash(f"{nome} do PAF {ano}: ABERTO até {fecha_em.strftime('%d/%m/%Y %H:%M')}.", "success")
    else:
        flash(f"{nome} do PAF {ano}: ABERTO (sem prazo, até você fechar).", "success")
    return redirect(url_for("paf_servicos", ano=ano))
