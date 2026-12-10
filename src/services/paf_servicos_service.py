"""Abertura e fechamento dos serviços do PAF, por ano de referência.

Todo ano tem o evento do PAF, com três serviços que o super usuário abre e
fecha quando quiser em /paf/servicos (sem mexer no código):

- `pagamento`: o militar escolhe os 3 meses para receber o pagamento das férias;
- `usufruto`:  o militar envia as datas de usufruto;
- `validacao`: a chefia valida, altera ou indefere as datas de usufruto.

Ex.: fechar o usufruto, deixar alguns dias para os chefes validarem e depois
fechar a validação. Ano sem registro = serviço fechado. O super usuário
continua podendo lançar/validar mesmo com o serviço fechado.
"""
from __future__ import annotations

from datetime import datetime
from zoneinfo import ZoneInfo

from flask import g, has_app_context

from src import database
from src.models import PafServico, PafServicoHistorico, now_manaus_naive

MANAUS_TZ = ZoneInfo("America/Manaus")

SERVICO_PAGAMENTO = "pagamento"
SERVICO_USUFRUTO = "usufruto"
SERVICO_VALIDACAO = "validacao"

SERVICOS_PAF = {
    SERVICO_PAGAMENTO: {
        "nome": "Escolha dos meses de pagamento",
        "descricao": "O militar escolhe as 3 opções de mês para receber o pagamento das férias.",
        "icone": "bi-cash-coin",
    },
    SERVICO_USUFRUTO: {
        "nome": "Solicitação das datas de usufruto",
        "descricao": "O militar envia (ou ajusta) as datas em que vai tirar as férias.",
        "icone": "bi-calendar-plus",
    },
    SERVICO_VALIDACAO: {
        "nome": "Validação da chefia",
        "descricao": "Chefes, diretores e comandantes validam, alteram ou indeferem as datas do efetivo.",
        "icone": "bi-patch-check",
    },
}

# Como estava no código quando o painel entrou (dez/2026), para o ano seguinte:
# mês de pagamento já fechado, usufruto e validação abertos.
_SITUACAO_INICIAL = {SERVICO_PAGAMENTO: False, SERVICO_USUFRUTO: True, SERVICO_VALIDACAO: True}

_tabela_verificada = False


def ano_paf_padrao() -> int:
    """O PAF é sempre do ano seguinte."""
    return datetime.now(MANAUS_TZ).year + 1


def garantir_tabela_servicos_paf() -> None:
    """Cria as tabelas na primeira vez e grava a situação de hoje para o
    próximo ano (uma vez só). Se o usuário do banco não puder criar tabela,
    rode unificacao/sql/006_paf_servicos.sql."""
    global _tabela_verificada
    if _tabela_verificada:
        return
    try:
        PafServico.__table__.create(bind=database.engine, checkfirst=True)
        PafServicoHistorico.__table__.create(bind=database.engine, checkfirst=True)
        if not database.session.query(PafServico.id).first():
            ano = ano_paf_padrao()
            agora = now_manaus_naive()
            for servico, aberto in _SITUACAO_INICIAL.items():
                database.session.add(PafServico(
                    ano_referencia=ano, servico=servico, aberto=aberto, atualizado_em=agora))
            database.session.commit()
        _tabela_verificada = True
    except Exception:
        database.session.rollback()
        raise


def _cache() -> dict:
    if not has_app_context():
        return {}
    if not hasattr(g, "_paf_servicos_cache"):
        g._paf_servicos_cache = {}
    return g._paf_servicos_cache


def obter_servico(servico: str, ano: int) -> PafServico | None:
    garantir_tabela_servicos_paf()
    return PafServico.query.filter_by(ano_referencia=int(ano), servico=servico).first()


def servico_paf_aberto(servico: str, ano: int | None = None) -> bool:
    """O serviço está aberto agora para o ano? Fecha sozinho depois de `fecha_em`."""
    ano = int(ano or ano_paf_padrao())
    cache = _cache()
    chave = (servico, ano)
    if chave in cache:
        return cache[chave]
    reg = obter_servico(servico, ano)
    aberto = bool(reg and reg.aberto and (reg.fecha_em is None or now_manaus_naive() < reg.fecha_em))
    cache[chave] = aberto
    return aberto


def situacao_servicos(ano: int) -> list[dict]:
    """Os três serviços do ano, para o painel do super usuário."""
    garantir_tabela_servicos_paf()
    regs = {r.servico: r for r in PafServico.query.filter_by(ano_referencia=int(ano)).all()}
    agora = now_manaus_naive()
    saida = []
    for cod, info in SERVICOS_PAF.items():
        reg = regs.get(cod)
        prazo_vencido = bool(reg and reg.aberto and reg.fecha_em and agora >= reg.fecha_em)
        saida.append({
            "codigo": cod,
            **info,
            "registro": reg,
            "aberto": bool(reg and reg.aberto and not prazo_vencido),
            "prazo_vencido": prazo_vencido,
            "fecha_em": reg.fecha_em if reg else None,
        })
    return saida


def anos_servicos_paf() -> list[int]:
    """Anos que aparecem no painel: os que já têm registro, o atual e o próximo."""
    garantir_tabela_servicos_paf()
    anos = {r[0] for r in database.session.query(PafServico.ano_referencia).distinct().all()}
    proximo = ano_paf_padrao()
    anos |= {proximo - 1, proximo}
    return sorted(anos, reverse=True)


def alterar_servico_paf(*, servico: str, ano: int, aberto: bool, fecha_em: datetime | None,
                        user_id: int | None) -> PafServico:
    """Abre ou fecha um serviço (e o prazo opcional para fechar sozinho)."""
    if servico not in SERVICOS_PAF:
        raise ValueError("Serviço do PAF inválido.")
    if not (2000 <= int(ano) <= 2100):
        raise ValueError("Ano inválido.")
    agora = now_manaus_naive()
    if not aberto:
        fecha_em = None
    elif fecha_em and fecha_em <= agora:
        raise ValueError("O prazo para fechar sozinho tem que ser no futuro.")

    reg = obter_servico(servico, ano)
    if reg is None:
        reg = PafServico(ano_referencia=int(ano), servico=servico)
        database.session.add(reg)
    estava_aberto = bool(reg.aberto)
    reg.aberto = bool(aberto)
    reg.fecha_em = fecha_em
    reg.atualizado_por_user_id = user_id
    reg.atualizado_em = agora

    if aberto and estava_aberto:
        acao = "prazo"
    else:
        acao = "abriu" if aberto else "fechou"
    database.session.add(PafServicoHistorico(
        ano_referencia=int(ano), servico=servico, acao=acao, fecha_em=fecha_em, user_id=user_id, em=agora))
    database.session.commit()
    _cache().clear()
    return reg


def historico_servicos(ano: int, limite: int = 100) -> list[PafServicoHistorico]:
    garantir_tabela_servicos_paf()
    return (
        PafServicoHistorico.query.filter_by(ano_referencia=int(ano))
        .order_by(PafServicoHistorico.em.desc(), PafServicoHistorico.id.desc())
        .limit(limite).all()
    )
