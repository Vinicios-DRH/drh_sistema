import json
from datetime import date, datetime

import pytz
from flask import request
from sqlalchemy import and_, func, or_

from src import bcrypt, database
from src.caminhos import arquivo_src
# ids dos cadastros de apoio = ids do SIGA (banco unificado)
from src.models import (
    LicencaEspecial,
    LicencaParaTratamentoDeSaude,
    Militar,
    MilitaresAgregados,
    MilitaresADisposicao,
    User,
    Obm,
    MilitarObmFuncao,
    PERFIL_ADMIN,
)


def _periodo_vigente_expr(inicio_col, fim_col):
    # Defesa Civil nunca vence (o militar pode ficar lá indefinidamente) já
    # está coberto aqui sem precisar de exceção: sincronizar_blocos_
    # funcionais (militar_situacao_service.py) nunca deixa `fim_col` ser
    # preenchido enquanto o destino continuar Defesa Civil, então esses
    # registros sempre caem no `fim_col.is_(None)` abaixo. Se `fim_col` tem
    # valor, é porque o registro foi encerrado de verdade (o militar saiu de
    # lá) — nesse caso é certo respeitar o término normalmente.
    hoje = date.today()
    return and_(
        inicio_col.isnot(None),
        inicio_col <= hoje,
        or_(
            fim_col.is_(None),
            fim_col >= hoje
        )
    )


def _periodo_incompleto_expr(inicio_col, fim_col):
    return or_(
        inicio_col.is_(None),
        fim_col.is_(None)
    )


