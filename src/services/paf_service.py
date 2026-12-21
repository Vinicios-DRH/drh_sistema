"""Regras de negócio do PAF (Plano Anual de Férias) — um dos serviços
centrais do sistema, usado para planejar e controlar as férias de todos os
militares. As rotas em src/routes/ferias_pafs.py ficam só com a orquestração
HTTP; toda consulta, validação e gravação relacionada a férias mora aqui.
"""
from base64 import b64encode
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from io import BytesIO
from typing import Optional
from zoneinfo import ZoneInfo

from dateutil.relativedelta import relativedelta

import matplotlib.pyplot as plt
from flask import current_app
from flask_login import current_user
from openpyxl import Workbook
from openpyxl.styles import Font
from openpyxl.utils import get_column_letter
from sqlalchemy import and_, bindparam, case, func, or_, text
from sqlalchemy.orm import aliased, joinedload

from src import database
from src.authz import is_super, is_super_or_perm
from src.decorators.control import militar_esta_no_escopo, obms_permitidas_para_usuario
from src.models import (
    Meses,
    Militar,
    MilitarObmFuncao,
    Obm,
    Paf,
    PostoGrad,
    Quadro,
    User,
    now_manaus_naive,
)
from src.services.ferias_janela_service import janela_atual


# ---------------------------------------------------------------------------
# Vigência e datas
# ---------------------------------------------------------------------------

# Quem envia o PAF: a conta pessoal do militar (ATUALIZACAO CADASTRAL), as
# contas DRH e as contas de comando — toda função com "CHEFE", "DIRETOR" ou "COMANDANTE"/"CMT"
# no nome (chefe, diretor, subdiretor, comandante, subcomandante, diretor DRH,
# chefe DRH...) — sempre respeitando os postos
# liberados abaixo. DRH, super, suporte etc. não enviam por essas contas. Como é
# 1 PAF por militar/ano, quem tem mais de uma conta envia por uma só.
FUNCAO_USER_ATUALIZACAO_CADASTRAL = 12
TERMOS_FUNCAO_COMANDO = ("CHEFE", "DIRETOR", "COMANDANTE", "CMT")
# contas da DP que também enviam o próprio PAF (nome exato da função)
FUNCOES_DP_ENVIAM_PAF = frozenset({"DRH"})

# Veem o efetivo inteiro no PAF ("PAF do Efetivo"), homologam, reprovam, mexem
# na capacidade e na alocação em massa: DIRETOR DRH e SUPER USER (sempre) e
# qualquer usuário com a permissão PAF_HOMOLOGAR, dada em /admin/permissoes
# (vale para qualquer função de usuário).
FUNCOES_HOMOLOGAM_PAF = frozenset({"DIRETOR DRH", "SUPER USER"})
PERMISSAO_HOMOLOGAR_PAF = "PAF_HOMOLOGAR"


def _nome_funcao(user) -> str:
    funcao = getattr(user, "funcao_user", None)
    return (getattr(funcao, "ocupacao", None) or "").strip().upper()


def pode_homologar_paf(user) -> bool:
    if not user:
        return False
    if _nome_funcao(user) in FUNCOES_HOMOLOGAM_PAF:
        return True
    # permissão individual ativa (has_perm olha o usuário logado)
    from src.decorators.control import has_perm
    return has_perm(PERMISSAO_HOMOLOGAR_PAF)


def conta_envia_paf(user) -> bool:
    """O tipo de conta (função do usuário) pode enviar PAF? Não olha o posto."""
    if not user:
        return False
    if int(getattr(user, "funcao_user_id", 0) or 0) == FUNCAO_USER_ATUALIZACAO_CADASTRAL:
        return True
    nome = _nome_funcao(user)
    return nome in FUNCOES_DP_ENVIAM_PAF or any(termo in nome for termo in TERMOS_FUNCAO_COMANDO)

# Liberação em etapas, pelo POSTO do militar (usuário → militar pelo CPF).
#   Etapa atual: aberto para TODOS os postos (None). Para voltar a limitar,
#   use um frozenset de siglas, ex.: frozenset({"CEL", "TC", "MAJ"}).
PAF_POSTOS_LIBERADOS: Optional[frozenset] = None

# Período de solicitação do PAF (escolha dos meses de pagamento): aberto e
# fechado pelo super usuário em /paf/servicos (serviço "pagamento" do ano).
# Fechado = ninguém envia PAF novo (quem já enviou continua vendo "Minhas
# Solicitações" e pode corrigir um PAF reprovado pela DP).


def pode_enviar_paf(user, militar, ano: Optional[int] = None) -> bool:
    from src.services.paf_servicos_service import SERVICO_PAGAMENTO, servico_paf_aberto
    if not servico_paf_aberto(SERVICO_PAGAMENTO, ano):
        return False
    if not user or not militar:
        return False
    if not conta_envia_paf(user):
        return False
    if militar.inativo:
        return False  # inativo não envia (o PAF dele nem conta nas vagas)
    if PAF_POSTOS_LIBERADOS is None:
        return True
    sigla = militar.posto_grad.sigla if militar.posto_grad else ""
    return (sigla or "").strip().upper() in PAF_POSTOS_LIBERADOS


