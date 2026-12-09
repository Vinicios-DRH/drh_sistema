"""Atualização cadastral periódica obrigatória.

Todo usuário com ficha (Militar) precisa salvar a tela de atualização
cadastral (/atualizacao-cadastral/) pelo menos uma vez a cada N meses
(padrão 4). Enquanto estiver pendente, qualquer página do SIGDP leva de volta
para essa tela, que abre com um modal explicando o motivo. Só volta a usar o
sistema depois de salvar.

Como se sabe a última atualização: o próprio registro de auditoria que a tela
já grava (sigdp_auditoria_atualizacao_cadastral, acao='ATUALIZACAO_CADASTRAL').
Só contam as atualizações feitas a partir de `inicio_ciclo` (data em que a
regra entrou no ar), então no primeiro ciclo todo mundo começa pendente.

Configuração (uma linha, id=1) em sigdp_atualizacao_periodica_config:
  inicio_ciclo  quando a regra começou a valer
  meses         intervalo entre atualizações (4)
  ativo         1 liga, 0 desliga a cobrança sem precisar publicar código
A tabela é criada sozinha no primeiro acesso (inicio_ciclo = agora); o script
siga/unificacao/sql/005_atualizacao_periodica.sql faz o mesmo à mão.
"""
from __future__ import annotations

import time
from datetime import datetime

from dateutil.relativedelta import relativedelta
from flask import current_app, flash, redirect, request, session, url_for
from flask_login import current_user
from sqlalchemy import func, text

from src import app, database
from src.models import AuditoriaAtualizacaoCadastral, Militar, now_manaus_naive

TABELA_CONFIG = "sigdp_atualizacao_periodica_config"
ACAO_ATUALIZACAO = "ATUALIZACAO_CADASTRAL"
ENDPOINT_FORMULARIO = "atualizacao_cadastral.atualizar"

# Rotas que continuam abertas enquanto a atualização estiver pendente.
ENDPOINTS_LIBERADOS = {
    ENDPOINT_FORMULARIO,
    "static",
    "login",
    "sair",
    "entrada_siga",
}
BLUEPRINTS_LIBERADOS = {"api_taf"}  # API do app (token próprio, sem tela)

_SESSAO_OK_ATE = "atualizacao_periodica_ok_ate"
_SESSAO_USER = "atualizacao_periodica_user"

_cache_config = {"lido_em": 0.0, "valor": None}
_CACHE_SEGUNDOS = 300


# ---------------------------------------------------------------- config
def _criar_config_se_preciso():
    database.session.execute(text(f"""
        CREATE TABLE IF NOT EXISTS {TABELA_CONFIG} (
            id INT NOT NULL PRIMARY KEY,
            inicio_ciclo DATETIME NOT NULL,
            meses INT NOT NULL DEFAULT 4,
            ativo TINYINT(1) NOT NULL DEFAULT 1
        ) DEFAULT CHARSET=utf8mb4
    """))
    database.session.execute(
        text(f"INSERT IGNORE INTO {TABELA_CONFIG} (id, inicio_ciclo, meses, ativo) "
             f"VALUES (1, :agora, 4, 1)"),
        {"agora": now_manaus_naive().replace(microsecond=0)},
    )
    database.session.commit()


def config():
    """{'inicio_ciclo': datetime, 'meses': int, 'ativo': bool} ou None se desligado."""
    agora = time.monotonic()
    if _cache_config["lido_em"] and agora - _cache_config["lido_em"] < _CACHE_SEGUNDOS:
        return _cache_config["valor"]

    sql = text(f"SELECT inicio_ciclo, meses, ativo FROM {TABELA_CONFIG} WHERE id = 1")
    try:
        linha = database.session.execute(sql).first()
    except Exception:
        database.session.rollback()
        _criar_config_se_preciso()
        linha = database.session.execute(sql).first()
    if linha is None:
        _criar_config_se_preciso()
        linha = database.session.execute(sql).first()

    valor = None
    if linha and linha.ativo:
        valor = {"inicio_ciclo": linha.inicio_ciclo, "meses": int(linha.meses or 4)}
    _cache_config.update(lido_em=agora, valor=valor)
    return valor


