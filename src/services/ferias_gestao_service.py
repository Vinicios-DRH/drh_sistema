"""Consultas da tela de Gestão de Férias (/ferias, super usuário e DRH).

A tela antiga carregava a lista pelo DataTables (/ferias_dados) e mostrava
dezenas de campos editáveis por linha. A tela nova pede aqui, numa só
requisição, a página da lista já filtrada e ordenada no banco e os
indicadores do exercício. Nada aqui grava: o salvamento continua em
/pafs/update, com as mesmas validações de src/services/paf_service.py.

Situação do PAF de cada militar no exercício (calculada no banco, para que
o filtro, a contagem e a paginação usem a mesma regra):

- sem_paf: não há PAF no ano, ou o PAF existe sem nenhum período lançado
  (ex.: criado só para marcar a exceção de virada de ano);
- inconsistente: a soma dos dias passa do direito do militar (30, ou 40 para
  quem está na lista do raio-X), ou um período tem dias sem data de início
  (ou data sem dias). O Super User grava sem validação, então isso existe;
- completo: a soma dos dias é igual ao direito;
- parcial: tem dias lançados, mas menos que o direito.
"""
from __future__ import annotations

from datetime import date, timedelta
from typing import Optional

from sqlalchemy import and_, case, func, literal, or_, select
from sqlalchemy.orm import aliased

from src import database
from src.models import Ferias40Dias, Militar, MilitarObmFuncao, Obm, Paf, PostoGrad, Quadro, User
from src.services.paf_service import NOMES_MESES, garantir_tabela_40_dias

SITUACAO_SEM_PAF = "sem_paf"
SITUACAO_PARCIAL = "parcial"
SITUACAO_COMPLETO = "completo"
SITUACAO_INCONSISTENTE = "inconsistente"
SITUACOES = (SITUACAO_COMPLETO, SITUACAO_PARCIAL, SITUACAO_SEM_PAF, SITUACAO_INCONSISTENTE)

VINCULOS = ("ativos", "inativos", "todos")

POR_PAGINA_PERMITIDOS = (10, 25, 50, 100)
POR_PAGINA_PADRAO = 25

# Hierarquia pelos ids de posto_graduacao do SIGA (mesma ordem do painel de
# usufruto): CEL primeiro, civil e sem posto por último.
ORDEM_POSTO = {14: 1, 13: 2, 12: 3, 11: 4, 10: 5, 9: 6, 18: 7, 8: 8, 7: 9, 6: 10,
               5: 11, 4: 12, 3: 13, 16: 14, 2: 15, 1: 16, 17: 17}

_ORDEM_SITUACAO = {SITUACAO_INCONSISTENTE: 1, SITUACAO_SEM_PAF: 2, SITUACAO_PARCIAL: 3, SITUACAO_COMPLETO: 4}


def _expressoes(Pf):
    """Expressões SQL de direito, total de dias e situação para o PAF `Pf`
    (alias de Paf já juntado ao Militar) e a lista dos 40 dias."""
    garantir_tabela_40_dias()
    f40 = (
        select(Ferias40Dias.militar_id.label("militar_id"))
        .where(Ferias40Dias.ativo.is_(True))
        .distinct()
        .subquery("f40")
    )
    direito = case((f40.c.militar_id.isnot(None), 40), else_=30)

    pares = (
        (Pf.qtd_dias_primeiro_periodo, Pf.primeiro_periodo_ferias),
        (Pf.qtd_dias_segundo_periodo, Pf.segundo_periodo_ferias),
        (Pf.qtd_dias_terceiro_periodo, Pf.terceiro_periodo_ferias),
    )
    qtds = [func.coalesce(q, 0) for q, _ in pares]
    total = qtds[0] + qtds[1] + qtds[2]
    periodo_incompleto = or_(*[
        or_(and_(qtd > 0, inicio.is_(None)), and_(qtd == 0, inicio.isnot(None)))
        for qtd, (_, inicio) in zip(qtds, pares)
    ])

    situacao = case(
        (Pf.id.is_(None), literal(SITUACAO_SEM_PAF)),
        (or_(total > direito, periodo_incompleto), literal(SITUACAO_INCONSISTENTE)),
        (total == 0, literal(SITUACAO_SEM_PAF)),
        (total == direito, literal(SITUACAO_COMPLETO)),
        else_=literal(SITUACAO_PARCIAL),
    )
    return f40, direito, total, situacao


