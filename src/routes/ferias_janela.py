"""Tela do super usuário para configurar a janela de alteração de férias
(padrão de todo mês e exceções de um mês só)."""
from datetime import datetime

from flask import abort, flash, redirect, render_template, request, url_for
from flask_login import current_user, login_required

from src import app
from src.authz import is_super
from src.services.ferias_janela_service import (
    historico_janela,
    janela_atual,
    listar_excecoes,
    nome_mes,
    obter_padrao,
    remover_excecao,
    salvar_excecao,
    salvar_padrao,
)


def _so_super():
    if not is_super():
        abort(403)


@app.route("/ferias/janela", methods=["GET"])
@login_required
def ferias_janela():
    _so_super()
    return render_template(
        "ferias_janela.html",
        janela=janela_atual(),
        padrao=obter_padrao(),
        excecoes=listar_excecoes(),
        historico=historico_janela(),
        nome_mes=nome_mes,
    )


@app.route("/ferias/janela/padrao", methods=["POST"])
@login_required
def ferias_janela_padrao():
    _so_super()
    inicio = request.form.get("dia_inicio", type=int)
    fim = request.form.get("dia_fim", type=int)
    try:
        salvar_padrao(dia_inicio=inicio, dia_fim=fim, user_id=current_user.id)
        flash(f"Janela padrão salva: dia {inicio} a {fim} de cada mês.", "success")
    except ValueError as e:
        flash(str(e), "warning")
    return redirect(url_for("ferias_janela"))


@app.route("/ferias/janela/excecao", methods=["POST"])
@login_required
def ferias_janela_excecao():
    _so_super()
    inicio = request.form.get("dia_inicio", type=int)
    fim = request.form.get("dia_fim", type=int)
    try:
        mes_ref = datetime.strptime((request.form.get("mes") or "").strip(), "%Y-%m")
    except ValueError:
        flash("Informe o mês da exceção.", "warning")
        return redirect(url_for("ferias_janela"))
    try:
        salvar_excecao(ano=mes_ref.year, mes=mes_ref.month, dia_inicio=inicio, dia_fim=fim,
                       motivo=request.form.get("motivo"), user_id=current_user.id)
        flash(f"Exceção salva: em {nome_mes(mes_ref.year, mes_ref.month)}, dia {inicio} a {fim}.", "success")
    except ValueError as e:
        flash(str(e), "warning")
    return redirect(url_for("ferias_janela"))


@app.route("/ferias/janela/excecao/<int:excecao_id>/remover", methods=["POST"])
@login_required
def ferias_janela_excecao_remover(excecao_id):
    _so_super()
    try:
        nome = remover_excecao(excecao_id, current_user.id)
        flash(f"Exceção de {nome} removida: o mês volta à janela padrão.", "success")
    except ValueError as e:
        flash(str(e), "warning")
    return redirect(url_for("ferias_janela"))
