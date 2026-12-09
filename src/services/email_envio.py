"""Envio de e-mail do SIGDP com a configuração guardada no banco.

A configuração (servidor SMTP, porta, segurança, usuário, senha, remetente)
fica em `sigdp_email_config` (uma linha só, id = 1) e é editada pelo super
usuário em /admin/email. Nada de senha no código: a senha do SMTP e o segredo
do OAuth2 são gravados criptografados (Fernet) com a chave da variável de
ambiente EMAIL_CONFIG_KEY. Sem essa variável o sistema não grava nem lê senhas.

Cada envio (ou falha) fica registrado em `sigdp_email_envio_log`, para não ter
mais erro silencioso: antes, a recuperação de senha só fazia print() da falha.

Métodos:
  - smtp    : envia direto pelo servidor SMTP (ex.: smtp.office365.com:587,
              STARTTLS, conta bm6@cbm.am.gov.br). Autenticação por senha ou por
              OAuth2 (Microsoft 365, client credentials) — a Microsoft está
              desligando a autenticação por senha no SMTP do Exchange Online.
  - gateway : o serviço antigo (GET em www.cbm.am.gov.br/drh/servidor/apiEnviarEmail).
Sem configuração gravada, usa o gateway (comportamento anterior), mas agora
conferindo a resposta dele e registrando o erro.
"""
import base64
import hashlib
import json
import logging
import os
import smtplib
import ssl
import time
from email.message import EmailMessage
from email.utils import formataddr, make_msgid

import requests
from cryptography.fernet import Fernet, InvalidToken
from flask_login import current_user
from sqlalchemy import text

from src import database
from src.models import now_manaus_naive

log = logging.getLogger("sigdp.email")

GATEWAY_URL = "https://www.cbm.am.gov.br/drh/servidor/apiEnviarEmail"
CHAVE_ENV = "EMAIL_CONFIG_KEY"

METODOS = ("smtp", "gateway")
SEGURANCAS = ("starttls", "ssl", "nenhuma")
AUTENTICACOES = ("senha", "oauth2", "nenhuma")


class EmailErro(Exception):
    """Falha no envio, com mensagem pronta para mostrar ao administrador."""


# --------------------------------------------------------------------------
# Modelos
# --------------------------------------------------------------------------
class EmailConfig(database.Model):
    __tablename__ = "sigdp_email_config"

    id = database.Column(database.Integer, primary_key=True)
    metodo = database.Column(database.String(20), nullable=False, default="smtp")
    smtp_host = database.Column(database.String(255))
    smtp_porta = database.Column(database.Integer)
    seguranca = database.Column(database.String(20), default="starttls")
    autenticacao = database.Column(database.String(20), default="senha")
    usuario = database.Column(database.String(255))
    senha_cript = database.Column(database.Text)
    oauth_tenant_id = database.Column(database.String(100))
    oauth_client_id = database.Column(database.String(100))
    oauth_secret_cript = database.Column(database.Text)
    remetente_email = database.Column(database.String(255))
    remetente_nome = database.Column(database.String(255))
    timeout = database.Column(database.Integer, default=30)
    atualizado_por_user_id = database.Column(database.Integer)
    atualizado_em = database.Column(database.DateTime)


class EmailEnvioLog(database.Model):
    __tablename__ = "sigdp_email_envio_log"

    id = database.Column(database.Integer, primary_key=True)
    criado_em = database.Column(database.DateTime, nullable=False, default=now_manaus_naive)
    finalidade = database.Column(database.String(50))
    destinatario = database.Column(database.String(255))
    assunto = database.Column(database.String(255))
    metodo = database.Column(database.String(20))
    ok = database.Column(database.Boolean, nullable=False, default=False)
    erro = database.Column(database.Text)
    duracao_ms = database.Column(database.Integer)
    user_id = database.Column(database.Integer)


_tabelas_ok = False


def garantir_tabelas():
    """Cria as tabelas na primeira vez (mesmo SQL do script
    unificacao/sql/004_email_config.sql, para produção)."""
    global _tabelas_ok
    if _tabelas_ok:
        return
    for tabela in (EmailConfig.__table__, EmailEnvioLog.__table__):
        tabela.create(bind=database.engine, checkfirst=True)
    _tabelas_ok = True


# --------------------------------------------------------------------------
# Criptografia das senhas
# --------------------------------------------------------------------------
def chave_configurada() -> bool:
    return bool((os.getenv(CHAVE_ENV) or "").strip())


