"""Painel do super usuário: quem tem direito a 40 dias de férias (20 + 20).

A lista fica em `sigdp_ferias_40_dias` e é a fonte única do PAF e do módulo
de Férias. Nada é apagado: remover só encerra o direito (com quem, quando e
por quê) e incluir de novo abre outro registro, para guardar o histórico.
"""
import re

from flask import abort, flash, redirect, render_template, request, url_for
from flask_login import current_user, login_required
from sqlalchemy import or_

from src import app, database
from src.authz import is_super
from src.models import Ferias40Dias, Militar, now_manaus_naive
from src.services.paf_service import MILITARES_40_DIAS_IDS, garantir_tabela_40_dias


def _so_super():
    if not is_super():
        abort(403)


@app.route("/paf/40-dias", methods=["GET"])
@login_required
def ferias_40_dias():
    _so_super()
    garantir_tabela_40_dias()
    ativos = (
        Ferias40Dias.query.filter(Ferias40Dias.ativo.is_(True))
        .order_by(Ferias40Dias.incluido_em.desc()).all()
    )
    ativos.sort(key=lambda r: (r.militar.nome_completo or "") if r.militar else "")
    historico = (
        Ferias40Dias.query.filter(Ferias40Dias.ativo.is_(False))
        .order_by(Ferias40Dias.removido_em.desc()).limit(200).all()
    )

    busca = (request.args.get("q") or "").strip()
    resultados = []
    if len(busca) >= 3:
        digitos = re.sub(r"\D", "", busca)
        filtros = [Militar.nome_completo.ilike(f"%{busca}%"), Militar.nome_guerra.ilike(f"%{busca}%")]
        if digitos:
            filtros.append(Militar.matricula.ilike(f"%{busca}%"))
            if len(digitos) == 11:
                filtros.append(Militar.cpf == digitos)
        resultados = (
            Militar.query.filter(or_(*filtros), Militar.inativo.is_(False))
            .order_by(Militar.nome_completo).limit(30).all()
        )
    return render_template(
        "paf/ferias_40_dias.html",
        ativos=ativos, historico=historico, busca=busca, resultados=resultados,
        ids_ativos={r.militar_id for r in ativos},
    )


@app.route("/paf/40-dias/incluir", methods=["POST"])
@login_required
def ferias_40_dias_incluir():
    _so_super()
    militar_id = request.form.get("militar_id", type=int)
    motivo = (request.form.get("motivo") or "").strip()
    militar = database.session.get(Militar, militar_id) if militar_id else None
    if militar is None:
        flash("Militar não encontrado.", "danger")
    elif not motivo:
        flash("Informe o motivo (ex.: técnico de RX, dentista, portaria nº...).", "warning")
    elif Ferias40Dias.query.filter_by(militar_id=militar.id, ativo=True).first():
        flash(f"{militar.nome_completo} já tem direito a 40 dias.", "info")
    else:
        database.session.add(Ferias40Dias(
            militar_id=militar.id, ativo=True, motivo=motivo[:255],
            incluido_por_user_id=current_user.id, incluido_em=now_manaus_naive(),
        ))
        database.session.commit()
        MILITARES_40_DIAS_IDS.invalidar()
        flash(f"{militar.nome_completo} passou a ter direito a 40 dias de férias.", "success")
    return redirect(url_for("ferias_40_dias", q=request.form.get("q") or None))


@app.route("/paf/40-dias/<int:registro_id>/remover", methods=["POST"])
@login_required
def ferias_40_dias_remover(registro_id):
    _so_super()
    registro = database.session.get(Ferias40Dias, registro_id)
    motivo = (request.form.get("motivo") or "").strip()
    if registro is None or not registro.ativo:
        flash("Registro não encontrado ou já removido.", "warning")
    elif not motivo:
        flash("Informe o motivo da remoção.", "warning")
    else:
        registro.ativo = False
        registro.removido_por_user_id = current_user.id
        registro.removido_em = now_manaus_naive()
        registro.motivo_remocao = motivo[:255]
        database.session.commit()
        MILITARES_40_DIAS_IDS.invalidar()
        nome = registro.militar.nome_completo if registro.militar else f"#{registro.militar_id}"
        flash(f"{nome} volta a ter 30 dias de férias. O registro fica no histórico.", "success")
    return redirect(url_for("ferias_40_dias"))