def paf_ano_vigente() -> int:
    return current_app.config.get('PAF_ANO_VIGENTE') or datetime.now(ZoneInfo('America/Manaus')).year


# Mês em que a tela da chefia (/ferias-chefe) já abre no ano seguinte: em
# dezembro o chefe passa a ver e ajustar as férias do próximo ano (as que ele
# validou no painel de usufruto do PAF). A janela de alteração é a mesma dos
# outros meses (/ferias/janela).
MES_ABRE_PROXIMO_ANO_FERIAS_CHEFE = 12


def anos_disponiveis_ferias_chefe() -> list[int]:
    """Anos que /ferias-chefe mostra: só um. Em dezembro é o próximo ano (o
    atual some); nos outros meses, o ano vigente."""
    return [ano_padrao_ferias_chefe()]


def ano_padrao_ferias_chefe() -> int:
    """Ano que /ferias-chefe abre quando nenhum é escolhido: em dezembro já é
    o próximo ano; nos outros meses, o ano vigente."""
    hoje = datetime.now(ZoneInfo('America/Manaus'))
    vigente = paf_ano_vigente()
    if hoje.month >= MES_ABRE_PROXIMO_ANO_FERIAS_CHEFE and vigente <= hoje.year:
        return vigente + 1
    return vigente


def parse_date(date_string):
    try:
        return datetime.strptime(date_string, '%Y-%m-%d').date()
    except (ValueError, TypeError):
        return None


def first_day_next_month(d: date) -> date:
    if d.month == 12:
        return date(d.year + 1, 1, 1)
    return date(d.year, d.month + 1, 1)


def validate_vacation_period(start_date, days):
    """As férias de um período não podem ultrapassar 31/12 do ano seguinte
    ao atual (regra de negócio do PAF)."""
    next_year = date.today().year + 1
    end_date = start_date + timedelta(days=days - 1)
    if end_date > date(next_year, 12, 31):
        raise ValueError("As férias não podem ultrapassar 31 de dezembro.")


# Militares com direito a 40 dias de férias (trabalham expostos a raio-x:
# dentistas, técnicos de RX...). Fonte ÚNICA para o PAF (/paf) e para o módulo
# de Férias (/ferias-chefe). A lista fica no BANCO (tabela sigdp_ferias_40_dias)
# e o super usuário mantém em /paf/40-dias. Estes 19 ids eram a lista fixa do
# código: entram no banco uma vez, na primeira vez que o sistema sobe.
IDS_40_DIAS_ORIGINAIS = (
    1, 251, 356, 387, 410, 463, 506, 513, 612,
    676, 702, 749, 768, 798, 888, 902, 946, 948, 1026,
)


class _Militares40Dias:
    """Funciona como o conjunto fixo de antes (`id in ...`, `sorted(...)`),
    mas lê do banco. Guarda por alguns segundos para não consultar o banco a
    cada militar de uma lista; quem altera chama `invalidar()`."""
    VALIDADE_SEGUNDOS = 30

    def __init__(self):
        self._ids = None
        self._lido_em = 0.0

    def _carregar(self):
        import time
        agora = time.monotonic()
        if self._ids is None or agora - self._lido_em > self.VALIDADE_SEGUNDOS:
            from src.models import Ferias40Dias
            garantir_tabela_40_dias()
            self._ids = frozenset(
                r[0] for r in database.session.query(Ferias40Dias.militar_id)
                .filter(Ferias40Dias.ativo.is_(True)).all()
            )
            self._lido_em = agora
        return self._ids

    def invalidar(self):
        self._ids = None

    def __contains__(self, militar_id):
        return militar_id in self._carregar()

    def __iter__(self):
        return iter(self._carregar())

    def __len__(self):
        return len(self._carregar())


MILITARES_40_DIAS_IDS = _Militares40Dias()
_tabela_40_verificada = False


def garantir_tabela_40_dias():
    """Cria a tabela se não existir e, se ela estiver vazia, grava a lista que
    estava no código (uma vez só: depois disso nada é apagado da tabela)."""
    global _tabela_40_verificada
    if _tabela_40_verificada:
        return
    from src.models import Ferias40Dias
    try:
        # Usa a MESMA conexão da sessão da requisição. Com database.engine o
        # CREATE TABLE ia por outra conexão e, no MySQL, ficava esperando o
        # metadata lock da transação aberta da própria requisição (que já leu
        # usuário/militar), enquanto a requisição esperava o CREATE: o
        # servidor travava sem erro na primeira abertura num banco sem a tabela.
        Ferias40Dias.__table__.create(bind=database.session.connection(), checkfirst=True)
        if not database.session.query(Ferias40Dias.id).first():
            existentes = {
                r[0] for r in database.session.execute(
                    text("SELECT id FROM servidor_publico WHERE id IN :ids").bindparams(
                        bindparam("ids", expanding=True)), {"ids": list(IDS_40_DIAS_ORIGINAIS)})
            }
            for militar_id in IDS_40_DIAS_ORIGINAIS:
                if militar_id in existentes:
                    database.session.add(Ferias40Dias(
                        militar_id=militar_id, ativo=True,
                        motivo="Lista anterior (estava fixa no código do SIGDP)"))
            database.session.commit()
        _tabela_40_verificada = True
    except Exception:
        database.session.rollback()
        raise

