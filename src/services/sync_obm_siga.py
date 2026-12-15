"""OBM do SIGA -> SIGDP (vínculo de OBM do militar e contas de usuário).

No banco unificado a lotação do militar é `servidor_publico.obm_id`, e quem
a muda é o SIGA (Movimentação: classificação/transferência com BG, ou a
edição da ficha). O SIGDP, porém, lê a OBM do militar em outro lugar:
`sigdp_militar_obm_funcao` (tipo 1 = OBM 1) e, nas contas, `sigdp_user.
obm_id_1` -- é ele que decide quais militares o chefe enxerga e qual OBM
aparece em /usuarios. Como o SIGA é outra aplicação, os eventos do
SQLAlchemy do SIGDP não veem a transferência, e as duas coisas ficavam
paradas na OBM antiga.

`sincronizar_obms_com_siga()` acerta as duas, sempre com o SIGA vencendo:

1. Militar cuja OBM 1 vigente (MilitarObmFuncao tipo 1 sem data_fim) é
   diferente da lotação da ficha: o vínculo antigo é encerrado (data_fim) e
   abre-se outro na OBM nova, com a função padrão (MILITAR, ou CIVIL para
   servidor civil) -- a função de chefia era da OBM antiga. O histórico
   continua na tabela.
2. Conta ADMIN/MILITAR ligada ao militar (militar_id, militar.usuario_id ou
   CPF) com obm_id_1 diferente da lotação: obm_id_1 passa a ser a lotação.
   obm_id_2 (segunda OBM atribuída à mão) não é tocado.

Roda sozinha: `exigir_sincronizacao_periodica` faz uma rodada a cada
INTERVALO_SEGUNDOS no primeiro acesso que chegar (uma consulta só quando
está tudo certo). A tela /usuarios também roda ao abrir e tem o botão
"Sincronizar OBMs".
"""
from __future__ import annotations

import re
import time

from flask import current_app, request
from sqlalchemy import func, or_, text

from src import app, database
from src.models import (
    PERFIL_EXTERNO, Funcao, Militar, MilitarObmFuncao, Obm, User,
    now_manaus_naive,
)

INTERVALO_SEGUNDOS = 300
# DESLIGADA (15/12/2026): o vínculo de OBM do SIGDP (/militares) estava mais
# atualizado que a lotação do SIGA, e a rodada automática sobrescreveu o
# SIGDP com o SIGA. Fica desligada até a mesclagem ser refeita; ver
# sql/obm_reverter_sincronizacao.sql.
SINCRONIZACAO_AUTOMATICA = False
_NOME_LOCK = "sigdp_sync_obm_siga"
_TIPO_CIVIL = 2
_ultima_rodada = {"em": 0.0}


def _funcoes_padrao(session):
    linhas = (session.query(Funcao.id, Funcao.ocupacao)
              .filter(func.upper(Funcao.ocupacao).in_(("MILITAR", "CIVIL")))
              .all())
    por_nome = {(o or "").strip().upper(): i for i, o in linhas}
    return por_nome.get("MILITAR"), por_nome.get("CIVIL")


def _vinculos_divergentes(session, militar_ids=None):
    """(militar_id, lotação SIGA, tipo_servidor, OBM 1 vigente no SIGDP) dos
    militares em que as duas não batem."""
    ultimo_ativo = (
        session.query(MilitarObmFuncao.militar_id.label("militar_id"),
                      func.max(MilitarObmFuncao.id).label("mof_id"))
        .filter(MilitarObmFuncao.tipo == 1, MilitarObmFuncao.data_fim.is_(None))
        .group_by(MilitarObmFuncao.militar_id)
        .subquery()
    )
    consulta = (
        session.query(Militar.id, Militar.obm_lotacao_id, Militar.tipo_servidor_id,
                      MilitarObmFuncao.obm_id)
        .outerjoin(ultimo_ativo, ultimo_ativo.c.militar_id == Militar.id)
        .outerjoin(MilitarObmFuncao, MilitarObmFuncao.id == ultimo_ativo.c.mof_id)
        .filter(Militar.obm_lotacao_id.isnot(None))
        .filter(or_(MilitarObmFuncao.obm_id.is_(None),
                             MilitarObmFuncao.obm_id != Militar.obm_lotacao_id))
    )
    if militar_ids is not None:
        consulta = consulta.filter(Militar.id.in_(list(militar_ids)))
    return consulta.all()


