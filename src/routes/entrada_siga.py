"""Entrada única vinda do SIGA (sistema principal).

O SIGA manda um passe assinado (60 s) com o id da conta do SIGA. Aqui ele é
conferido com a mesma chave (`UNIFICADO_SSO_KEY`) e a sessão abre no perfil
do SIGDP ligado àquela conta (o de gestão, se houver). Quem ainda não tem
perfil no SIGDP ganha o perfil de militar (atualização cadastral), como no
"Criar senha" do SIGDP.
"""
import os
import re

from flask import flash, redirect, request, url_for
from flask_login import login_user
from itsdangerous import BadSignature, SignatureExpired, URLSafeTimedSerializer

from src import app, database
from src.models import (
    FUNCAO_ATUALIZACAO_CADASTRAL_ID,
    PERFIL_ADMIN,
    PERFIL_MILITAR,
    Militar,
    User,
    UsuarioSiga,
    now_manaus_naive,
)

SALT = "siga-sigdp-entrada-unica"
OBM_PADRAO_PERFIL_MILITAR = 26  # a mesma do "Criar senha"


def endereco_siga() -> str:
    return os.environ.get("SIGA_URL", "/siga/")


@app.context_processor
def _link_siga():
    return {"siga_url": endereco_siga()}


def _perfil_da_conta(conta: UsuarioSiga):
    perfis = (
        User.query.filter(User.usuario_id == conta.id, User.ativo.is_(True))
        .order_by((User.tipo_perfil == PERFIL_ADMIN).desc(), User.id)
        .all()
    )
    if perfis:
        return perfis[0]
    militar = database.session.get(Militar, conta.servidor_publico_id)
    if militar is None:
        return None
    # Perfil pelo CPF (criado antes da conta do SIGA existir) ou um novo.
    digitos = re.sub(r"\D", "", militar.cpf or militar.cpf_siga or "")
    perfil = User.query.filter(User.cpf_norm == digitos, User.ativo.is_(True)).order_by(
        (User.tipo_perfil == PERFIL_ADMIN).desc(), User.id).first() if digitos else None
    if perfil is None:
        cpf = militar.cpf or digitos
        perfil = User(
            nome=militar.nome_completo, email=militar.email, cpf=cpf, cpf_norm=digitos,
            funcao_user_id=FUNCAO_ATUALIZACAO_CADASTRAL_ID, tipo_perfil=PERFIL_MILITAR,
            militar_id=militar.id, obm_id_1=OBM_PADRAO_PERFIL_MILITAR, ativo=True,
        )
        database.session.add(perfil)
    perfil.usuario_id = conta.id
    return perfil


@app.route("/entrada-siga")
def entrada_siga():
    chave = os.environ.get("UNIFICADO_SSO_KEY")
    passe = request.args.get("t", "")
    if not chave or not passe:
        return redirect(url_for("login"))
    try:
        dados = URLSafeTimedSerializer(chave, salt=SALT).loads(passe, max_age=60)
    except (SignatureExpired, BadSignature):
        flash("O acesso pelo SIGA expirou. Entre de novo pelo SIGA ou faça login aqui.", "alert-warning")
        return redirect(url_for("login"))
    conta = database.session.get(UsuarioSiga, int(dados.get("u", 0)))
    if conta is None or not conta.is_active:
        flash("Conta do SIGA inativa.", "alert-danger")
        return redirect(url_for("login"))
    perfil = _perfil_da_conta(conta)
    if perfil is None:
        flash("Sua conta do SIGA não tem ficha de militar/servidor para o SIGDP.", "alert-danger")
        return redirect(url_for("login"))
    perfil.data_ultimo_acesso = now_manaus_naive()
    database.session.commit()
    login_user(perfil)
    return redirect(url_for("home"))