# ---------------------------------------------------------------- situação
def militar_do_usuario(user):
    """A ficha do usuário: pelo militar_id da conta ou, sem ele, pelo CPF."""
    if not user or not getattr(user, "is_authenticated", False):
        return None
    mid = getattr(user, "militar_id", None)
    militar = database.session.get(Militar, mid) if mid else None
    if militar is None:
        from src.formatar_cpf import get_militar_por_user
        try:
            militar = get_militar_por_user(user)
        except Exception:
            militar = None
    return militar


def ultima_atualizacao(militar_id: int, desde: datetime):
    """Data da última atualização feita pela própria tela desde `desde` (ou None)."""
    return (
        database.session.query(func.max(AuditoriaAtualizacaoCadastral.criado_em))
        .filter(
            AuditoriaAtualizacaoCadastral.militar_id == militar_id,
            AuditoriaAtualizacaoCadastral.acao == ACAO_ATUALIZACAO,
            AuditoriaAtualizacaoCadastral.criado_em >= desde,
        )
        .scalar()
    )


def situacao(militar_id: int, agora: datetime | None = None):
    """{'pendente': bool, 'ultima': datetime|None, 'vence_em': datetime|None, 'meses': int}."""
    cfg = config()
    if not cfg:
        return {"pendente": False, "ultima": None, "vence_em": None, "meses": 0}
    agora = agora or now_manaus_naive()
    meses = cfg["meses"]
    desde = max(cfg["inicio_ciclo"], agora - relativedelta(months=meses))
    ultima = ultima_atualizacao(militar_id, desde)
    vence_em = ultima + relativedelta(months=meses) if ultima else None
    return {"pendente": ultima is None, "ultima": ultima, "vence_em": vence_em, "meses": meses}


def esquecer_situacao():
    session.pop(_SESSAO_OK_ATE, None)
    session.pop(_SESSAO_USER, None)


def usuario_pendente() -> bool:
    """True se o usuário logado precisa atualizar o cadastro agora.

    Quem está em dia fica guardado na sessão até a data de vencimento, para não
    consultar o banco a cada página.
    """
    if not current_user.is_authenticated:
        return False
    from src.authz import FUNCAO_PUBLICO_EXTERNO_ID
    if getattr(current_user, "funcao_user_id", None) == FUNCAO_PUBLICO_EXTERNO_ID:
        return False

    agora = now_manaus_naive()
    ok_ate = session.get(_SESSAO_OK_ATE)
    if ok_ate and session.get(_SESSAO_USER) == current_user.id:
        try:
            if datetime.fromisoformat(ok_ate) > agora:
                return False
        except ValueError:
            pass

    militar = militar_do_usuario(current_user)
    if militar is None:  # sem ficha não há o que atualizar
        return False

    sit = situacao(militar.id, agora)
    if sit["pendente"]:
        esquecer_situacao()
        return True
    if sit["vence_em"]:
        session[_SESSAO_OK_ATE] = sit["vence_em"].isoformat()
        session[_SESSAO_USER] = current_user.id
    return False


# ---------------------------------------------------------------- trava
@app.before_request
def exigir_atualizacao_periodica():
    if request.endpoint is None or request.endpoint in ENDPOINTS_LIBERADOS:
        return None
    if request.blueprint in BLUEPRINTS_LIBERADOS or request.path.startswith("/static"):
        return None
    if not current_user.is_authenticated:
        return None
    try:
        pendente = usuario_pendente()
    except Exception:
        # Falha aqui não pode derrubar o sistema inteiro.
        database.session.rollback()
        current_app.logger.exception("Erro ao checar atualização cadastral periódica")
        return None
    if not pendente:
        return None
    if request.method != "GET":
        flash("Antes de continuar, atualize seu cadastro.", "alert-warning")
    return redirect(url_for(ENDPOINT_FORMULARIO))