def _contas_divergentes(session, militar_ids=None):
    """(conta, lotação SIGA) das contas com obm_id_1 diferente da lotação."""
    consulta = session.query(Militar.id, Militar.obm_lotacao_id, Militar.cpf,
                             Militar.usuario_id).filter(Militar.obm_lotacao_id.isnot(None))
    if militar_ids is not None:
        consulta = consulta.filter(Militar.id.in_(list(militar_ids)))
    lotacao_por_id, militar_por_conta, militar_por_cpf = {}, {}, {}
    for mid, lotacao, cpf, usuario_id in consulta.all():
        lotacao_por_id[mid] = lotacao
        if usuario_id:
            militar_por_conta.setdefault(usuario_id, mid)
        cpf = re.sub(r"\D", "", cpf or "")
        if len(cpf) == 11:
            # CPF repetido em duas fichas: não dá pra saber qual é a certa.
            militar_por_cpf[cpf] = None if cpf in militar_por_cpf else mid
    if not lotacao_por_id:
        return []

    contas = (session.query(User)
              .filter(or_(User.tipo_perfil.is_(None),
                                   User.tipo_perfil != PERFIL_EXTERNO))
              .all())
    divergentes = []
    for conta in contas:
        # A ligação explícita (militar_id) vale mais que o CPF.
        mid = conta.militar_id if conta.militar_id in lotacao_por_id else None
        if mid is None and conta.militar_id is None:
            mid = militar_por_conta.get(conta.id) or militar_por_cpf.get(conta.cpf_norm or "")
        if mid is None:
            continue
        lotacao = lotacao_por_id[mid]
        if conta.obm_id_1 != lotacao:
            divergentes.append((conta, lotacao))
    return divergentes


def sincronizar_obms_com_siga(militar_ids=None, *, detalhar=False):
    """Acerta OBM 1 (vínculo e contas) pela lotação do SIGA e faz commit.

    Devolve {'vinculos': n, 'contas': n} e, com detalhar=True, também
    'alteracoes': [(nome da conta, sigla antiga, sigla nova), ...].
    """
    session = database.session
    agora = now_manaus_naive()
    funcao_militar, funcao_civil = _funcoes_padrao(session)

    vinculos = _vinculos_divergentes(session, militar_ids)
    for militar_id, lotacao, tipo_servidor, _obm_antiga in vinculos:
        (session.query(MilitarObmFuncao)
         .filter(MilitarObmFuncao.militar_id == militar_id,
                 MilitarObmFuncao.tipo == 1,
                 MilitarObmFuncao.data_fim.is_(None))
         .update({MilitarObmFuncao.data_fim: agora}, synchronize_session=False))
        session.add(MilitarObmFuncao(
            militar_id=militar_id,
            obm_id=lotacao,
            funcao_id=funcao_civil if tipo_servidor == _TIPO_CIVIL else funcao_militar,
            tipo=1,
            data_criacao=agora,
        ))
    if vinculos:
        # O hook de movimentação (models.py) também acerta as contas no commit.
        session.flush()

    contas = _contas_divergentes(session, militar_ids)
    alteracoes = []
    if detalhar and contas:
        siglas = dict(session.query(Obm.id, Obm.sigla).all())
        alteracoes = [(c.nome, siglas.get(c.obm_id_1, "—"), siglas.get(l, "—"))
                      for c, l in contas]
    for conta, lotacao in contas:
        conta.obm_id_1 = lotacao

    session.commit()
    resultado = {"vinculos": len(vinculos), "contas": len(contas)}
    if detalhar:
        resultado["alteracoes"] = alteracoes
    return resultado


def _com_lock(funcao):
    """Evita duas rodadas ao mesmo tempo (vários processos no IIS) no MySQL.

    O GET_LOCK é da conexão, então fica numa conexão própria: a da sessão
    pode voltar pro pool no commit e o RELEASE_LOCK cair em outra."""
    engine = database.engine
    if engine.dialect.name != "mysql":
        return funcao()
    with engine.connect() as conexao:
        if not conexao.execute(text("SELECT GET_LOCK(:n, 0)"), {"n": _NOME_LOCK}).scalar():
            return None
        try:
            return funcao()
        finally:
            conexao.execute(text("SELECT RELEASE_LOCK(:n)"), {"n": _NOME_LOCK})


def sincronizar_com_lock(**kwargs):
    return _com_lock(lambda: sincronizar_obms_com_siga(**kwargs))


@app.before_request
def exigir_sincronizacao_periodica():
    if not SINCRONIZACAO_AUTOMATICA:
        return None
    if request.path.startswith("/static") or request.endpoint in (None, "static"):
        return None
    agora = time.monotonic()
    if _ultima_rodada["em"] and agora - _ultima_rodada["em"] < INTERVALO_SEGUNDOS:
        return None
    _ultima_rodada["em"] = agora
    try:
        resultado = sincronizar_com_lock()
        if resultado and (resultado["vinculos"] or resultado["contas"]):
            current_app.logger.info("OBM sincronizada com o SIGA: %s", resultado)
    except Exception:
        # Falha aqui não pode derrubar o sistema inteiro.
        database.session.rollback()
        current_app.logger.exception("Erro ao sincronizar OBMs com o SIGA")
    return None
