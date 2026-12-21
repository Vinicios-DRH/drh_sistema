"""Janela de alteração de férias: em que dias do mês a chefia pode alterar o PAF.

O super usuário mantém em /ferias/janela, sem mexer no código:

- o padrão, que vale para todos os meses (dia 10 a 20);
- exceções, que valem só para um mês (ex.: dezembro/2026 até o dia 23).

Quem tem permissão para editar fora da janela (`can_ferias_bypass_janela`)
continua podendo alterar em qualquer dia.
"""
from __future__ import annotations

from calendar import monthrange
from dataclasses import dataclass
from threading import Lock

from flask import current_app, g, has_app_context

from src import database
from src.models import FeriasJanela, FeriasJanelaHistorico, now_manaus_naive

DIA_INICIO_PADRAO = 10
DIA_FIM_PADRAO = 20

# A linha do padrão usa ano = mes = 0 (e não NULL, que a chave única do MySQL
# deixaria repetir).
_PADRAO = (0, 0)

# Exceção pedida quando a tela entrou no ar: (ano, mês, início, fim, motivo).
_EXCECAO_INICIAL = (2026, 12, 10, 23, "Prorrogação de dezembro/2026")

MESES = ("janeiro", "fevereiro", "março", "abril", "maio", "junho", "julho",
         "agosto", "setembro", "outubro", "novembro", "dezembro")

_tabela_verificada = False
_trava_tabela = Lock()


@dataclass(frozen=True)
class JanelaMes:
    """A janela que vale num mês, já resolvida entre padrão e exceção."""
    ano: int
    mes: int
    dia_inicio: int
    dia_fim: int
    excecao: bool
    aberta: bool

    @property
    def nome_mes(self) -> str:
        return nome_mes(self.ano, self.mes)

    @property
    def quando(self) -> str:
        """Complemento de "do dia X ao dia Y"."""
        return f"em {self.nome_mes}" if self.excecao else "de cada mês"


def nome_mes(ano: int, mes: int) -> str:
    return f"{MESES[mes - 1]}/{ano}"


def garantir_tabela_janela() -> None:
    """Cria as tabelas na primeira vez, com o padrão e a exceção de dez/2026.
    Se o usuário do banco não puder criar tabela, rode
    unificacao/sql/007_ferias_janela.sql."""
    global _tabela_verificada
    if _tabela_verificada:
        return
    with _trava_tabela:
        if _tabela_verificada:
            return
        try:
            FeriasJanela.__table__.create(bind=database.engine, checkfirst=True)
            FeriasJanelaHistorico.__table__.create(bind=database.engine, checkfirst=True)
            # A transação aberta no começo da requisição é anterior às tabelas, e o
            # MySQL recusa lê-las nela (erro 1412). Começa uma nova.
            database.session.rollback()
            if not database.session.query(FeriasJanela.id).first():
                agora = now_manaus_naive()
                ano, mes, inicio, fim, motivo = _EXCECAO_INICIAL
                database.session.add_all([
                    FeriasJanela(ano=0, mes=0, dia_inicio=DIA_INICIO_PADRAO,
                                 dia_fim=DIA_FIM_PADRAO, atualizado_em=agora),
                    FeriasJanela(ano=ano, mes=mes, dia_inicio=inicio, dia_fim=fim,
                                 motivo=motivo, atualizado_em=agora),
                ])
                database.session.commit()
            _tabela_verificada = True
        except Exception:
            database.session.rollback()
            raise


def _obter(ano: int, mes: int) -> FeriasJanela | None:
    return FeriasJanela.query.filter_by(ano=ano, mes=mes).first()


def janela_atual() -> JanelaMes:
    """A janela do mês corrente (horário de Manaus). Se a configuração não puder
    ser lida, vale o padrão de 10 a 20, para não derrubar as telas de férias."""
    if has_app_context() and hasattr(g, "_ferias_janela"):
        return g._ferias_janela

    hoje = now_manaus_naive().date()
    inicio, fim, excecao = DIA_INICIO_PADRAO, DIA_FIM_PADRAO, False
    try:
        garantir_tabela_janela()
        do_mes = _obter(hoje.year, hoje.month)
        reg = do_mes or _obter(*_PADRAO)
        if reg:
            inicio, fim, excecao = reg.dia_inicio, reg.dia_fim, do_mes is not None
    except Exception:
        database.session.rollback()
        current_app.logger.exception("Falha ao ler a janela de alteração de férias; usando 10 a 20")

    janela = JanelaMes(hoje.year, hoje.month, inicio, fim, excecao, inicio <= hoje.day <= fim)
    if has_app_context():
        g._ferias_janela = janela
    return janela