# 40 dias = 20 + 20, obrigatoriamente: um período de 20 dias em cada semestre
# do ano (Lei 1.234/1950: "20 dias consecutivos de férias por semestre").
# Conta pelos MESES do calendário, não por 180 dias corridos: o 1º período
# começa entre janeiro e junho e o 2º entre julho e dezembro, terminando até
# 31/12 do mesmo ano. Ex.: 28/06 + 12/12 e 11/02 + 05/07 são válidos.
DIAS_PERIODO_40 = 20
ULTIMO_MES_1O_SEMESTRE = 6
# Vale a partir do PAF 2027; férias de anos anteriores já lançadas ficam como estão.
ANO_INICIO_REGRA_40 = 2027


def pode_ter_40_dias(militar) -> bool:
    return bool(militar) and militar.id in MILITARES_40_DIAS_IDS


def calcular_direito_dias_ferias(militar) -> int:
    return 40 if pode_ter_40_dias(militar) else 30


# Valores possíveis por período — mesmo conjunto oferecido nos <select> da
# tela da chefia (partial_tabela_obm.html). Uma requisição direta ao
# endpoint (fora da tela) não pode conseguir gravar um valor fora disso.
OPCOES_QTD_DIAS_POR_PERIODO = {
    1: {0, 10, 15, 20, 30, 40},
    2: {0, 10, 15, 20},
    3: {0, 10},
}


NOMES_MESES = {
    "Janeiro": 1, "Fevereiro": 2, "Março": 3, "Abril": 4, "Maio": 5, "Junho": 6,
    "Julho": 7, "Agosto": 8, "Setembro": 9, "Outubro": 10, "Novembro": 11, "Dezembro": 12,
}


def calcular_janela_edicao_paf(ano: int) -> dict:
    """Calcula, para o ano de referência da tabela da OBM, a partir de qual
    data um usuário comum pode marcar férias (não é permitido marcar no
    passado). SUPER USER não tem essa trava e pode editar qualquer data."""
    if is_super():
        return {
            "min_iso": f"{ano}-01-01",
            "min_year": 0,
            "min_month": 1,
            "bloqueio_mes_atual": False,
            "is_super": True,
        }

    min_global = first_day_next_month(datetime.now().date())
    min_year = min_global.year
    min_month = min_global.month

    if ano < min_year:
        min_iso = f"{ano}-12-31"
    elif ano == min_year:
        min_iso = min_global.isoformat()
    else:
        min_iso = f"{ano}-01-01"

    return {
        "min_iso": min_iso,
        "min_year": min_year,
        "min_month": min_month,
        "bloqueio_mes_atual": True,
        "is_super": False,
    }


# ---------------------------------------------------------------------------
# Acesso por OBM
# ---------------------------------------------------------------------------

def usuario_tem_acesso_obm(obm_id: int) -> bool:
    """SUPER USER acessa qualquer OBM; os demais, só as OBMs sob sua gestão."""
    if is_super():
        return True
    return obm_id in obms_permitidas_para_usuario(current_user)


# ---------------------------------------------------------------------------
# Listagem / DataTables (tela "Férias" do super usuário)
# ---------------------------------------------------------------------------

def montar_query_pafs_datatable(ano: int, search_value: Optional[str]):
    """Monta a query base (Militar + Paf do ano + Usuário que alterou) usada
    pelo DataTables server-side da tela de férias."""
    Usuario = aliased(User)
    query = (
        database.session.query(Militar, Paf, Usuario)
        .outerjoin(
            Paf,
            and_(Militar.id == Paf.militar_id, Paf.ano_referencia == ano)
        )
        .outerjoin(Usuario, Usuario.id == Paf.usuario_id)
    )

    if search_value:
        query = query.filter(
            (Militar.nome_completo.ilike(f'%{search_value}%')) |
            (Militar.matricula.ilike(f'%{search_value}%')) |
            (Militar.quadro.has(quadro=search_value))
        )

    return query