def _fernet() -> Fernet:
    bruta = (os.getenv(CHAVE_ENV) or "").strip()
    if not bruta:
        raise EmailErro(
            f"A variável de ambiente {CHAVE_ENV} não está definida no servidor. "
            "Sem ela não dá para gravar nem ler a senha do e-mail.")
    # Aceita qualquer texto longo: deriva uma chave Fernet de 32 bytes.
    chave = base64.urlsafe_b64encode(hashlib.sha256(bruta.encode("utf-8")).digest())
    return Fernet(chave)


def criptografar(valor: str) -> str:
    return _fernet().encrypt(valor.encode("utf-8")).decode("ascii")


def descriptografar(valor: str | None) -> str:
    if not valor:
        return ""
    try:
        return _fernet().decrypt(valor.encode("ascii")).decode("utf-8")
    except InvalidToken:
        raise EmailErro(
            f"Não foi possível ler a senha gravada: a {CHAVE_ENV} do servidor é "
            "diferente da usada quando a senha foi salva. Salve a senha de novo.")


# --------------------------------------------------------------------------
# Configuração
# --------------------------------------------------------------------------
def obter_config() -> EmailConfig | None:
    garantir_tabelas()
    return database.session.get(EmailConfig, 1)


def config_ou_nova() -> EmailConfig:
    cfg = obter_config()
    if cfg is None:
        cfg = EmailConfig(
            id=1, metodo="smtp", smtp_host="smtp.office365.com", smtp_porta=587,
            seguranca="starttls", autenticacao="senha",
            usuario="bm6@cbm.am.gov.br", remetente_email="bm6@cbm.am.gov.br",
            remetente_nome="CBMAM | BM-6 Setor de Tecnologia da Informação", timeout=30)
    return cfg


# --------------------------------------------------------------------------
# Envio
# --------------------------------------------------------------------------
def _token_oauth2(cfg: EmailConfig) -> str:
    """Token do Microsoft 365 (client credentials) para SMTP AUTH XOAUTH2."""
    if not (cfg.oauth_tenant_id and cfg.oauth_client_id and cfg.oauth_secret_cript):
        raise EmailErro("OAuth2 escolhido, mas faltam tenant, client id ou segredo.")
    resp = requests.post(
        f"https://login.microsoftonline.com/{cfg.oauth_tenant_id}/oauth2/v2.0/token",
        data={
            "grant_type": "client_credentials",
            "client_id": cfg.oauth_client_id,
            "client_secret": descriptografar(cfg.oauth_secret_cript),
            "scope": "https://outlook.office365.com/.default",
        },
        timeout=cfg.timeout or 30,
    )
    try:
        dados = resp.json()
    except ValueError:
        dados = {}
    if resp.status_code != 200 or "access_token" not in dados:
        raise EmailErro("Microsoft recusou o OAuth2: "
                        + (dados.get("error_description") or resp.text[:300]))
    return dados["access_token"]


def _enviar_smtp(cfg: EmailConfig, destino: str, nome: str, assunto: str,
                 html: str, texto: str | None):
    if not cfg.smtp_host or not cfg.smtp_porta:
        raise EmailErro("Servidor SMTP ou porta não configurados.")
    remetente = cfg.remetente_email or cfg.usuario
    if not remetente:
        raise EmailErro("Remetente não configurado.")

    msg = EmailMessage()
    msg["Subject"] = assunto
    msg["From"] = formataddr((cfg.remetente_nome or "", remetente))
    msg["To"] = formataddr((nome or "", destino))
    msg["Message-ID"] = make_msgid(domain=remetente.split("@")[-1])
    msg.set_content(texto or "Este e-mail precisa de um leitor com suporte a HTML.")
    msg.add_alternative(html, subtype="html")

    timeout = cfg.timeout or 30
    contexto = ssl.create_default_context()
    try:
        if cfg.seguranca == "ssl":
            smtp = smtplib.SMTP_SSL(cfg.smtp_host, cfg.smtp_porta, timeout=timeout, context=contexto)
        else:
            smtp = smtplib.SMTP(cfg.smtp_host, cfg.smtp_porta, timeout=timeout)
        with smtp:
            smtp.ehlo()
            if cfg.seguranca == "starttls":
                smtp.starttls(context=contexto)
                smtp.ehlo()
            if cfg.autenticacao == "senha":
                smtp.login(cfg.usuario, descriptografar(cfg.senha_cript))
            elif cfg.autenticacao == "oauth2":
                token = _token_oauth2(cfg)
                usuario = cfg.usuario
                smtp.auth("XOAUTH2",
                          lambda challenge=None: f"user={usuario}\x01auth=Bearer {token}\x01\x01",
                          initial_response_ok=True)
            recusados = smtp.send_message(msg)
            if recusados:
                raise EmailErro(f"Servidor recusou o destinatário: {recusados}")
    except smtplib.SMTPAuthenticationError as e:
        detalhe = e.smtp_error.decode("utf-8", "replace") if isinstance(e.smtp_error, bytes) else str(e.smtp_error)
        dica = ""
        if "SmtpClientAuthentication is disabled" in detalhe or "5.7.139" in detalhe:
            dica = (" — no Microsoft 365, o SMTP AUTH está desligado para essa caixa ou a "
                    "autenticação por senha (Basic) foi desativada: peça ao administrador do "
                    "e-mail (PRODAM) para habilitar o SMTP AUTH da conta, ou use OAuth2.")
        raise EmailErro(f"Usuário/senha recusados pelo servidor ({e.smtp_code}): {detalhe}{dica}")
    except smtplib.SMTPException as e:
        raise EmailErro(f"Erro SMTP: {e}")
    except (OSError, ssl.SSLError) as e:
        raise EmailErro(f"Não conectou em {cfg.smtp_host}:{cfg.smtp_porta} ({e}). "
                        "Verifique host, porta, segurança e se o servidor libera a saída nessa porta.")


