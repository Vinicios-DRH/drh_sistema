"""OBM 1 das contas de usuário = OBM 1 do militar em /militares.

Por enquanto a OBM mais atualizada é a do SIGDP: o vínculo de OBM do
militar (`sigdp_militar_obm_funcao`, tipo 1, sem data_fim), mantido em
/militares. Daí saem:

* `sigdp_user.obm_id_1` das contas ADMIN/MILITAR do militar (é o que decide
  quais militares o chefe enxerga e o que /usuarios mostra) -- esta rotina;
* `servidor_publico.obm_id` (lotação no SIGA) -- o hook de movimentação em
  models.py grava junto quando a OBM 1 é trocada pelo SIGDP. A carga inicial
  do SIGA a partir do SIGDP é feita em sql/obm_siga_pelo_sigdp.sql.

A rotina NUNCA mexe no vínculo do militar nem no SIGA: só copia a OBM 1 do
/militares para as contas que estão diferentes. A ligação conta -> militar é
militar_id, militar.usuario_id ou CPF; obm_id_2 (atribuída à mão) e contas
EXTERNO não são tocados; militar sem vínculo vigente deixa a conta como está.

Roda sozinha a cada INTERVALO_SEGUNDOS no primeiro acesso que chegar, ao
abrir /usuarios e pelo botão "Sincronizar OBMs".

(Histórico: a primeira versão, sync_obm_siga.py, fazia o contrário -- SIGA
vencendo -- e sobrescreveu o /militares em 15/12/2026; foi revertida por
sql/obm_reverter_sincronizacao.sql.)
"""
from __future__ import annotations

import re
import time

from flask import current_app, request
from sqlalchemy import func, or_, text

from src import app, database
from src.models import PERFIL_EXTERNO, Militar, MilitarObmFuncao, Obm, User

INTERVALO_SEGUNDOS = 300
_NOME_LOCK = "sigdp_sync_obm_contas"
_ultima_rodada = {"em": 0.0}


def _obm1_por_militar(session):
    """{militar_id: obm_id} da OBM 1 vigente (o vínculo mais recente)."""
    ultimo = (
        session.query(func.max(MilitarObmFuncao.id).label("mof_id"))
        .filter(MilitarObmFuncao.tipo == 1,
                MilitarObmFuncao.data_fim.is_(None),
                MilitarObmFuncao.militar_id.isnot(None))
        .group_by(MilitarObmFuncao.militar_id)
        .subquery()
    )
    linhas = (session.query(MilitarObmFuncao.militar_id, MilitarObmFuncao.obm_id)
              .join(ultimo, ultimo.c.mof_id == MilitarObmFuncao.id)
              .filter(MilitarObmFuncao.obm_id.isnot(None))
              .all())
    return dict(linhas)


def contas_divergentes(session=None):
    """[(conta, obm_id do /militares)] das contas com obm_id_1 diferente."""
    session = session or database.session
    obm1 = _obm1_por_militar(session)
    if not obm1:
        return []

    militar_por_conta, militar_por_cpf = {}, {}
    for mid, cpf, usuario_id in session.query(Militar.id, Militar.cpf, Militar.usuario_id):
        if mid not in obm1:
            continue
        if usuario_id:
            militar_por_conta.setdefault(usuario_id, mid)
        cpf = re.sub(r"\D", "", cpf or "")
        if len(cpf) == 11:
            # CPF repetido em duas fichas: não dá pra saber qual é a certa.
            militar_por_cpf[cpf] = None if cpf in militar_por_cpf else mid

    contas = (session.query(User)
              .filter(or_(User.tipo_perfil.is_(None), User.tipo_perfil != PERFIL_EXTERNO))
              .all())
    divergentes = []
    for conta in contas:
        # A ligação explícita (militar_id) vale mais que o CPF.
        if conta.militar_id is not None:
            mid = conta.militar_id if conta.militar_id in obm1 else None
        else:
            mid = militar_por_conta.get(conta.id) or militar_por_cpf.get(conta.cpf_norm or "")
        if mid is None:
            continue
        if conta.obm_id_1 != obm1[mid]:
            divergentes.append((conta, obm1[mid]))
    return divergentes


def sincronizar_contas(*, detalhar=False):
    """Copia a OBM 1 do /militares para as contas divergentes e faz commit.

    Devolve {'contas': n} e, com detalhar=True, também
    'alteracoes': [(nome da conta, sigla antiga, sigla nova), ...].
    """
    session = database.session
    divergentes = contas_divergentes(session)
    alteracoes = []
    if detalhar and divergentes:
        siglas = dict(session.query(Obm.id, Obm.sigla).all())
        alteracoes = [(c.nome, siglas.get(c.obm_id_1, "—"), siglas.get(o, "—"))
                      for c, o in divergentes]
    for conta, obm_id in divergentes:
        conta.obm_id_1 = obm_id
    session.commit()
    resultado = {"contas": len(divergentes)}
    if detalhar:
        resultado["alteracoes"] = alteracoes
    return resultado


def sincronizar_com_lock(**kwargs):
    """Evita duas rodadas ao mesmo tempo (vários processos no IIS) no MySQL.
    O GET_LOCK fica numa conexão própria: a da sessão pode voltar pro pool no
    commit e o RELEASE_LOCK cair em outra."""
    engine = database.engine
    if engine.dialect.name != "mysql":
        return sincronizar_contas(**kwargs)
    with engine.connect() as conexao:
        if not conexao.execute(text("SELECT GET_LOCK(:n, 0)"), {"n": _NOME_LOCK}).scalar():
            return None
        try:
            return sincronizar_contas(**kwargs)
        finally:
            conexao.execute(text("SELECT RELEASE_LOCK(:n)"), {"n": _NOME_LOCK})


@app.before_request
def sincronizar_contas_periodicamente():
    if request.path.startswith("/static") or request.endpoint in (None, "static"):
        return None
    agora = time.monotonic()
    if _ultima_rodada["em"] and agora - _ultima_rodada["em"] < INTERVALO_SEGUNDOS:
        return None
    _ultima_rodada["em"] = agora
    try:
        resultado = sincronizar_com_lock()
        if resultado and resultado["contas"]:
            current_app.logger.info("OBM 1 das contas acertada pelo /militares: %s", resultado)
    except Exception:
        # Falha aqui não pode derrubar o sistema inteiro.
        database.session.rollback()
        current_app.logger.exception("Erro ao acertar a OBM das contas pelo /militares")
    return None