def obter_padrao() -> FeriasJanela | None:
    garantir_tabela_janela()
    return _obter(*_PADRAO)


def listar_excecoes() -> list[FeriasJanela]:
    garantir_tabela_janela()
    return (FeriasJanela.query.filter(FeriasJanela.mes > 0)
            .order_by(FeriasJanela.ano.desc(), FeriasJanela.mes.desc()).all())


def historico_janela(limite: int = 50) -> list[FeriasJanelaHistorico]:
    garantir_tabela_janela()
    return (FeriasJanelaHistorico.query
            .order_by(FeriasJanelaHistorico.em.desc(), FeriasJanelaHistorico.id.desc())
            .limit(limite).all())


def _validar_dias(inicio: int | None, fim: int | None, ultimo_dia: int) -> None:
    if inicio is None or fim is None:
        raise ValueError("Informe o dia de início e o dia de fim.")
    if not (1 <= inicio <= ultimo_dia and 1 <= fim <= ultimo_dia):
        raise ValueError(f"Os dias têm que ficar entre 1 e {ultimo_dia}.")
    if inicio > fim:
        raise ValueError("O dia de início não pode ser depois do dia de fim.")


def _registrar(reg: FeriasJanela, acao: str, user_id: int | None) -> None:
    database.session.add(FeriasJanelaHistorico(
        ano=reg.ano, mes=reg.mes, acao=acao, dia_inicio=reg.dia_inicio, dia_fim=reg.dia_fim,
        motivo=reg.motivo, user_id=user_id, em=now_manaus_naive()))


def _salvar(ano: int, mes: int, inicio: int, fim: int, motivo: str | None, user_id: int | None) -> None:
    garantir_tabela_janela()
    reg = _obter(ano, mes)
    if reg is None:
        reg = FeriasJanela(ano=ano, mes=mes)
        database.session.add(reg)
    reg.dia_inicio = inicio
    reg.dia_fim = fim
    reg.motivo = motivo
    reg.atualizado_por_user_id = user_id
    reg.atualizado_em = now_manaus_naive()
    _registrar(reg, "salvou", user_id)
    database.session.commit()
    g.pop("_ferias_janela", None)


def salvar_padrao(*, dia_inicio: int | None, dia_fim: int | None, user_id: int | None) -> None:
    """Janela de todos os meses sem exceção. Fim no dia 31 = até o último dia do mês."""
    _validar_dias(dia_inicio, dia_fim, 31)
    _salvar(*_PADRAO, dia_inicio, dia_fim, None, user_id)


def salvar_excecao(*, ano: int, mes: int, dia_inicio: int | None, dia_fim: int | None,
                   motivo: str | None, user_id: int | None) -> None:
    """Cria a exceção do mês, ou substitui a que já existe."""
    if not (2000 <= ano <= 2100 and 1 <= mes <= 12):
        raise ValueError("Mês inválido.")
    hoje = now_manaus_naive()
    if (ano, mes) < (hoje.year, hoje.month):
        raise ValueError("Não dá para mudar a janela de um mês que já passou.")
    _validar_dias(dia_inicio, dia_fim, monthrange(ano, mes)[1])
    _salvar(ano, mes, dia_inicio, dia_fim, (motivo or "").strip()[:255] or None, user_id)


def remover_excecao(excecao_id: int, user_id: int | None) -> str:
    """Remove a exceção: o mês volta ao padrão. Devolve o nome do mês."""
    garantir_tabela_janela()
    reg = database.session.get(FeriasJanela, excecao_id)
    if reg is None or reg.mes == 0:
        raise ValueError("Exceção não encontrada.")
    nome = nome_mes(reg.ano, reg.mes)
    _registrar(reg, "removeu", user_id)
    database.session.delete(reg)
    database.session.commit()
    g.pop("_ferias_janela", None)
    return nome