def serializar_linha_paf_datatable(militar: Militar, paf: Optional[Paf], usuario: Optional[User]) -> dict:
    return {
        "posto_grad": militar.posto_grad.sigla if militar.posto_grad else "",
        "nome_completo": militar.nome_completo,
        "matricula": militar.matricula,
        "quadro": militar.quadro.quadro if militar.quadro else "",

        "mes_usufruto": paf.mes_usufruto if paf else "",
        "qtd_dias_1": paf.qtd_dias_primeiro_periodo if paf else "",
        "inicio_1": str(paf.primeiro_periodo_ferias) if paf and paf.primeiro_periodo_ferias else "",
        "fim_1": str(paf.fim_primeiro_periodo) if paf and paf.fim_primeiro_periodo else "",
        "qtd_dias_2": paf.qtd_dias_segundo_periodo if paf else "",
        "inicio_2": str(paf.segundo_periodo_ferias) if paf and paf.segundo_periodo_ferias else "",
        "fim_2": str(paf.fim_segundo_periodo) if paf and paf.fim_segundo_periodo else "",
        "qtd_dias_3": paf.qtd_dias_terceiro_periodo if paf else "",
        "inicio_3": str(paf.terceiro_periodo_ferias) if paf and paf.terceiro_periodo_ferias else "",
        "fim_3": str(paf.fim_terceiro_periodo) if paf and paf.fim_terceiro_periodo else "",

        "alterado_por": (
            usuario.nome if (paf and usuario and getattr(usuario, "nome", None))
            else (usuario.email if (paf and usuario and getattr(usuario, "email", None)) else "")
        ),
        "alterado_em": (
            paf.data_alteracao.strftime("%d/%m/%Y %H:%M")
            if (paf and paf.data_alteracao) else ""
        ),

        "id": militar.id,
    }


# ---------------------------------------------------------------------------
# Militares sem PAF cadastrado
# ---------------------------------------------------------------------------

def listar_militares_sem_paf():
    """Militares com vínculo de OBM ativo que ainda não têm PAF registrado,
    ordenados por prioridade de OBM (Gabinete do Subcomandante-Geral primeiro)
    e depois pela hierarquia de posto/graduação."""
    subquery_pafs = database.session.query(Paf.militar_id).subquery()

    prioridade_obm = case(
        (Obm.sigla == 'GAB SUBCMT-GERAL', 1),
        else_=2
    )

    ordem_posto = case(
        (PostoGrad.sigla == 'CEL', 1),
        (PostoGrad.sigla == 'TC', 2),
        (PostoGrad.sigla == 'MAJ', 3),
        (PostoGrad.sigla == 'CAP', 4),
        (PostoGrad.sigla == '1 TEN', 5),
        (PostoGrad.sigla == '2 TEN', 6),
        (PostoGrad.sigla == 'AL OF', 7),
        (PostoGrad.sigla == 'ALUNO OFICIAL', 8),
        (PostoGrad.sigla == 'SUBTENENTE', 9),
        (PostoGrad.sigla == '1 SGT', 10),
        (PostoGrad.sigla == '2 SGT', 11),
        (PostoGrad.sigla == '3 SGT', 12),
        (PostoGrad.sigla == 'AL SGT', 13),
        (PostoGrad.sigla == 'CB', 14),
        (PostoGrad.sigla == 'SD', 15),
        (PostoGrad.sigla == 'AL SD', 16),
        else_=99
    )

    rows = (
        database.session.query(
            Militar.id.label("militar_id"),
            Militar.nome_completo,
            PostoGrad.sigla.label("posto_grad"),
            Quadro.quadro.label("quadro"),
            Obm.sigla.label("obm"),
            ordem_posto.label("ordem"),
        )
        .join(MilitarObmFuncao, Militar.id == MilitarObmFuncao.militar_id)
        .join(Obm, Obm.id == MilitarObmFuncao.obm_id)
        .join(PostoGrad, PostoGrad.id == Militar.posto_grad_id)
        .join(Quadro, Quadro.id == Militar.quadro_id)
        .filter(MilitarObmFuncao.data_fim.is_(None))  # OBMs ativas
        .filter(~Militar.id.in_(subquery_pafs))  # sem PAF
        .order_by(prioridade_obm.asc(), MilitarObmFuncao.id.desc())
        .all()
    )

    vistos = set()
    dedup = []
    for r in rows:
        if r.militar_id not in vistos:
            vistos.add(r.militar_id)
            dedup.append(r)

    dedup.sort(key=lambda x: (x.ordem, x.obm or ""))
    return [(r.nome_completo, r.posto_grad, r.quadro, r.obm) for r in dedup]


# ---------------------------------------------------------------------------
# Tabela de PAFs por OBM (tela da chefia)
# ---------------------------------------------------------------------------

def listar_militares_pafs_para_tabela(obm_id: int, ano: int):
    """Militares ativos com vínculo ativo na OBM + PAF do ano (se existir),
    para a tabela de lançamento de férias da chefia."""
    return (
        database.session.query(Militar, Paf)
        .outerjoin(Paf, and_(
            Paf.militar_id == Militar.id,
            Paf.ano_referencia == ano
        ))
        .options(joinedload(Militar.obm_funcoes))
        .join(MilitarObmFuncao, Militar.id == MilitarObmFuncao.militar_id)
        .filter(
            MilitarObmFuncao.obm_id == obm_id,
            MilitarObmFuncao.data_fim.is_(None),
            Militar.inativo.is_(False)
        )
        .all()
    )