def obter_estatisticas_militares():
    """
    Executa as consultas necessárias e retorna os resultados em um dicionário.
    Todas as estatísticas consideram apenas militares ATIVOS (inativo = False).
    Situações com período usam somente registros VIGENTES.
    """

    militares_ativos = Militar.query.filter(Militar.inativo.is_(False))

    # Totais gerais
    efetivo_total = militares_ativos.count()

    efetivo_total_sem_civis = militares_ativos.filter(
        Militar.tipo_servidor_id != 2  # civil: no banco unificado é o tipo da ficha do SIGA
    ).count()

    efetivo_civis = militares_ativos.filter(
        Militar.tipo_servidor_id == 2  # civil
    ).count()

    oficiais_superiores = militares_ativos.filter(
        Militar.posto_grad_id.in_([14, 13, 12])
    ).count()

    oficiais_intermediarios = militares_ativos.filter(
        Militar.posto_grad_id == 11
    ).count()

    oficiais_subalternos = militares_ativos.filter(
        Militar.posto_grad_id.in_([10, 9])
    ).count()

    pracas = militares_ativos.filter(
        Militar.posto_grad_id.in_([16, 6, 5, 4, 3, 2, 1])
    ).count()

    # Mesmo critério das listagens /militares-a-disposicao e /militares-agregados
    # (situacoes_militares_service.py): um único registro (o mais recente) por
    # militar, e sem contar o alto comando (Comandante-Geral, Subcomandante-
    # Geral, Chefe do Estado-Maior Geral têm Situação/Modalidade de Agregado/
    # À Disposição só por formalidade administrativa, não operacional).
    from src.services.situacoes_militares_service import _ids_mais_recentes_por_militar
    from src.services.militar_situacao_service import (
        ids_alto_comando_excluidos_de_agregado_disposicao,
        militar_com_modalidade_a_disposicao_expr,
        militar_com_situacao_agregado_expr,
    )
    _excluidos_alto_comando = ids_alto_comando_excluidos_de_agregado_disposicao()

    # À disposição — só vigentes
    a_disposicao = (
        MilitaresADisposicao.query
        .join(Militar, Militar.id == MilitaresADisposicao.militar_id)
        .filter(Militar.inativo.is_(False))
        .filter(MilitaresADisposicao.id.in_(_ids_mais_recentes_por_militar(MilitaresADisposicao)))
        .filter(MilitaresADisposicao.militar_id.notin_(_excluidos_alto_comando))
        .filter(militar_com_modalidade_a_disposicao_expr())
        .filter(_periodo_vigente_expr(
            MilitaresADisposicao.inicio_periodo,
            MilitaresADisposicao.fim_periodo_disposicao
        ))
        .count()
    )

    # Agregados — só vigentes
    agregados_total = (
        MilitaresAgregados.query
        .join(Militar, Militar.id == MilitaresAgregados.militar_id)
        .filter(Militar.inativo.is_(False))
        .filter(MilitaresAgregados.id.in_(_ids_mais_recentes_por_militar(MilitaresAgregados)))
        .filter(MilitaresAgregados.militar_id.notin_(_excluidos_alto_comando))
        .filter(militar_com_situacao_agregado_expr())
        .filter(_periodo_vigente_expr(
            MilitaresAgregados.inicio_periodo,
            MilitaresAgregados.fim_periodo_agregacao
        ))
        .count()
    )

    agregados = (
        MilitaresAgregados.query
        .join(Militar, Militar.id == MilitaresAgregados.militar_id)
        .filter(Militar.inativo.is_(False))
        .filter(_periodo_vigente_expr(
            MilitaresAgregados.inicio_periodo,
            MilitaresAgregados.fim_periodo_agregacao
        ))
        # ajuste se esse ID não for o certo
        .filter(MilitaresAgregados.modalidade_id == 21)
        .count()
    )

    agregados_lts = (
        MilitaresAgregados.query
        .join(Militar, Militar.id == MilitaresAgregados.militar_id)
        .filter(Militar.inativo.is_(False))
        .filter(_periodo_vigente_expr(
            MilitaresAgregados.inicio_periodo,
            MilitaresAgregados.fim_periodo_agregacao
        ))
        # ajuste conforme tua regra real
        .filter(MilitaresAgregados.modalidade_id == 3)
        .count()
    )

    agregados_rr = (
        MilitaresAgregados.query
        .join(Militar, Militar.id == MilitaresAgregados.militar_id)
        .filter(Militar.inativo.is_(False))
        .filter(_periodo_vigente_expr(
            MilitaresAgregados.inicio_periodo,
            MilitaresAgregados.fim_periodo_agregacao
        ))
        # ajuste conforme tua regra real
        .filter(MilitaresAgregados.modalidade_id == 5)
        .count()
    )

    # Especialidades / saúde / localidade
    militares_combatentes = militares_ativos.filter(
        Militar.especialidade_id == 16
    ).count()

    militares_saude = militares_ativos.filter(
        Militar.especialidade_id.in_([14, 15, 17, 18, 25, 19, 20, 21, 22, 23, 24])
    ).count()

    cbc = militares_ativos.filter(Militar.localidade_id == 23).count()
    cbi = militares_ativos.filter(Militar.localidade_id == 19).count()

    # Quadros
    qobm = militares_ativos.filter(and_(
        Militar.posto_grad_id.in_([9, 10, 11, 12, 13, 14]),
        Militar.quadro_id == 2,
        Militar.especialidade_id == 16
    )).count()

    qoabm = militares_ativos.filter(and_(
        Militar.posto_grad_id.in_([9, 10, 11, 12, 13, 14]),
        Militar.quadro_id == 3
    )).count()

    qcobm_medico = militares_ativos.filter(and_(
        Militar.posto_grad_id.in_([9, 10, 11, 12, 13, 14]),
        Militar.quadro_id == 5,
        Militar.especialidade_id.in_([19, 20, 21])
    )).count()

    qcobm_enfermeiro = militares_ativos.filter(and_(
        Militar.posto_grad_id.in_([9, 10, 11, 12, 13, 14]),
        Militar.quadro_id == 5,
        Militar.especialidade_id == 18
    )).count()

    qcobm_dentista = militares_ativos.filter(and_(
        Militar.posto_grad_id.in_([9, 10, 11, 12, 13, 14]),
        Militar.quadro_id == 5,
        Militar.especialidade_id == 17
    )).count()

    qcobm_assistente_social = militares_ativos.filter(and_(
        Militar.posto_grad_id.in_([9, 10, 11, 12, 13, 14]),
        Militar.quadro_id == 5,
        Militar.especialidade_id == 15
    )).count()

    qcobm_farmaceutico = militares_ativos.filter(and_(
        Militar.posto_grad_id.in_([9, 10, 11, 12, 13, 14]),
        Militar.quadro_id == 5,
        Militar.especialidade_id == 25
    )).count()

    qcobm_al_01 = militares_ativos.filter(and_(
        Militar.posto_grad_id == 8,
        Militar.quadro_id == 5
    )).count()

    qobm_al_01 = militares_ativos.filter(and_(
        Militar.posto_grad_id == 7,
        Militar.quadro_id == 7,
        Militar.especialidade_id == 16
    )).count()

    qpbm = militares_ativos.filter(and_(
        Militar.posto_grad_id.in_([1, 2, 3, 4, 5, 6]),
        Militar.quadro_id == 1,
        Militar.especialidade_id == 16
    )).count()

    qpebm = militares_ativos.filter(and_(
        Militar.posto_grad_id == 6,
        Militar.quadro_id == 6,
        Militar.especialidade_id == 16
    )).count()

    qcpbm = militares_ativos.filter(and_(
        Militar.posto_grad_id.in_([1, 2, 3, 4, 5, 6]),
        Militar.quadro_id == 4,
        Militar.especialidade_id.in_([14, 22, 23, 24])
    )).count()

    # Situações por período vigente
    licenca_especial = (
        LicencaEspecial.query
        .join(Militar, Militar.id == LicencaEspecial.militar_id)
        .filter(Militar.inativo.is_(False))
        .filter(_periodo_vigente_expr(
            LicencaEspecial.inicio_periodo_le,
            LicencaEspecial.fim_periodo_le
        ))
        .count()
    )

    lts = (
        LicencaParaTratamentoDeSaude.query
        .join(Militar, Militar.id == LicencaParaTratamentoDeSaude.militar_id)
        .filter(Militar.inativo.is_(False))
        .filter(_periodo_vigente_expr(
            LicencaParaTratamentoDeSaude.inicio_periodo_lts,
            LicencaParaTratamentoDeSaude.fim_periodo_lts
        ))
        .count()
    )

    maternidade = militares_ativos.filter(
        Militar.modalidade_id == 21
    ).count()

    return {
        "efetivo_total": efetivo_total,
        "efetivo_total_sem_civis": efetivo_total_sem_civis,
        "efetivo_civis": efetivo_civis,
        "oficiais_superiores": oficiais_superiores,
        "oficiais_intermediarios": oficiais_intermediarios,
        "oficiais_subalternos": oficiais_subalternos,
        "qcobm_al_01": qcobm_al_01,
        "pracas": pracas,
        "a_disposicao": a_disposicao,
        "agregados_total": agregados_total,
        "agregados": agregados,
        "agregados_lts": agregados_lts,
        "agregados_rr": agregados_rr,
        "militares_combatentes": militares_combatentes,
        "militares_saude": militares_saude,
        "cbc": cbc,
        "cbi": cbi,
        "qobm": qobm,
        "licenca_especial": licenca_especial,
        "lts": lts,
        "maternidade": maternidade,
        "qoabm": qoabm,
        "qcobm_medico": qcobm_medico,
        "qcobm_enfermeiro": qcobm_enfermeiro,
        "qcobm_dentista": qcobm_dentista,
        "qcobm_assistente_social": qcobm_assistente_social,
        "qcobm_farmaceutico": qcobm_farmaceutico,
        "qobm_al_01": qobm_al_01,
        "qpbm": qpbm,
        "qpebm": qpebm,
        "qcpbm": qcpbm,
    }


