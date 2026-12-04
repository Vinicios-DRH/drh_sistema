"""Listar e adicionar OBMs pelo SIGDP.

A tabela `obm` é a do SIGA (os dois sistemas rodam no mesmo banco), então
uma OBM criada aqui aparece no SIGA na hora, e vice-versa: não existe
cadastro paralelo de OBM no SIGDP. Sigla e nome são únicos no SIGA; a
checagem é feita aqui, sem diferenciar maiúsculas, antes de gravar.
"""
from __future__ import annotations

import re

from flask import Blueprint, flash, redirect, render_template, url_for
from flask_login import login_required
from sqlalchemy import func, or_

from src import database as db
from src.decorators.control import checar_ocupacao
from src.forms import FormObm
from src.models import MilitarObmFuncao, Obm

bp_admin_obms = Blueprint("admin_obms", __name__, url_prefix="/admin/obms")


def _limpar(valor: str | None) -> str:
    return re.sub(r"\s+", " ", (valor or "")).strip()


def _ja_existe(sigla: str, nome: str):
    """OBM que já usa esta sigla ou este nome (em sigla ou nome)."""
    valores = {sigla.upper(), nome.upper()}
    return (
        db.session.query(Obm)
        .filter(or_(func.upper(Obm.sigla).in_(valores),
                    func.upper(Obm.nomeObm).in_(valores)))
        .first()
    )


@bp_admin_obms.route("/", methods=["GET", "POST"])
@login_required
@checar_ocupacao("SUPER USER")
def index():
    form = FormObm()

    if form.validate_on_submit():
        sigla = _limpar(form.sigla.data).upper()
        nome = _limpar(form.nome.data) or sigla
        existente = _ja_existe(sigla, nome)
        if existente:
            flash(f"Já existe a OBM {existente.sigla} com essa sigla ou nome.",
                  "alert-danger")
        else:
            obm = Obm(
                sigla=sigla,
                nomeObm=nome,
                cidade=_limpar(form.cidade.data) or None,
                endereco=_limpar(form.endereco.data) or None,
            )
            db.session.add(obm)
            db.session.commit()
            flash(f"OBM {obm.sigla} adicionada.", "alert-success")
            return redirect(url_for("admin_obms.index"))

    obms = db.session.query(Obm).order_by(Obm.sigla.asc()).all()

    # Efetivo pelo vínculo ativo de OBM/função do SIGDP (data_fim vazia).
    efetivo = dict(
        db.session.query(MilitarObmFuncao.obm_id,
                         func.count(func.distinct(MilitarObmFuncao.militar_id)))
        .filter(MilitarObmFuncao.data_fim.is_(None))
        .group_by(MilitarObmFuncao.obm_id)
        .all()
    )

    return render_template(
        "admin/obms.html", hide_navbar=True,
        form=form, obms=obms, efetivo=efetivo,
    )