def listar_pafs_do_militar(militar_id: int):
    """Todos os PAFs (um por ano de referência) de um único militar, mais
    recente primeiro — usado no módulo de Histórico do Militar."""
    return (
        Paf.query
        .filter(Paf.militar_id == militar_id)
        .order_by(Paf.ano_referencia.desc())
        .all()
    )


def status_periodo_ferias(inicio, fim) -> Optional[str]:
    """Situação de um período de férias (1º/2º/3º) a partir de hoje:
    - None: período não preenchido (militar não marcou férias nesse slot)
    - "A iniciar": ainda não chegou a data de início
    - "Vigente": o militar está de férias agora (dentro do período)
    - "Usufruída": o período já passou
    """
    if not inicio:
        return None

    hoje = date.today()
    fim_efetivo = fim or inicio

    if hoje < inicio:
        return "A iniciar"
    if inicio <= hoje <= fim_efetivo:
        return "Vigente"
    return "Usufruída"


def mapa_ferias_vigentes(militar_ids):
    """Pra um conjunto de militar_id, o período de férias (1º/2º/3º) VIGENTE
    agora de cada um, se houver — uma consulta só (não uma por militar), pra
    usar nos painéis de Agregados/À Disposição, mostrando quem também está
    de férias ao mesmo tempo. Mesmo critério de `status_periodo_ferias`
    (fim ausente conta o próprio início como fim)."""
    if not militar_ids:
        return {}

    militar_ids = set(militar_ids)
    hoje = date.today()

    def _periodo_vigente(inicio_col, fim_col):
        return and_(
            inicio_col.isnot(None),
            inicio_col <= hoje,
            func.coalesce(fim_col, inicio_col) >= hoje,
        )

    pafs = (
        Paf.query
        .filter(Paf.militar_id.in_(militar_ids))
        .filter(or_(
            _periodo_vigente(Paf.primeiro_periodo_ferias, Paf.fim_primeiro_periodo),
            _periodo_vigente(Paf.segundo_periodo_ferias, Paf.fim_segundo_periodo),
            _periodo_vigente(Paf.terceiro_periodo_ferias, Paf.fim_terceiro_periodo),
        ))
        .all()
    )

    mapa = {}
    for paf in pafs:
        for numero, inicio_attr, fim_attr in (
            (1, "primeiro_periodo_ferias", "fim_primeiro_periodo"),
            (2, "segundo_periodo_ferias", "fim_segundo_periodo"),
            (3, "terceiro_periodo_ferias", "fim_terceiro_periodo"),
        ):
            inicio = getattr(paf, inicio_attr)
            fim = getattr(paf, fim_attr) or inicio
            if inicio and inicio <= hoje <= fim:
                mapa[paf.militar_id] = {"numero": numero, "inicio": inicio, "fim": fim}
                break
    return mapa


def ferias_do_ano_vigente_com_status(militar_id: int):
    """PAF do ano vigente do militar, com os 3 períodos já com status
    calculado — pro card de Férias na ficha do militar (resumo + modal com
    o ano inteiro). Devolve None se o militar não tem PAF nesse ano."""
    ano = paf_ano_vigente()
    paf = Paf.query.filter_by(militar_id=militar_id, ano_referencia=ano).first()
    if not paf:
        return None

    periodos = [
        {
            "numero": 1,
            "qtd_dias": paf.qtd_dias_primeiro_periodo,
            "inicio": paf.primeiro_periodo_ferias,
            "fim": paf.fim_primeiro_periodo,
            "status": status_periodo_ferias(paf.primeiro_periodo_ferias, paf.fim_primeiro_periodo),
        },
        {
            "numero": 2,
            "qtd_dias": paf.qtd_dias_segundo_periodo,
            "inicio": paf.segundo_periodo_ferias,
            "fim": paf.fim_segundo_periodo,
            "status": status_periodo_ferias(paf.segundo_periodo_ferias, paf.fim_segundo_periodo),
        },
        {
            "numero": 3,
            "qtd_dias": paf.qtd_dias_terceiro_periodo,
            "inicio": paf.terceiro_periodo_ferias,
            "fim": paf.fim_terceiro_periodo,
            "status": status_periodo_ferias(paf.terceiro_periodo_ferias, paf.fim_terceiro_periodo),
        },
    ]
    periodo_vigente = next((p for p in periodos if p["status"] == "Vigente"), None)

    return {
        "ano": ano,
        "paf": paf,
        "periodos": periodos,
        "periodo_vigente": periodo_vigente,
    }


# ---------------------------------------------------------------------------
# Exportação Excel dos PAFs de uma OBM
# ---------------------------------------------------------------------------

COLUNAS_EXPORTACAO_PAF = [
    "OBM", "Ano", "Posto/Grad", "Nome", "Matrícula", "Quadro", "Mês Usufruto",
    "Qtd. Dias 1º", "Início 1º", "Fim 1º",
    "Qtd. Dias 2º", "Início 2º", "Fim 2º",
    "Qtd. Dias 3º", "Início 3º", "Fim 3º",
]