def get_user_ip():
    # Verifica se o cabeçalho X-Forwarded-For está presente
    if request.headers.get("X-Forwarded-For"):
        # Pode conter múltiplos IPs, estou pegando o primeiro
        ip = request.headers.getlist("X-Forwarded-For")[0]
    else:
        # Fallback para o IP remoto
        ip = request.remote_addr
    return ip


def login_usuario(cpf, senha):
    user = User.conta_por_cpf(cpf, PERFIL_ADMIN)

    if user and bcrypt.check_password_hash(user.senha, senha):
        fuso_horario = pytz.timezone("America/Manaus")
        user.data_ultimo_acesso = datetime.now(fuso_horario)
        user.ip_address = get_user_ip()
        return user

    return None


def efetivo_oficiais_por_obm():
    """Retorna efetivo de oficiais ATIVOS por OBM."""
    oficiais_ids = [9, 10, 11, 12, 13, 14]

    resultados = (
        database.session.query(
            Obm.id,
            Obm.sigla,
            func.count(Militar.id).label("quantidade_oficiais"),
        )
        .join(MilitarObmFuncao, Obm.id == MilitarObmFuncao.obm_id)
        .join(Militar, Militar.id == MilitarObmFuncao.militar_id)
        .filter(
            Militar.posto_grad_id.in_(oficiais_ids),
            Militar.inativo.is_(False),
        )
        .group_by(Obm.id, Obm.sigla)
        .order_by(Obm.sigla)
        .all()
    )

    return [
        {
            "obm_id": r.id,
            "obm_sigla": r.sigla,
            "efetivo_oficiais": r.quantidade_oficiais,
        }
        for r in resultados
    ]


def dados_para_mapa():
    """
    Dados para o mapa: efetivo de oficiais ATIVOS por OBM,
    já com coordenadas do JSON.
    """
    resultado = (
        database.session.query(
            Obm.id,
            Obm.sigla,
            func.count(Militar.id).label("efetivo"),
        )
        .join(MilitarObmFuncao, Obm.id == MilitarObmFuncao.obm_id)
        .join(Militar, Militar.id == MilitarObmFuncao.militar_id)
        .filter(
            Militar.posto_grad_id.in_([9, 10, 11, 12, 13, 14]),  # oficiais
            Militar.inativo.is_(False),
        )
        .group_by(Obm.id, Obm.sigla)
        .all()
    )

    # Carrega coordenadas
    with open(arquivo_src("obm_coords.json"), "r", encoding="utf-8") as f:
        coords = json.load(f)

    coord_map = {item["id"]: item for item in coords}

    dados = []
    for obm_id, nome, efetivo in resultado:
        info = coord_map.get(obm_id)
        if info:
            dados.append(
                {
                    "nome": nome,
                    "cidade": info.get("cidade", "Desconhecida"),
                    "latitude": info["latitude"],
                    "longitude": info["longitude"],
                    "efetivo": efetivo,
                }
            )

    return dados