def _base(ano: int, filtros: dict):
    """Query base (sem colunas escolhidas) com os filtros, menos a situação.
    Devolve também os aliases e expressões usados por quem chama."""
    Pf = aliased(Paf)
    Pg = aliased(PostoGrad)
    Qd = aliased(Quadro)
    f40, direito, total, situacao = _expressoes(Pf)

    def aplicar(query):
        query = (
            query.select_from(Militar)
            .outerjoin(Pf, and_(Pf.militar_id == Militar.id, Pf.ano_referencia == ano))
            .outerjoin(f40, f40.c.militar_id == Militar.id)
            .outerjoin(Pg, Pg.id == Militar.posto_grad_id)
            .outerjoin(Qd, Qd.id == Militar.quadro_id)
        )

        vinculo = filtros.get("vinculo") or "ativos"
        if vinculo == "ativos":
            query = query.filter(Militar.inativo.is_(False))
        elif vinculo == "inativos":
            query = query.filter(Militar.inativo.is_(True))

        termo = (filtros.get("q") or "").strip()
        if termo:
            like = f"%{termo}%"
            query = query.filter(or_(Militar.nome_completo.ilike(like), Militar.matricula.ilike(like)))

        if filtros.get("posto_grad_id"):
            if filtros["posto_grad_id"] == -1:  # sem posto (civis)
                query = query.filter(Militar.posto_grad_id.is_(None))
            else:
                query = query.filter(Militar.posto_grad_id == filtros["posto_grad_id"])

        if filtros.get("quadro_id"):
            query = query.filter(Militar.quadro_id == filtros["quadro_id"])

        if filtros.get("obm_id"):
            # Qualquer lotação ativa no SIGDP (/militares), como no /ferias-chefe.
            query = query.filter(
                select(MilitarObmFuncao.id)
                .where(MilitarObmFuncao.militar_id == Militar.id,
                       MilitarObmFuncao.obm_id == filtros["obm_id"],
                       MilitarObmFuncao.data_fim.is_(None))
                .exists()
            )

        inicio = filtros.get("inicio_mes")
        if inicio:
            # Algum dos 3 períodos começa no mês (mesma regra das barras do gráfico).
            query = query.filter(or_(*[
                func.extract("month", col) == inicio
                for col in (Pf.primeiro_periodo_ferias, Pf.segundo_periodo_ferias, Pf.terceiro_periodo_ferias)
            ]))

        mes = filtros.get("mes")
        if mes == "__sem__":
            query = query.filter(or_(Pf.mes_usufruto.is_(None), Pf.mes_usufruto == ""))
        elif mes:
            query = query.filter(Pf.mes_usufruto == mes)

        return query

    return aplicar, Pf, Pg, Qd, direito, total, situacao


def _ordem(chave: str, direcao: str, Pf, Pg, Qd, situacao):
    desc = direcao == "desc"
    ordem_posto = case(
        *[(Militar.posto_grad_id == pid, peso) for pid, peso in ORDEM_POSTO.items()],
        else_=99,
    )
    ordem_mes = case(*[(Pf.mes_usufruto == nome, n) for nome, n in NOMES_MESES.items()], else_=13)
    ordem_sit = case(*[(situacao == s, n) for s, n in _ORDEM_SITUACAO.items()], else_=9)

    colunas = {
        "nome": [Militar.nome_completo],
        "posto": [ordem_posto, Militar.nome_completo],
        "matricula": [Militar.matricula],
        "quadro": [Qd.quadro, Militar.nome_completo],
        "mes": [ordem_mes, Militar.nome_completo],
        "situacao": [ordem_sit, Militar.nome_completo],
        "alteracao": [func.coalesce(Pf.data_alteracao, literal(date(1900, 1, 1))), Militar.nome_completo],
    }.get(chave) or [ordem_posto, Militar.nome_completo]

    principal = colunas[0].desc() if desc else colunas[0].asc()
    return [principal, *colunas[1:], Militar.id]


def _obm_principal():
    """Sigla da OBM atual do militar (lotação ativa no SIGDP; a principal,
    tipo 1, primeiro)."""
    return (
        select(Obm.sigla)
        .join(MilitarObmFuncao, MilitarObmFuncao.obm_id == Obm.id)
        .where(MilitarObmFuncao.militar_id == Militar.id, MilitarObmFuncao.data_fim.is_(None))
        .order_by(func.coalesce(MilitarObmFuncao.tipo, 9), MilitarObmFuncao.id.desc())
        .limit(1)
        .correlate(Militar)
        .scalar_subquery()
    )