def resolver_ano_referencia_pafs(ano_querystring: Optional[int]) -> Optional[int]:
    """Se o ano não vier explícito na URL, usa o último ano com PAF cadastrado."""
    if ano_querystring:
        return ano_querystring
    return database.session.query(func.max(Paf.ano_referencia)).scalar()


def listar_militares_pafs_para_exportacao(obm_id: int, ano: int):
    """Militares com vínculo ativo na OBM + PAF do ano, ordenados por nome —
    para a planilha exportada (aqui não filtramos por `inativo`, diferente da
    tabela da chefia, para manter o histórico completo na exportação)."""
    return (
        database.session.query(Militar, Paf)
        .join(MilitarObmFuncao, Militar.id == MilitarObmFuncao.militar_id)
        .filter(
            MilitarObmFuncao.obm_id == obm_id,
            MilitarObmFuncao.data_fim.is_(None)
        )
        .outerjoin(Paf, and_(
            Paf.militar_id == Militar.id,
            Paf.ano_referencia == ano
        ))
        .order_by(Militar.nome_completo.asc())
        .all()
    )


def gerar_planilha_pafs_obm(obm: Obm, ano: int, militares_pafs) -> BytesIO:
    """Gera o .xlsx do PAF de uma OBM/ano a partir da lista (Militar, Paf)."""
    wb = Workbook()
    ws = wb.active
    ws.title = f"{obm.sigla} {ano}"

    ws.append(COLUNAS_EXPORTACAO_PAF)
    for col_num, col_name in enumerate(COLUNAS_EXPORTACAO_PAF, 1):
        celula = ws.cell(row=1, column=col_num)
        celula.value = col_name
        celula.font = Font(bold=True)

    ws.auto_filter.ref = f"A1:{get_column_letter(len(COLUNAS_EXPORTACAO_PAF))}1"

    def fmt(dt):
        return dt.strftime("%d/%m/%Y") if dt else ""

    for militar, paf in militares_pafs:
        ws.append([
            obm.sigla,
            ano,
            militar.posto_grad.sigla if militar.posto_grad else "",
            militar.nome_completo,
            militar.matricula,
            militar.quadro.quadro if militar.quadro else "",
            paf.mes_usufruto if paf else "",

            paf.qtd_dias_primeiro_periodo if paf else "",
            fmt(paf.primeiro_periodo_ferias) if paf else "",
            fmt(paf.fim_primeiro_periodo) if paf else "",

            paf.qtd_dias_segundo_periodo if paf else "",
            fmt(paf.segundo_periodo_ferias) if paf else "",
            fmt(paf.fim_segundo_periodo) if paf else "",

            paf.qtd_dias_terceiro_periodo if paf else "",
            fmt(paf.terceiro_periodo_ferias) if paf else "",
            fmt(paf.fim_terceiro_periodo) if paf else "",
        ])

    output = BytesIO()
    wb.save(output)
    output.seek(0)
    return output


# ---------------------------------------------------------------------------
# Gráfico de férias por mês
# ---------------------------------------------------------------------------

OBMS_ADICIONAIS_GRAFICO_FERIAS = [16, 17, 18, 19, 20, 21, 22, 23, 24, 25]


def contar_ferias_por_mes(obm_id: int, ano: int | None = None) -> dict:
    """Conta, entre os 3 períodos de férias do PAF, quantos militares têm
    férias marcadas em cada mês. Com `ano`, só o PAF daquele ano; sem ele soma
    todos os PAFs do militar. A OBM 16 agrega também um conjunto fixo de OBMs
    subordinadas."""
    cond_paf = Paf.militar_id == Militar.id
    if ano:
        cond_paf = and_(cond_paf, Paf.ano_referencia == ano)
    militares = (
        database.session.query(Militar, Paf)
        .outerjoin(Paf, cond_paf)
        .join(MilitarObmFuncao, Militar.id == MilitarObmFuncao.militar_id)
        .filter(
            (MilitarObmFuncao.obm_id == obm_id) |
            (MilitarObmFuncao.obm_id.in_(OBMS_ADICIONAIS_GRAFICO_FERIAS) if obm_id == 16 else False)
        )
        .all()
    )

    ferias_por_mes = {mes.id: 0 for mes in Meses.query.all()}
    for militar, paf in militares:
        if not paf:
            continue
        for data_periodo in (
            paf.primeiro_periodo_ferias,
            paf.segundo_periodo_ferias,
            paf.terceiro_periodo_ferias,
        ):
            if data_periodo:
                ferias_por_mes[data_periodo.month] += 1

    return ferias_por_mes


