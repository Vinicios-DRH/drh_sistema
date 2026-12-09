"""Administração > E-mail: configuração do envio de e-mails do SIGDP.

Só o super usuário entra. A senha do SMTP e o segredo do OAuth2 nunca voltam
para a tela: o campo fica vazio e só é trocado se for preenchido.
"""
from flask import abort, flash, redirect, render_template, request, url_for
from flask_login import current_user, login_required

from src import app, database
from src.authz import is_super
from src.models import now_manaus_naive
from src.services.email_envio import (
    AUTENTICACOES, CHAVE_ENV, METODOS, SEGURANCAS, EmailErro, chave_configurada,
    config_ou_nova, criptografar, enviar_email, mascarar_email, ultimos_envios)


def _so_super():
    if not is_super():
        abort(403)


def _int(valor, padrao):
    try:
        return int(str(valor).strip())
    except (TypeError, ValueError):
        return padrao


@app.route("/admin/email", methods=["GET"])
@login_required
def admin_email():
    _so_super()
    cfg = config_ou_nova()
    return render_template(
        "admin/email_config.html", cfg=cfg, gravada=cfg in database.session,
        metodos=METODOS, segurancas=SEGURANCAS, autenticacoes=AUTENTICACOES,
        chave_ok=chave_configurada(), chave_env=CHAVE_ENV,
        envios=ultimos_envios(50), mascarar=mascarar_email,
        email_teste=request.args.get("para") or (current_user.email or ""),
    )


@app.route("/admin/email", methods=["POST"])
@login_required
def admin_email_salvar():
    _so_super()
    f = request.form
    cfg = config_ou_nova()

    metodo = f.get("metodo", "smtp")
    seguranca = f.get("seguranca", "starttls")
    autenticacao = f.get("autenticacao", "senha")
    if metodo not in METODOS or seguranca not in SEGURANCAS or autenticacao not in AUTENTICACOES:
        flash("Valor inválido no formulário.", "danger")
        return redirect(url_for("admin_email"))

    cfg.metodo = metodo
    cfg.smtp_host = (f.get("smtp_host") or "").strip() or None
    cfg.smtp_porta = _int(f.get("smtp_porta"), 587)
    cfg.seguranca = seguranca
    cfg.autenticacao = autenticacao
    cfg.usuario = (f.get("usuario") or "").strip() or None
    cfg.remetente_email = (f.get("remetente_email") or "").strip() or None
    cfg.remetente_nome = (f.get("remetente_nome") or "").strip() or None
    cfg.oauth_tenant_id = (f.get("oauth_tenant_id") or "").strip() or None
    cfg.oauth_client_id = (f.get("oauth_client_id") or "").strip() or None
    cfg.timeout = max(5, min(_int(f.get("timeout"), 30), 120))

    try:
        nova_senha = f.get("senha") or ""
        if nova_senha:
            cfg.senha_cript = criptografar(nova_senha)
        elif f.get("apagar_senha"):
            cfg.senha_cript = None
        novo_segredo = f.get("oauth_secret") or ""
        if novo_segredo:
            cfg.oauth_secret_cript = criptografar(novo_segredo)
        elif f.get("apagar_oauth_secret"):
            cfg.oauth_secret_cript = None
    except EmailErro as e:
        flash(str(e), "danger")
        return redirect(url_for("admin_email"))

    if metodo == "smtp":
        faltando = []
        if not cfg.smtp_host:
            faltando.append("servidor SMTP")
        if not (cfg.remetente_email or cfg.usuario):
            faltando.append("remetente")
        if autenticacao == "senha" and not (cfg.usuario and cfg.senha_cript):
            faltando.append("usuário e senha")
        if autenticacao == "oauth2" and not (cfg.oauth_tenant_id and cfg.oauth_client_id
                                             and cfg.oauth_secret_cript and cfg.usuario):
            faltando.append("dados do OAuth2 (tenant, client id, segredo e usuário)")
        if faltando:
            flash("Salvo, mas falta: " + ", ".join(faltando) + ". O envio vai falhar até completar.",
                  "warning")

    cfg.atualizado_por_user_id = current_user.id
    cfg.atualizado_em = now_manaus_naive()
    database.session.add(cfg)
    database.session.commit()
    flash("Configuração de e-mail salva.", "success")
    return redirect(url_for("admin_email"))


@app.route("/admin/email/teste", methods=["POST"])
@login_required
def admin_email_teste():
    _so_super()
    para = (request.form.get("para") or "").strip()
    cfg = config_ou_nova()
    html = (
        '<div style="font:14px Arial,sans-serif">'
        "<p><b>Teste de e-mail do SIGDP</b></p>"
        f"<p>Se você recebeu esta mensagem, o envio está funcionando "
        f"(método: {cfg.metodo}, servidor: {cfg.smtp_host or '-'}, remetente: "
        f"{cfg.remetente_email or cfg.usuario or '-'}).</p>"
        f"<p>Enviado por {current_user.nome or current_user.cpf} em "
        f"{now_manaus_naive():%d/%m/%Y %H:%M}.</p></div>"
    )
    try:
        enviar_email(para, "SIGDP | Teste de e-mail", html,
                     texto="Teste de e-mail do SIGDP: o envio está funcionando.",
                     finalidade="teste_admin", cfg=cfg if cfg in database.session else None)
        flash(f"E-mail de teste enviado para {para}. Confira a caixa de entrada (e o spam).",
              "success")
    except EmailErro as e:
        flash(f"Falhou: {e}", "danger")
    return redirect(url_for("admin_email", para=para))