def _iso(d: Optional[date]) -> str:
    return d.isoformat() if d else ""


def _periodo(numero: int, qtd, inicio: Optional[date], fim: Optional[date]) -> dict:
    qtd = int(qtd or 0)
    estado = "vazio"
    aviso = ""
    if qtd and inicio:
        estado = "ok"
        esperado = inicio + timedelta(days=qtd - 1)
        if fim and fim != esperado:
            estado = "inconsistente"
            aviso = f"Fim gravado ({fim.strftime('%d/%m/%Y')}) não confere com início + {qtd} dias."
        elif inicio.year != (fim or esperado).year:
            aviso = "Período atravessa a virada do ano."
    elif qtd and not inicio:
        estado, aviso = "inconsistente", f"{qtd} dias sem data de início."
    elif inicio and not qtd:
        estado, aviso = "inconsistente", "Data de início sem quantidade de dias."
    return {
        "numero": numero,
        "dias": qtd,
        "inicio": _iso(inicio),
        "fim": _iso(fim),
        "estado": estado,
        "aviso": aviso,
    }


def consultar_gestao_ferias(ano: int, filtros: dict, ordem: str = "posto", direcao: str = "asc",
                            pagina: int = 1, por_pagina: int = POR_PAGINA_PADRAO) -> dict:
    """Página da lista + total filtrado + indicadores do exercício.

    Os indicadores respeitam os mesmos filtros da lista, exceto a situação:
    assim cada indicador mostra quantos registros aquele filtro rápido traz."""
    aplicar, Pf, Pg, Qd, direito, total, situacao = _base(ano, filtros)
    sessao = database.session

    # ---- indicadores (uma consulta agregada)
    def soma(s):
        return func.coalesce(func.sum(case((situacao == s, 1), else_=0)), 0)

    agg = aplicar(sessao.query(
        func.count(Militar.id),
        soma(SITUACAO_COMPLETO), soma(SITUACAO_PARCIAL),
        soma(SITUACAO_SEM_PAF), soma(SITUACAO_INCONSISTENTE),
    )).one()
    total_militares = int(agg[0] or 0)
    indicadores = {
        "total": total_militares,
        SITUACAO_COMPLETO: int(agg[1] or 0),
        SITUACAO_PARCIAL: int(agg[2] or 0),
        SITUACAO_SEM_PAF: int(agg[3] or 0),
        SITUACAO_INCONSISTENTE: int(agg[4] or 0),
    }
    indicadores["percentual_completo"] = (
        round(100 * indicadores[SITUACAO_COMPLETO] / total_militares, 1) if total_militares else 0.0
    )
    com_paf = total_militares - indicadores[SITUACAO_SEM_PAF]
    indicadores["percentual_preenchimento"] = round(100 * com_paf / total_militares, 1) if total_militares else 0.0

    # ---- lista
    situacao_filtro = filtros.get("situacao")
    if situacao_filtro in SITUACOES:
        total_filtrado = indicadores[situacao_filtro]
    else:
        total_filtrado = total_militares

    por_pagina = por_pagina if por_pagina in POR_PAGINA_PERMITIDOS else POR_PAGINA_PADRAO
    paginas = max(1, -(-total_filtrado // por_pagina))
    pagina = min(max(1, pagina), paginas)

    Usuario = aliased(User)
    query = aplicar(sessao.query(
        Militar.id, Militar.nome_completo, Militar.matricula, Militar.inativo,
        Militar.posto_grad_id, Pg.sigla, Qd.quadro, _obm_principal(),
        Pf.id, Pf.mes_usufruto,
        Pf.qtd_dias_primeiro_periodo, Pf.primeiro_periodo_ferias, Pf.fim_primeiro_periodo,
        Pf.qtd_dias_segundo_periodo, Pf.segundo_periodo_ferias, Pf.fim_segundo_periodo,
        Pf.qtd_dias_terceiro_periodo, Pf.terceiro_periodo_ferias, Pf.fim_terceiro_periodo,
        Pf.excecao_virada_ano, Pf.data_alteracao,
        Usuario.nome, Usuario.email,
        direito, total, situacao,
    )).outerjoin(Usuario, Usuario.id == Pf.usuario_id)
    if situacao_filtro in SITUACOES:
        query = query.filter(situacao == situacao_filtro)

    linhas = (
        query.order_by(*_ordem(ordem, direcao, Pf, Pg, Qd, situacao))
        .offset((pagina - 1) * por_pagina)
        .limit(por_pagina)
        .all()
    )

    itens = []
    for r in linhas:
        (mid, nome, matricula, inativo, posto_id, posto, quadro, obm,
         paf_id, mes, q1, i1, f1, q2, i2, f2, q3, i3, f3,
         excecao, alterado_em, u_nome, u_email, dir_dias, total_dias, sit) = r
        itens.append({
            "id": mid,
            "nome": nome or "",
            "matricula": matricula or "",
            "posto": posto or "",
            "quadro": quadro or "",
            "obm": obm or "",
            "inativo": bool(inativo),
            "tem_paf": paf_id is not None,
            "mes_usufruto": mes or "",
            "periodos": [_periodo(1, q1, i1, f1), _periodo(2, q2, i2, f2), _periodo(3, q3, i3, f3)],
            "excecao_virada_ano": bool(excecao),
            "direito_dias": int(dir_dias or 30),
            "total_dias": int(total_dias or 0),
            "situacao": sit,
            "alterado_por": (u_nome or u_email or "") if paf_id else "",
            "alterado_em": alterado_em.strftime("%d/%m/%Y %H:%M") if (paf_id and alterado_em) else "",
            "alterado_em_iso": alterado_em.isoformat() if (paf_id and alterado_em) else "",
        })

    return {
        "ano": ano,
        "pagina": pagina,
        "paginas": paginas,
        "por_pagina": por_pagina,
        "total_filtrado": total_filtrado,
        "indicadores": indicadores,
        "itens": itens,
    }


def opcoes_filtros_ferias() -> dict:
    """Postos/graduações e quadros para os filtros da tela."""
    postos = PostoGrad.query.all()
    postos.sort(key=lambda p: (ORDEM_POSTO.get(p.id, 99), p.sigla or ""))
    quadros = Quadro.query.order_by(Quadro.quadro.asc()).all()
    # Só OBMs com alguém lotado hoje, para a lista não trazer OBMs extintas.
    obms = (
        Obm.query
        .filter(select(MilitarObmFuncao.id)
                .where(MilitarObmFuncao.obm_id == Obm.id, MilitarObmFuncao.data_fim.is_(None))
                .exists())
        .order_by(Obm.sigla.asc())
        .all()
    )
    return {
        "obms": [{"id": o.id, "sigla": o.sigla or o.nomeObm or str(o.id)} for o in obms],
        "postos": [{"id": p.id, "sigla": p.sigla or p.nomePostoGrad or str(p.id)} for p in postos],
        "quadros": [{"id": q.id, "sigla": q.quadro or q.descricao or str(q.id)} for q in quadros],
    }


def contar_ferias_por_mes_geral(ano: int, filtros: Optional[dict] = None) -> list[dict]:
    """Para o gráfico da tela: por mês do ano, quantos períodos de férias
    começam e quantos militares (distintos) têm algum período começando,
    entre os PAFs do exercício. Usa os mesmos filtros da lista (menos o
    próprio mês de início), para que clicar numa barra traga na lista
    exatamente os militares contados nela."""
    filtros = dict(filtros or {"vinculo": "ativos"})
    filtros.pop("inicio_mes", None)
    aplicar, Pf, _pg, _qd, _direito, _total, situacao = _base(ano, filtros)
    query = aplicar(database.session.query(
        Militar.id, Pf.primeiro_periodo_ferias, Pf.segundo_periodo_ferias, Pf.terceiro_periodo_ferias,
    )).filter(Pf.id.isnot(None))
    if filtros.get("situacao") in SITUACOES:
        query = query.filter(situacao == filtros["situacao"])
    rows = query.all()
    periodos = [0] * 12
    militares = [set() for _ in range(12)]
    for militar_id, *inicios in rows:
        for inicio in inicios:
            if inicio:
                periodos[inicio.month - 1] += 1
                militares[inicio.month - 1].add(militar_id)
    nomes = list(NOMES_MESES.keys())
    return [
        {"numero": i + 1, "mes": nomes[i], "periodos": periodos[i], "militares": len(militares[i])}
        for i in range(12)
    ]