def gerar_grafico_ferias_base64(ferias_por_mes: dict) -> str:
    """Renderiza o gráfico de barras de férias/mês e devolve como PNG em base64."""
    meses = Meses.query.all()
    labels = [mes.mes for mes in meses]
    values = [ferias_por_mes[mes.id] for mes in meses]

    fig = plt.figure(figsize=(10, 6))
    plt.bar(labels, values, color='skyblue')
    plt.xlabel('Mês')
    plt.ylabel('Número de Militares de Férias')
    plt.title('Militares de Férias por Mês')
    plt.xticks(rotation=25)

    buf = BytesIO()
    plt.savefig(buf, format='png')
    buf.seek(0)
    image_base64 = b64encode(buf.getvalue()).decode('utf-8')
    buf.close()
    plt.close(fig)  # evita acumular figuras na memória do processo a cada chamada

    return image_base64


# ---------------------------------------------------------------------------
# Exceção de virada de ano
# ---------------------------------------------------------------------------

def alternar_excecao_virada_ano(militar_id: int, ano: int, excecao: bool, usuario_id: int) -> Paf:
    """Cria o PAF (se ainda não existir) e liga/desliga a flag de exceção de
    virada de ano. Não comita a sessão — quem chama decide o commit."""
    paf = Paf.query.filter_by(militar_id=militar_id, ano_referencia=ano).first()

    if not paf:
        paf = Paf(militar_id=militar_id, ano_referencia=ano, usuario_id=usuario_id)
        database.session.add(paf)

    paf.excecao_virada_ano = excecao
    paf.usuario_id = usuario_id

    try:
        paf.data_alteracao = now_manaus_naive()
    except Exception:
        paf.data_alteracao = datetime.now()

    return paf


# ---------------------------------------------------------------------------
# Atualização de PAF (lançamento dos períodos de férias)
# ---------------------------------------------------------------------------

@dataclass
class PeriodoFerias:
    numero: int
    qtd_dias: int
    inicio: Optional[date]
    fim: Optional[date]


def erro_semestres_40_dias(inicio_1: Optional[date], inicio_2: Optional[date]) -> Optional[str]:
    """Regra dos 40 dias (20 + 20) pelos meses do calendário: o 1º período
    começa no 1º semestre (jan a jun) e o 2º no 2º semestre (jul a dez).
    Devolve a mensagem de erro, ou None quando está certo."""
    if inicio_1 and inicio_1.month > ULTIMO_MES_1O_SEMESTRE:
        return ("Militar com direito a 40 dias (20 + 20): o 1º período deve começar no 1º semestre "
                f"(entre janeiro e junho). Foi informado {inicio_1.strftime('%d/%m/%Y')}.")
    if inicio_2 and inicio_2.month <= ULTIMO_MES_1O_SEMESTRE:
        return ("Militar com direito a 40 dias (20 + 20): o 2º período deve começar no 2º semestre "
                f"(entre julho e dezembro). Foi informado {inicio_2.strftime('%d/%m/%Y')}.")
    return None


def _validar_regra_40_dias(periodos: list) -> None:
    p1, p2, p3 = periodos
    if not any(p.qtd_dias for p in periodos):
        return  # nada lançado ainda
    if p1.qtd_dias != DIAS_PERIODO_40 or p2.qtd_dias != DIAS_PERIODO_40 or p3.qtd_dias:
        raise ValueError("Militar com direito a 40 dias (raio-x): as férias são obrigatoriamente "
                         "20 + 20 dias, sem 3º período.")
    erro = erro_semestres_40_dias(p1.inicio, p2.inicio)
    if erro:
        raise ValueError(erro)
    if p1.fim and p2.inicio and p2.inicio <= p1.fim:
        raise ValueError("Militar com direito a 40 dias: o 2º período deve começar depois do fim do 1º "
                         f"({p1.fim.strftime('%d/%m/%Y')}).")
    if p1.inicio and p2.fim and p2.fim > date(p1.inicio.year, 12, 31):
        raise ValueError("Militar com direito a 40 dias: o 2º período precisa terminar até "
                         f"31/12/{p1.inicio.year}.")


def extrair_periodos_ferias(form) -> list:
    """Lê os 3 períodos de férias enviados pelo formulário de lançamento do
    PAF. O "fim" de cada período NUNCA vem do formulário — é sempre
    calculado aqui a partir de início + quantidade de dias. O front-end
    calcula e mostra um "fim" pro usuário conferir, mas ele viaja no mesmo
    POST que o início/quantidade; se a gente confiasse nesse valor,
    bastaria forjar um "fim" qualquer, sem relação nenhuma com as outras
    duas informações, pra gravar um período inconsistente."""
    periodos = []
    for numero in (1, 2, 3):
        qtd_dias = int(form.get(f'qtd_dias_{numero}') or 0)
        inicio = parse_date(form.get(f'inicio_{numero}'))
        fim = inicio + timedelta(days=qtd_dias - 1) if (inicio and qtd_dias) else None
        periodos.append(PeriodoFerias(numero=numero, qtd_dias=qtd_dias, inicio=inicio, fim=fim))
    return periodos