def _enviar_gateway(destino: str, nome: str, assunto: str, html: str, timeout: int = 30):
    try:
        resp = requests.get(GATEWAY_URL, params={
            "to": destino, "name": nome or "", "subject": assunto, "message": html,
        }, timeout=timeout)
    except requests.RequestException as e:
        raise EmailErro(f"Gateway antigo inacessível: {e}")
    if resp.status_code != 200:
        # 404 aqui costuma ser o IIS recusando URL longa demais (mensagem no GET)
        raise EmailErro(f"Gateway antigo respondeu HTTP {resp.status_code}: {resp.text[:300]}")
    try:
        dados = resp.json()
    except ValueError:
        raise EmailErro(f"Gateway antigo respondeu algo que não é JSON: {resp.text[:300]}")
    # Antes isto não era conferido: o gateway devolve 200 com ok=false quando o
    # SMTP dele falha, e a recuperação de senha seguia como se tivesse enviado.
    if not dados.get("ok"):
        raise EmailErro("Gateway antigo não enviou: " + str(dados.get("error") or dados)[:500])


def _registrar(finalidade, destino, assunto, metodo, ok, erro, inicio):
    try:
        uid = current_user.id if getattr(current_user, "is_authenticated", False) else None
    except Exception:
        uid = None
    try:
        database.session.add(EmailEnvioLog(
            finalidade=(finalidade or "")[:50], destinatario=(destino or "")[:255],
            assunto=(assunto or "")[:255], metodo=metodo, ok=ok,
            erro=(erro or None), duracao_ms=int((time.monotonic() - inicio) * 1000),
            user_id=uid))
        database.session.commit()
    except Exception:
        database.session.rollback()
        log.exception("Não consegui gravar o log de envio de e-mail")


def enviar_email(destino: str, assunto: str, html: str, *, nome: str = "",
                 texto: str | None = None, finalidade: str = "geral",
                 cfg: EmailConfig | None = None) -> None:
    """Envia o e-mail ou levanta EmailErro. Sempre registra no log."""
    inicio = time.monotonic()
    destino = (destino or "").strip()
    metodo = "?"
    try:
        if not destino or "@" not in destino:
            raise EmailErro(f"Destinatário inválido: {destino!r}")
        if cfg is None:
            cfg = obter_config()
        metodo = cfg.metodo if cfg else "gateway"
        if metodo == "smtp":
            _enviar_smtp(cfg, destino, nome, assunto, html, texto)
        else:
            _enviar_gateway(destino, nome, assunto, html, timeout=(cfg.timeout if cfg else 30) or 30)
    except EmailErro as e:
        log.error("Falha ao enviar e-mail (%s) para %s: %s", finalidade, destino, e)
        _registrar(finalidade, destino, assunto, metodo, False, str(e), inicio)
        raise
    except Exception as e:  # qualquer outra coisa também vira erro registrado
        log.exception("Erro inesperado ao enviar e-mail (%s) para %s", finalidade, destino)
        _registrar(finalidade, destino, assunto, metodo, False, repr(e), inicio)
        raise EmailErro(f"Erro inesperado: {e}") from e
    log.info("E-mail (%s) enviado para %s via %s", finalidade, destino, metodo)
    _registrar(finalidade, destino, assunto, metodo, True, None, inicio)


def ultimos_envios(limite: int = 50):
    garantir_tabelas()
    return (EmailEnvioLog.query.order_by(EmailEnvioLog.id.desc()).limit(limite).all())


def mascarar_email(email: str | None) -> str:
    if not email or "@" not in email:
        return email or ""
    nome, dominio = email.split("@", 1)
    return (nome[:2] + "***@" + dominio) if len(nome) > 2 else ("***@" + dominio)