def validar_periodos_ferias(periodos: list, *, direito_dias: int, excecao_virada_ano: bool,
                            ano: Optional[int] = None) -> None:
    """Levanta ValueError no primeiro período inválido (mesmo comportamento
    de curto-circuito da validação original: para na primeira falha).

    Além do teto de 31/12 do ano seguinte (regra antiga), agora também
    trava aqui — não só no JavaScript da tela — o que sempre foi a regra
    de negócio real: quantidade de dias só pode ser um dos valores
    oferecidos na tela, a soma dos períodos não pode passar do direito de
    férias do militar (30 ou 40 dias), e nenhum período pode virar de um
    ano pro outro sem a exceção de virada de ano estar ligada pra esse
    militar/ano.

    Super User não tem nenhuma restrição de férias — nem de data, nem de
    saldo, nem de virada de ano — a pedido explícito do usuário: ele é quem
    decide lançar um período fora do padrão (ex.: fazer o militar cruzar de
    ano sem precisar antes ligar a exceção pra esse militar/ano)."""
    if is_super():
        return

    if direito_dias == 40 and (ano is None or ano >= ANO_INICIO_REGRA_40):
        _validar_regra_40_dias(periodos)

    total_dias = 0

    for periodo in periodos:
        opcoes_validas = OPCOES_QTD_DIAS_POR_PERIODO.get(periodo.numero, {0})
        if periodo.qtd_dias not in opcoes_validas:
            raise ValueError(f"Quantidade de dias inválida para o {periodo.numero}º período.")

        if periodo.qtd_dias and not periodo.inicio:
            raise ValueError(f"Informe a data de início do {periodo.numero}º período.")
        if periodo.inicio and not periodo.qtd_dias:
            raise ValueError(f"Informe a quantidade de dias do {periodo.numero}º período.")

        if periodo.inicio:
            validate_vacation_period(periodo.inicio, periodo.qtd_dias)

            if periodo.fim and periodo.fim.year != periodo.inicio.year and not excecao_virada_ano:
                raise ValueError(
                    f"O {periodo.numero}º período não pode virar de um ano para o outro "
                    "sem a exceção de virada de ano habilitada para este militar."
                )

        total_dias += periodo.qtd_dias

    if total_dias > direito_dias:
        raise ValueError(
            f"A soma dos períodos ({total_dias} dias) ultrapassa o direito de férias "
            f"deste militar ({direito_dias} dias)."
        )


def salvar_paf(militar_id: int, ano: int, mes_usufruto, periodos: list, usuario_id: int) -> Paf:
    """Cria (se preciso) e grava os 3 períodos de férias no PAF do militar/ano.
    Não comita a sessão — quem chama decide o commit."""
    paf = Paf.query.filter_by(militar_id=militar_id, ano_referencia=ano).first()
    if not paf:
        paf = Paf(militar_id=militar_id, ano_referencia=ano)
        database.session.add(paf)

    p1, p2, p3 = periodos

    paf.mes_usufruto = mes_usufruto
    paf.qtd_dias_primeiro_periodo = p1.qtd_dias
    paf.primeiro_periodo_ferias = p1.inicio
    paf.fim_primeiro_periodo = p1.fim

    paf.qtd_dias_segundo_periodo = p2.qtd_dias
    paf.segundo_periodo_ferias = p2.inicio
    paf.fim_segundo_periodo = p2.fim

    paf.qtd_dias_terceiro_periodo = p3.qtd_dias
    paf.terceiro_periodo_ferias = p3.inicio
    paf.fim_terceiro_periodo = p3.fim

    paf.usuario_id = usuario_id
    paf.data_alteracao = now_manaus_naive()

    return paf


def dentro_da_janela_de_edicao_mensal() -> bool:
    """PAFs só podem ser alterados na janela do mês, configurada em
    /ferias/janela (fora dela, só quem tem bypass explícito)."""
    return janela_atual().aberta


def usuario_pode_atualizar_paf() -> bool:
    return is_super() or is_super_or_perm("FERIAS_UPDATE") or is_super_or_perm("FERIAS_SUPER")


def usuario_tem_escopo_sobre_militar(militar_id: int) -> bool:
    if is_super() or is_super_or_perm("FERIAS_SUPER"):
        return True
    permitidas = obms_permitidas_para_usuario(current_user)
    return militar_esta_no_escopo(militar_id, permitidas)


def usuario_pode_salvar_apesar_da_excecao(paf_existente: Optional["Paf"]) -> bool:
    """Uma vez que o PAF de um militar/ano está marcado com "exceção de
    virada de ano" (ligada via /pafs/toggle_excecao, inclusive por um
    CHEFE), só o Super User pode continuar salvando férias pra esse
    militar/ano — é um controle de dois responsáveis: o chefe sinaliza a
    necessidade da exceção, mas só o Super User efetivamente lança um
    período que atravessa o ano. Isso só existia como botão desabilitado
    no JavaScript da tela (ver `blockForChief` em ferias_chefe2.html)."""
    if not paf_existente or not paf_existente.excecao_virada_ano:
        return True
    return is_super() or is_super_or_perm("FERIAS_SUPER")
