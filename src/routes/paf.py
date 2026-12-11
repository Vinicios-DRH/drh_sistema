import os
from datetime import date, datetime, timedelta
from encodings import aliases
from flask import Blueprint, render_template, request, redirect, send_file, url_for, flash, current_app
from flask_login import login_required, current_user
from sqlalchemy import case, exists, func, and_, literal, or_, select, text, literal_column
from src import database
from src.authz import is_super
from src.formatar_cpf import get_militar_por_user
from src.services.paf_service import (
    MILITARES_40_DIAS_IDS,
    calcular_direito_dias_ferias,
    conta_envia_paf,
    pode_enviar_paf,
    pode_homologar_paf,
)
from src.services.paf_usufruto_service import (
    MESES_NOMES,
    MODALIDADES_30_DIAS,
    avaliar_plano_usufruto_chefia,
    consultar_painel_chefia_usufruto,
    detectar_modalidade_plano,
    garantir_colunas_paf_ferias_plano,
    lancar_plano_usufruto_pela_chefia,
    militar_pode_editar_plano,
    plano_pode_ser_refeito,
    obter_paf_e_plano_do_militar,
    usuario_eh_chefe_ou_gestor_paf,
    validar_e_salvar_plano_usufruto,
)
from src.services.paf_servicos_service import (
    SERVICO_PAGAMENTO,
    SERVICO_USUFRUTO,
    SERVICO_VALIDACAO,
    servico_paf_aberto,
)
from src.models import MilitarObmFuncao, NovoPaf, Obm, PafCapacidade, Militar, PafFeriasPlano, PostoGrad, User
from src.utils.utils import registrar_log_download
from zoneinfo import ZoneInfo
from functools import lru_cache
from math import ceil
from sqlalchemy.orm import aliased
from io import BytesIO
import pandas as pd


bp_paf = Blueprint("paf", __name__, url_prefix="/paf")


@bp_paf.before_app_request
def _garantir_colunas_da_chefia():
    """Cria, uma vez só por processo, as colunas novas de `sigdp_paf_ferias_plano`
    (alteração do período pela chefia) se o banco ainda não as tem. Se o usuário do
    banco não puder alterar tabela, rode unificacao/sql/001_paf_alteracao_chefia.sql."""
    garantir_colunas_paf_ferias_plano()
MESES_PT = ["", "Janeiro", "Fevereiro", "Março", "Abril", "Maio", "Junho",
            "Julho", "Agosto", "Setembro", "Outubro", "Novembro", "Dezembro"]


def _ocupacao_nome() -> str:
    # tenta via relação user_funcao.ocupacao (ou nome); fallback para campos soltos
    try:
        fu = getattr(current_user, "user_funcao", None) or getattr(
            current_user, "funcao_user", None)
        if isinstance(fu, (list, tuple)):
            for f in fu:
                oc = getattr(f, "ocupacao", None) or getattr(f, "nome", None)
                if oc:
                    return str(oc).upper()
        elif fu is not None:
            oc = getattr(fu, "ocupacao", None) or getattr(fu, "nome", None)
            if oc:
                return str(oc).upper()
    except Exception:
        pass
    # fallbacks possíveis no próprio user
    val = (getattr(current_user, "ocupacao", None)
           or getattr(current_user, "perfil", None)
           or "").upper()
    return val


def _is_super_user() -> bool:
    return "SUPER" in _ocupacao_nome()


def _user_obm_ids() -> set[int]:
    ids = {getattr(current_user, "obm_id_1", None),
           getattr(current_user, "obm_id_2", None)}
    ids.discard(None)
    # se existir relação many-to-many, agrega
    obms_rel = getattr(current_user, "obms", None)
    if obms_rel:
        for o in obms_rel:
            oid = getattr(o, "id", None)
            if oid:
                ids.add(oid)
    return ids


def _funcao_nome():
    # Usa o nome da função se existir; senão tenta um atributo 'perfil' (se você já injeta isso em algum lugar)
    return (getattr(getattr(current_user, "funcao_user", None), "nome", None) or
            getattr(current_user, "perfil", "") or "").upper()


def _is_drh_like() -> bool:
    # SUPER já é DRH-like
    if _is_super_user():
        return True
    up = _ocupacao_nome()
    return any(tag in up for tag in ("DRH", "DIRETOR DRH", "CHEFE DRH"))


def _obm_parent_col():
    # ajuste os possíveis nomes de coluna hierárquica
    for name in ("pai_id", "obm_pai_id", "superior_id", "id_pai"):
        if hasattr(Obm, name):
            return name
    return None


def _obm_subtree_ids(root_id: int) -> list[int]:
    parent_col = _obm_parent_col()
    if not parent_col:
        return [root_id]
    all_obms = database.session.query(Obm.id, getattr(Obm, parent_col)).all()
    children_map = {}
    for oid, pid in all_obms:
        if pid:
            children_map.setdefault(pid, []).append(oid)
    result = []
    queue = [root_id]
    visited = set()
    while queue:
        curr = queue.pop()
        if curr in visited:
            continue
        visited.add(curr)
        result.append(curr)
        for child in children_map.get(curr, []):
            queue.append(child)
    return result or [root_id]


def _pode_homologar_paf() -> bool:
    """Só DIRETOR DRH e SUPER USER veem o efetivo inteiro (/paf/recebimento,
    Excel), homologam, reprovam, ajustam capacidade e usam a alocação em massa."""
    return pode_homologar_paf(current_user)


def _ano_atual_manaus():
    return datetime.now(ZoneInfo("America/Manaus")).year + 1


def _obms_do_usuario():
    obms = []
    if getattr(current_user, "obm_id_1", None):
        obms.append(current_user.obm_id_1)
    if getattr(current_user, "obm_id_2", None):
        obms.append(current_user.obm_id_2)
    return set(obms)


def _eh_chefe_do(militar_id: int) -> bool:
    # DRH-like pode tudo; caso contrário, tem de compartilhar OBM ativa com o militar
    if _is_drh_like():
        return True
    obms = _obms_do_usuario()
    if not obms:
        return False
    return bool(database.session.query(
        exists().where(and_(
            MilitarObmFuncao.militar_id == militar_id,
            MilitarObmFuncao.obm_id.in_(obms),
            MilitarObmFuncao.data_fim.is_(None),
        ))
    ).scalar())


def _mes_ocupado_expr():
    # Cada PAF do ano ocupa 1 vaga: no mês que a DP definiu ou, enquanto ela
    # não define, na 1ª opção do militar (quem envia primeiro garante o mês).
    return func.coalesce(NovoPaf.mes_definido, NovoPaf.opcao_1)


def _so_militar_ativo(q):
    # PAF de militar inativo não ocupa vaga nem entra na fila: a vaga volta pro
    # mês. Mesmo critério da lista em /paf/recebimento — senão o painel conta
    # gente que a DP não consegue achar na lista.
    return q.join(Militar, Militar.id == NovoPaf.militar_id).filter(Militar.inativo.isnot(True))


def _ocupacao_por_mes(ano: int, excluir_paf_id: int | None = None) -> dict[int, int]:
    mes_expr = _mes_ocupado_expr()
    q = _so_militar_ativo(database.session.query(mes_expr, func.count(NovoPaf.id))
         .filter(NovoPaf.ano_referencia == ano, mes_expr.isnot(None)))
    if excluir_paf_id:
        q = q.filter(NovoPaf.id != excluir_paf_id)
    return {int(m): int(c) for m, c in q.group_by(mes_expr).all()}


def _homologadas_por_mes(ano: int, excluir_paf_id: int | None = None) -> dict[int, int]:
    q = _so_militar_ativo(database.session.query(NovoPaf.mes_definido, func.count(NovoPaf.id))
         .filter(NovoPaf.ano_referencia == ano, NovoPaf.status == "validado_drh",
                 NovoPaf.mes_definido.isnot(None)))
    if excluir_paf_id:
        q = q.filter(NovoPaf.id != excluir_paf_id)
    return {int(m): int(c) for m, c in q.group_by(NovoPaf.mes_definido).all()}


def _a_homologar_por_mes(ano: int, excluir_paf_id: int | None = None) -> dict[int, int]:
    """Fila da DP por mês: PAFs enviados e ainda não homologados, no mês em que
    ocupam vaga (1ª opção). Reprovados não entram — dependem do militar corrigir."""
    mes_expr = _mes_ocupado_expr()
    q = _so_militar_ativo(database.session.query(mes_expr, func.count(NovoPaf.id))
         .filter(NovoPaf.ano_referencia == ano, mes_expr.isnot(None),
                 NovoPaf.status.in_(STATUS_A_HOMOLOGAR)))
    if excluir_paf_id:
        q = q.filter(NovoPaf.id != excluir_paf_id)
    return {int(m): int(c) for m, c in q.group_by(mes_expr).all()}


def _vagas_por_mes(ano: int, excluir_paf_id: int | None = None) -> dict[int, dict]:
    """{mes: {limite, ocupadas, homologadas, a_homologar, reprovados, restantes}}.

    `ocupadas` NÃO é "quantos foram homologados": o militar ocupa a vaga já no
    envio, pela 1ª opção. Por isso homologar alguém no mês da 1ª opção dele
    não muda o total (só passa de "a homologar" para "homologada"), e homologar
    em outro mês tira 1 do mês da 1ª opção. limite None = mês sem capacidade
    cadastrada, tratado como sem limite."""
    limites = {r.mes: r.limite for r in database.session.query(PafCapacidade)
               .filter(PafCapacidade.ano == ano)}
    ocup = _ocupacao_por_mes(ano, excluir_paf_id)
    homol = _homologadas_por_mes(ano, excluir_paf_id)
    fila = _a_homologar_por_mes(ano, excluir_paf_id)
    vagas = {}
    for m in range(1, 13):
        lim = limites.get(m)
        oc = ocup.get(m, 0)
        h = homol.get(m, 0)
        a = fila.get(m, 0)
        vagas[m] = {"limite": lim, "ocupadas": oc, "homologadas": h, "a_homologar": a,
                    # reprovado continua segurando a vaga até o militar corrigir
                    "reprovados": max(oc - h - a, 0),
                    "restantes": None if lim is None else max(lim - oc, 0),
                    # quantas homologações faltam para o mês ficar completo (homologados = limite)
                    "faltam_finalizar": None if lim is None else max(lim - h, 0)}
    return vagas


def _travar_mes(ano: int, mes: int) -> None:
    # Serializa quem disputa a última vaga; o bloqueio é liberado no commit/rollback.
    dialect = database.session.get_bind().dialect.name
    if dialect == "mysql":
        # MySQL 5.7 não oferece pg_advisory_xact_lock. A linha única por
        # ano/mês serializa homologações quando a capacidade está cadastrada.
        (database.session.query(PafCapacidade.id)
         .filter_by(ano=ano, mes=mes)
         .with_for_update()
         .first())
    elif dialect == "postgresql":
        database.session.execute(
            text("SELECT pg_advisory_xact_lock(:ns, :k)"),
            {"ns": 7230, "k": ano * 100 + mes},
        )


def _tem_vaga_1a_opcao(ano: int, mes: int, excluir_paf_id: int | None = None) -> bool:
    """Confere (com trava) se ainda há vaga para o militar escolher `mes` como 1ª opção."""
    _travar_mes(ano, mes)
    restantes = _vagas_por_mes(ano, excluir_paf_id)[mes]["restantes"]
    return restantes is None or restantes > 0


def _meses_lotados(ano: int, excluir_paf_id: int | None = None) -> set[int]:
    """Meses sem vaga — não podem ser escolhidos em NENHUMA das 3 opções."""
    return {m for m, v in _vagas_por_mes(ano, excluir_paf_id).items()
            if v["restantes"] is not None and v["restantes"] <= 0}


def _capacidade_disponivel(ano: int, mes: int, excluir_paf_id: int | None = None) -> tuple[int, int, int]:
    """retorna (limite, ocupadas, disponíveis)"""
    v = _vagas_por_mes(ano, excluir_paf_id)[mes]
    cap = v["limite"] or 0
    return cap, v["ocupadas"], max(cap - v["ocupadas"], 0)


def _homologar(paf: NovoPaf, mes: int) -> None:
    """Homologa o mês de recebimento. As datas de usufruto NÃO são lançadas
    aqui — continuam no módulo de Férias (/ferias-chefe)."""
    paf.mes_definido = mes
    paf.status = "validado_drh"
    paf.validado_por_user_id = current_user.id
    paf.validado_em = func.now()


def _alocar_automaticamente(paf: NovoPaf) -> bool:
    """tenta alocar no 1º mês disponível dentre as 3 opções; retorna True se alocou"""
    for mes in [paf.opcao_1, paf.opcao_2, paf.opcao_3]:
        _travar_mes(paf.ano_referencia, mes)
        cap, ocup, disp = _capacidade_disponivel(paf.ano_referencia, mes, paf.id)
        if cap == 0:
            continue  # sem configuração ou zero de limite => considere indisponível
        if disp > 0:
            _homologar(paf, mes)
            return True
    return False


def _pode_editar_paf(paf) -> bool:
    # super sempre pode
    try:
        if _is_super_user():
            current_app.logger.warning(
                "[PAF EDITAR] SUPER liberado (paf_id=%s)", getattr(paf, "id", None))
            return True
    except Exception:
        pass

    uid = getattr(current_user, "id", None)

    # compara direto no relacionamento já ligado ao PAF
    try:
        paf_owner_uid = int(
            getattr(getattr(paf, "militar", None), "usuario_id", 0) or 0)
        cur_uid = int(uid or 0)
        current_app.logger.warning("[PAF EDITAR] owner check: paf.militar.usuario_id=%s  current_user.id=%s  paf_id=%s",
                                   paf_owner_uid, cur_uid, getattr(paf, "id", None))
        return paf_owner_uid == cur_uid
    except Exception as e:
        current_app.logger.warning("[PAF EDITAR] owner check exception: %r", e)
        return False


# cache simples em memória para itens raramente mutáveis (ajuste TTL se quiser)
@lru_cache(maxsize=1)
def _cached_obms_postos():
    obms = database.session.query(Obm.id, Obm.sigla).order_by(Obm.sigla).all()
    postos = database.session.query(PostoGrad.id, PostoGrad.sigla).order_by(PostoGrad.id).all()
    return obms, postos


@bp_paf.route("/novo", methods=["GET", "POST"])
@login_required
def novo():
    # militar padrão é o próprio
    militar = get_militar_por_user(current_user)
    if not militar:
        flash("Não foi possível localizar seus dados.", "danger")
        return redirect(url_for("home"))

    ano = request.values.get("ano", type=int) or _ano_atual_manaus()

    # checagem: já existe PAF deste militar neste ano?
    ja_tem = database.session.query(
        database.session.query(NovoPaf.id)
        .filter(NovoPaf.militar_id == militar.id, NovoPaf.ano_referencia == ano)
        .exists()
    ).scalar()

    if ja_tem or not servico_paf_aberto(SERVICO_PAGAMENTO, ano):
        # Quando o mês de pagamento já foi enviado (ou a fase de mês de pagamento
        # já encerrou), direciona direto para a solicitação das datas de usufruto!
        return redirect(url_for("paf.usufruto", ano=ano))

    # conta ATUALIZACAO CADASTRAL ou de comando + posto liberado na etapa atual; vale pro GET e pro POST
    if not pode_enviar_paf(current_user, militar, ano):
        if not conta_envia_paf(current_user):
            flash("O PAF deve ser enviado pela sua conta pessoal (Atualização Cadastral) "
                  "ou pela conta de chefe/diretor/comandante.", "warning")
        else:
            flash("O preenchimento do PAF ainda não foi liberado para o seu posto/graduação.", "warning")
        return redirect(url_for("home"))

    if request.method == "POST":
        o1 = request.form.get("opcao_1", type=int)
        o2 = request.form.get("opcao_2", type=int)
        o3 = request.form.get("opcao_3", type=int)
        justificativa_usuario = (request.form.get("observacoes") or "").strip()

        if not all([o1, o2, o3]) or any(m < 1 or m > 12 for m in [o1, o2, o3]):
            flash("Escolha 3 meses válidos (1 a 12).", "warning")
            return redirect(request.url)
        if len({o1, o2, o3}) != 3:
            flash("As três opções devem ser diferentes.", "warning")
            return redirect(request.url)

        # 1 por militar/ano
        existe = database.session.query(NovoPaf.id).filter_by(
            militar_id=militar.id, ano_referencia=ano).first()
        if existe:
            flash("Você já enviou uma solicitação para este ano.", "warning")
            return redirect(url_for("paf.minhas", ano=ano))

        if not _tem_vaga_1a_opcao(ano, o1):
            database.session.rollback()
            flash("O mês escolhido como 1ª opção não tem mais vagas. Escolha outro.", "warning")
            return redirect(request.url)
        lotados = _meses_lotados(ano)
        for ordem, mes in ((2, o2), (3, o3)):
            if mes in lotados:
                database.session.rollback()
                flash(f"{MESES_PT[mes]} está lotado e não pode ser escolhido como {ordem}ª opção. Escolha outro.", "warning")
                return redirect(request.url)

        agora_manaus = datetime.now(ZoneInfo("America/Manaus"))
        paf = NovoPaf(
            militar_id=militar.id,
            ano_referencia=ano,
            opcao_1=o1, opcao_2=o2, opcao_3=o3,
            status="enviado",
            justificativa=justificativa_usuario,
            updated_at=agora_manaus,
            created_at=agora_manaus,
            data_entrega=agora_manaus
        )
        database.session.add(paf)
        database.session.commit()
        flash("PAF enviado à DP para homologação.", "success")
        return redirect(url_for("paf.minhas", ano=ano))

    return render_template("paf/paf_novo.html", militar=militar, ano=ano, vagas=_vagas_por_mes(ano))


@bp_paf.route("/minhas")
@login_required
def minhas():
    militar = get_militar_por_user(current_user)
    if not militar:
        flash("Não foi possível localizar seus dados.", "danger")
        return redirect(url_for("home"))

    ano = request.args.get("ano", type=int) or _ano_atual_manaus()
    garantir_colunas_paf_ferias_plano()

    # opções (NovoPaf)
    pafs = (database.session.query(NovoPaf)
            .filter(NovoPaf.militar_id == militar.id, NovoPaf.ano_referencia == ano)
            .order_by(NovoPaf.created_at.desc())
            .all())

    _, plano = obter_paf_e_plano_do_militar(militar.id, ano)
    direito_dias = calcular_direito_dias_ferias(militar)
    pode_editar_plano = militar_pode_editar_plano(plano) or plano_pode_ser_refeito(plano, direito_dias)

    return render_template(
        "paf/paf_minhas.html",
        pafs=pafs,
        plano=plano,
        direito_dias=direito_dias,
        pode_editar_plano=pode_editar_plano,
        ano=ano,
        militar=militar,
        solicitacao_aberta=pode_enviar_paf(current_user, militar, ano),
    )


def _buscar_militares_para_lancar(termo: str, limite: int = 25) -> list[Militar]:
    """Busca para o super usuário escolher em nome de quem vai lançar as datas."""
    termo = (termo or "").strip()
    if len(termo) < 3:
        return []
    filtro = [Militar.nome_completo.ilike(f"%{termo}%")]
    so_digitos = "".join(ch for ch in termo if ch.isdigit())
    if so_digitos:
        filtro.append(Militar.matricula.ilike(f"%{so_digitos}%"))
    return (
        Militar.query.filter(or_(*filtro), Militar.inativo.isnot(True))
        .order_by(Militar.nome_completo.asc())
        .limit(limite)
        .all()
    )


@bp_paf.route("/usufruto", methods=["GET", "POST"])
@login_required
def usufruto():
    """Solicitação e atualização das datas de usufruto das férias do PAF
    (30 dias parceláveis em até 3 períodos ou 40 dias em 20+20, um por semestre).

    O super usuário também lança as datas EM NOME de outro militar
    (`?militar_id=`), quando alguém pede ajuda; `?busca=` procura o militar."""
    ano = request.values.get("ano", type=int) or _ano_atual_manaus()
    super_user = is_super()
    militar_alvo_id = request.values.get("militar_id", type=int) if super_user else None
    busca = (request.args.get("busca") or "").strip() if super_user else ""
    resultados_busca = _buscar_militares_para_lancar(busca) if busca else []

    meu_militar = get_militar_por_user(current_user)
    em_nome_de_outro = False
    if militar_alvo_id:
        militar = database.session.get(Militar, militar_alvo_id)
        if not militar:
            flash("Militar não encontrado.", "danger")
            return redirect(url_for("paf.usufruto", ano=ano))
        em_nome_de_outro = not meu_militar or meu_militar.id != militar.id
    else:
        militar = meu_militar

    if not militar:
        if super_user:
            # super usuário sem ficha de militar: só a busca para lançar por outros
            return render_template(
                "paf/paf_usufruto.html", militar=None, ano=ano, novo_paf=None, plano=None,
                direito_dias=30, pode_editar=False, modalidade_atual="30", mes_pag_num=None,
                mes_pag_nome="Não definido", meses_pt=MESES_PT, super_user=True,
                em_nome_de_outro=False, busca=busca, resultados_busca=resultados_busca,
            )
        flash("Não foi possível localizar seus dados de militar.", "danger")
        return redirect(url_for("home"))

    if militar.inativo:
        if em_nome_de_outro:
            flash("Esse militar está inativo: não há datas de usufruto do PAF para lançar.", "warning")
            return redirect(url_for("paf.usufruto", ano=ano))
        flash("Militares inativos não realizam solicitação de usufruto do PAF.", "warning")
        return redirect(url_for("home"))

    novo_paf, plano = obter_paf_e_plano_do_militar(militar.id, ano)
    direito_dias = calcular_direito_dias_ferias(militar)
    if em_nome_de_outro:
        pode_editar = not (plano and (plano.status or "").strip().lower() == "validado")
    else:
        # pedido feito com o direito errado (ex.: 30 dias e ele tem 40): pode refazer
        pode_editar = militar_pode_editar_plano(plano) or plano_pode_ser_refeito(plano, direito_dias)
    modalidade_atual = detectar_modalidade_plano(plano, direito_dias)
    # Serviço fechado pelo super usuário em /paf/servicos: o militar só vê.
    usufruto_fechado = not servico_paf_aberto(SERVICO_USUFRUTO, ano)
    if usufruto_fechado and not super_user:
        pode_editar = False

    if request.method == "POST":
        if usufruto_fechado and not super_user:
            flash(f"A solicitação das datas de usufruto do PAF {ano} está fechada.", "warning")
            return redirect(url_for("paf.usufruto", ano=ano))
        destino_ok = (url_for("paf.usufruto", ano=ano, militar_id=militar.id) if em_nome_de_outro
                      else url_for("paf.minhas", ano=ano))
        if not pode_editar:
            if em_nome_de_outro:
                flash("Essas férias já foram homologadas pela DP. A alteração agora é feita no SIGA.", "warning")
            else:
                flash(
                    "Sua solicitação já foi decidida pela chefia. Se precisar mudar o período, "
                    "fale com o seu chefe: é ele quem indica a nova data no sistema.",
                    "warning",
                )
            return redirect(destino_ok)

        modalidade_form = (request.form.get("modalidade") or "").strip()
        observacao_militar = (request.form.get("observacao_militar") or "").strip()

        periodos_input = []
        for idx in (1, 2, 3):
            mes_u = request.form.get(f"mes_usufruto_{idx}", type=int)
            qtd_d = request.form.get(f"qtd_dias_{idx}", type=int)
            ini_s = (request.form.get(f"inicio_{idx}") or "").strip()
            if qtd_d or ini_s or mes_u:
                periodos_input.append(
                    {
                        "mes_usufruto": mes_u,
                        "qtd_dias": qtd_d,
                        "inicio": ini_s,
                    }
                )

        try:
            validar_e_salvar_plano_usufruto(
                militar=militar,
                usuario_id=current_user.id,
                ano=ano,
                modalidade=modalidade_form,
                periodos_input=periodos_input,
                observacao_militar=observacao_militar,
                lancado_por_super=em_nome_de_outro,
            )
            if em_nome_de_outro:
                flash(
                    f"Datas de usufruto do PAF {ano} lançadas em nome de {militar.nome_completo}. "
                    "Elas seguem para a validação da chefia do militar.",
                    "success",
                )
            else:
                flash(
                    f"Datas de usufruto do PAF {ano} enviadas com sucesso para validação da sua chefia!",
                    "success",
                )
            return redirect(destino_ok)
        except ValueError as e:
            database.session.rollback()
            flash(str(e), "danger")
        except Exception as e:
            database.session.rollback()
            current_app.logger.exception("Erro ao salvar plano de usufruto do PAF")
            flash(f"Erro ao salvar solicitação de usufruto: {e}", "danger")

    mes_pag_num = (novo_paf.mes_definido or novo_paf.opcao_1) if novo_paf else None
    mes_pag_nome = MESES_PT[mes_pag_num] if (mes_pag_num and 1 <= mes_pag_num <= 12) else "Não definido"

    return render_template(
        "paf/paf_usufruto.html",
        militar=militar,
        ano=ano,
        novo_paf=novo_paf,
        plano=plano,
        direito_dias=direito_dias,
        pode_editar=pode_editar,
        modalidade_atual=modalidade_atual,
        mes_pag_num=mes_pag_num,
        mes_pag_nome=mes_pag_nome,
        meses_pt=MESES_PT,
        super_user=super_user,
        em_nome_de_outro=em_nome_de_outro,
        busca=busca,
        resultados_busca=resultados_busca,
        usufruto_fechado=usufruto_fechado,
    )


OPCOES_POR_PAGINA_CHEFIA = (25, 50, 100)


FUNCOES_CHEFIA_DRH = frozenset({"DIRETOR DRH", "CHEFE DRH"})


def _pode_filtrar_situacao() -> bool:
    """Filtro (e coluna) de situação no painel da chefia: só super usuário e
    chefia da DRH (Diretor DRH / Chefe DRH)."""
    if is_super():
        return True
    return _ocupacao_nome().strip() in FUNCOES_CHEFIA_DRH


def _filtros_chefia_usufruto() -> dict:
    """Lê os filtros do painel da chefia (tela e Excel usam os mesmos)."""
    por_pagina = request.args.get("por_pagina", type=int) or 25
    if por_pagina not in OPCOES_POR_PAGINA_CHEFIA:
        por_pagina = 25
    filtros_efetivo = {
        "posto_grad_id": request.args.get("posto_grad_id", type=int),
        "quadro_id": request.args.get("quadro_id", type=int),
        "situacao": (request.args.get("situacao") or "").strip().upper() if _pode_filtrar_situacao() else "",
        "funcao_id": request.args.get("funcao_id", type=int),
    }
    return {
        "ano": request.args.get("ano", type=int) or _ano_atual_manaus(),
        "obm_id": request.args.get("obm_id", type=int),
        "status_filtro": (request.args.get("status") or "todos").strip().lower(),
        "busca": (request.args.get("q") or "").strip(),
        "pagina": request.args.get("pagina", type=int) or 1,
        "por_pagina": por_pagina,
        "filtros_efetivo": filtros_efetivo,
    }


def _consultar_chefia(f: dict, sem_paginacao: bool = False) -> dict:
    return consultar_painel_chefia_usufruto(
        **f["filtros_efetivo"],
        user=current_user,
        ano=f["ano"],
        obm_id_filtro=f["obm_id"],
        status_filtro=f["status_filtro"],
        busca=f["busca"],
        pagina=f["pagina"],
        por_pagina=f["por_pagina"],
        sem_paginacao=sem_paginacao,
    )


@bp_paf.route("/chefia-usufruto", methods=["GET"])
@login_required
def chefia_usufruto():
    """Painel da chefia para validar ou indeferir as datas de usufruto dos
    militares da sua OBM e visualizar os gráficos de concentração mensal."""
    if not usuario_eh_chefe_ou_gestor_paf(current_user):
        flash("Acesso restrito a Chefes, Diretores, Comandantes e DRH.", "danger")
        return redirect(url_for("home"))

    f = _filtros_chefia_usufruto()
    ano = f["ano"]
    filtros_efetivo = f["filtros_efetivo"]
    painel = _consultar_chefia(f)
    filtros_url = {k: v for k, v in filtros_efetivo.items() if v}

    return render_template(
        "paf/paf_chefia_usufruto.html",
        ano=ano,
        obm_id_filtro=f["obm_id"],
        status_filtro=f["status_filtro"],
        busca=f["busca"],
        painel=painel,
        meses_pt=MESES_PT,
        opcoes_por_pagina=OPCOES_POR_PAGINA_CHEFIA,
        filtros_efetivo=filtros_efetivo,
        validacao_fechada=not servico_paf_aberto(SERVICO_VALIDACAO, ano),
        super_user=is_super(),
        pode_filtrar_situacao=_pode_filtrar_situacao(),
        # mantém os filtros do efetivo nos links (KPIs, paginação, limpar)
        filtros_url=filtros_url,
        url_excel=url_for(
            "paf.chefia_usufruto_excel", ano=ano, obm_id=f["obm_id"], status=f["status_filtro"],
            q=f["busca"] or None, **filtros_url),
    )


_STATUS_CHEFIA_LABEL = {
    "pendente": "Aguardando validação",
    "aprovado": "Validado pela chefia",
    "indeferido": "Indeferido",
    "nao_enviou": "Não enviou",
}


@bp_paf.route("/chefia-usufruto/excel", methods=["GET"])
@login_required
def chefia_usufruto_excel():
    """Excel das datas de usufruto do efetivo da chefia, com os mesmos filtros
    da tela (todas as páginas)."""
    if not usuario_eh_chefe_ou_gestor_paf(current_user):
        flash("Acesso restrito a Chefes, Diretores, Comandantes e DRH.", "danger")
        return redirect(url_for("home"))

    f = _filtros_chefia_usufruto()
    ano = f["ano"]
    painel = _consultar_chefia(f, sem_paginacao=True)
    com_situacao = _pode_filtrar_situacao()

    def dt(v, fmt="%d/%m/%Y"):
        return v.strftime(fmt) if v else ""

    data = []
    for it in painel["itens"]:
        m = it["militar"]
        pl = it["plano"]
        linha = {
            "Posto/Graduação": it["pg_sigla"],
            "Nome": m.nome_completo or "",
            "Nome de guerra": m.nome_guerra or "",
            "Matrícula": m.matricula or "",
            "Quadro": it["quadro_sigla"],
            "OBM": it["obm_sigla"],
            "Função": it["funcao"],
        }
        if com_situacao:
            linha["Situação"] = it["situacao"]
        linha.update({
            "Status": _STATUS_CHEFIA_LABEL.get(it["cat_status"], it["cat_status"]),
            "Direito (dias)": it["direito_dias"],
            "Modalidade": it["modalidade_gravada"] if it["plano"] else "—",
            "Mês de pagamento": it["mes_pagamento_nome"] if it["mes_pagamento_nome"] != "—" else "",
            "Pagamento homologado": "Sim" if it["mes_pagamento_homologado"] else "Não",
        })
        for n in (1, 2, 3):
            linha[f"{n}º período início"] = dt(getattr(pl, f"inicio_p{n}", None)) if pl else ""
            linha[f"{n}º período fim"] = dt(getattr(pl, f"fim_p{n}", None)) if pl else ""
            linha[f"{n}º período dias"] = (getattr(pl, f"qtd_dias_p{n}", None) or "") if pl else ""
        linha.update({
            "Alterado pela chefia": "Sim" if (pl and pl.alterado_pela_chefia) else "",
            "Motivo da alteração": (pl.motivo_alteracao or "") if pl else "",
            "Pedido original do militar": (pl.periodos_originais or "") if pl else "",
            "Motivo do indeferimento": (pl.motivo_indeferimento or "") if pl else "",
            "Observação do militar": (pl.observacao_militar or "") if pl else "",
            "Avaliado em": dt(pl.avaliado_em, "%d/%m/%Y %H:%M") if pl else "",
        })
        data.append(linha)

    colunas = list(data[0].keys()) if data else ["Posto/Graduação", "Nome", "Status"]
    df = pd.DataFrame(data, columns=colunas)
    df_meses = pd.DataFrame([{
        "Mês": gm["mes_nome"],
        "Militares": gm["militares_distintos"],
        "Períodos": gm["total_periodos"],
        "Validados": gm["aprovados"],
        "Aguardando": gm["pendentes"],
    } for gm in painel["grafico_meses"]])

    output = BytesIO()
    with pd.ExcelWriter(output, engine="xlsxwriter") as writer:
        for nome_aba, frame in ((f"Usufruto {ano}", df), ("Resumo por mês", df_meses)):
            frame.to_excel(writer, index=False, sheet_name=nome_aba)
            ws = writer.sheets[nome_aba]
            ws.freeze_panes(1, 0)
            ws.autofilter(0, 0, max(len(frame), 1), len(frame.columns) - 1)
            for i, col in enumerate(frame.columns):
                maior = max([len(str(col))] + [len(str(x)) for x in frame[col].head(500)])
                ws.set_column(i, i, min(maior + 2, 45))
    output.seek(0)

    filtros_log = {k: v for k, v in {
        "ano": ano, "obm_id": f["obm_id"], "status": f["status_filtro"], "q": f["busca"],
        **f["filtros_efetivo"]}.items() if v not in (None, "", "todos")}
    registrar_log_download(f"PAF Usufruto da Chefia {ano}", colunas, filtros_log)

    return send_file(
        output,
        download_name=f"paf_usufruto_{ano}.xlsx",
        as_attachment=True,
        mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )


@bp_paf.route("/chefia-usufruto/avaliar/<int:plano_id>", methods=["POST"])
@login_required
def avaliar_usufruto_chefia(plano_id: int):
    if not usuario_eh_chefe_ou_gestor_paf(current_user):
        flash("Sem permissão para avaliar solicitações de usufruto.", "danger")
        return redirect(url_for("home"))

    acao = (request.form.get("acao") or "").strip().lower()
    motivo = (request.form.get("motivo") or "").strip()

    plano_alvo = database.session.get(PafFeriasPlano, plano_id)
    if plano_alvo and not is_super() and not servico_paf_aberto(SERVICO_VALIDACAO, plano_alvo.ano_referencia):
        flash(f"A validação da chefia do PAF {plano_alvo.ano_referencia} está fechada.", "warning")
        return redirect(request.referrer or url_for("paf.chefia_usufruto"))

    periodos_input = []
    for idx in (1, 2, 3):
        qtd_d = request.form.get(f"qtd_dias_{idx}", type=int)
        ini_s = (request.form.get(f"inicio_{idx}") or "").strip()
        if qtd_d or ini_s:
            periodos_input.append({"qtd_dias": qtd_d, "inicio": ini_s})

    try:
        plano = avaliar_plano_usufruto_chefia(
            plano_id=plano_id,
            chefe_user=current_user,
            acao=acao,
            motivo=motivo,
            modalidade=(request.form.get("modalidade") or "").strip(),
            periodos_input=periodos_input,
        )
        nome_mil = plano.militar.nome_completo if plano.militar else f"Militar #{plano.militar_id}"
        if acao in ("aprovar", "validar"):
            flash(f"Férias de {nome_mil} validadas com sucesso!", "success")
        elif acao == "alterar":
            flash(
                f"Período de {nome_mil} alterado e validado. O militar vê as novas datas e o motivo.",
                "success",
            )
        else:
            flash(
                f"Solicitação de {nome_mil} indeferida. Agora indique a nova data em 'Alterar período': "
                "ela já fica validada e o militar vê no sistema.",
                "warning",
            )
    except PermissionError as e:
        database.session.rollback()
        flash(str(e), "danger")
    except ValueError as e:
        database.session.rollback()
        flash(str(e), "warning")
    except Exception as e:
        database.session.rollback()
        current_app.logger.exception("Erro ao avaliar usufruto na chefia")
        flash(f"Erro ao processar avaliação: {e}", "danger")

    return redirect(request.referrer or url_for("paf.chefia_usufruto"))


@bp_paf.route("/chefia-usufruto/lancar/<int:militar_id>", methods=["POST"])
@login_required
def lancar_usufruto_chefia(militar_id: int):
    """A chefia preenche as datas de usufruto de um militar do seu painel que não
    enviou o pedido. Vale enquanto a validação da chefia daquele ano estiver aberta
    (o super usuário pode sempre). O lançamento já fica validado pela chefia."""
    destino = request.referrer or url_for("paf.chefia_usufruto")
    if not usuario_eh_chefe_ou_gestor_paf(current_user):
        flash("Sem permissão para lançar datas de usufruto.", "danger")
        return redirect(url_for("home"))

    ano = request.form.get("ano", type=int) or _ano_atual_manaus()
    if not is_super() and not servico_paf_aberto(SERVICO_VALIDACAO, ano):
        flash(f"A validação da chefia do PAF {ano} está fechada.", "warning")
        return redirect(destino)

    periodos_input = []
    for idx in (1, 2, 3):
        qtd_d = request.form.get(f"qtd_dias_{idx}", type=int)
        ini_s = (request.form.get(f"inicio_{idx}") or "").strip()
        if qtd_d or ini_s:
            periodos_input.append({"qtd_dias": qtd_d, "inicio": ini_s})

    try:
        plano = lancar_plano_usufruto_pela_chefia(
            militar_id=militar_id,
            ano=ano,
            chefe_user=current_user,
            modalidade=(request.form.get("modalidade") or "").strip(),
            periodos_input=periodos_input,
            observacao=(request.form.get("motivo") or "").strip(),
        )
        nome_mil = plano.militar.nome_completo if plano.militar else f"Militar #{militar_id}"
        flash(
            f"Datas de usufruto do PAF {ano} lançadas e validadas para {nome_mil}. O militar vê as datas no sistema.",
            "success",
        )
    except PermissionError as e:
        database.session.rollback()
        flash(str(e), "danger")
    except ValueError as e:
        database.session.rollback()
        flash(str(e), "warning")
    except Exception as e:
        database.session.rollback()
        current_app.logger.exception("Erro ao lançar usufruto pela chefia")
        flash(f"Erro ao lançar as datas de usufruto: {e}", "danger")

    return redirect(destino)


@bp_paf.route("/aprovar/<int:paf_id>", methods=["POST"])
@login_required
def aprovar(paf_id):
    # O PAF não passa mais pela chefia: vai direto para a DP. Só o DIRETOR DRH
    # reprova (devolvendo ao militar para corrigir) — a homologação é em /paf/validar.
    if not _pode_homologar_paf():
        flash("O PAF é avaliado diretamente pela DP.", "danger")
        return redirect(url_for("home"))

    paf = database.session.get(NovoPaf, paf_id)
    if not paf:
        flash("Registro não encontrado.", "danger")
        return redirect(url_for("paf.recebimento"))

    acao = (request.form.get("acao") or "").lower()
    motivo = (request.form.get("justificativa") or "").strip()
    agora_manaus = datetime.now(ZoneInfo("America/Manaus"))

    if acao == "aprovar":
        paf.status = "aprovado_chefe"
        paf.aprovado_por_user_id = current_user.id
        paf.aprovado_em = agora_manaus

    elif acao == "reprovar":
        if not motivo:
            flash("Informe a justificativa da reprovação.", "warning")
            return redirect(request.referrer or url_for("paf.minhas"))
        # (mantém o mesmo status; mude se quiser diferenciar)
        paf.status = "reprovado_chefe"
        paf.observacoes = motivo
        paf.aprovado_por_user_id = current_user.id
        paf.aprovado_em = agora_manaus

    else:
        flash("Ação inválida.", "warning")
        return redirect(request.referrer or url_for("paf.minhas"))

    database.session.commit()
    flash("Avaliação registrada.", "success")
    return redirect(request.referrer or url_for("paf.minhas"))


@bp_paf.route("/validar/<int:paf_id>", methods=["GET", "POST"])
@login_required
def validar(paf_id):
    if not _pode_homologar_paf():
        flash("Apenas a DP pode homologar.", "danger")
        return redirect(url_for("paf.minhas"))

    paf = database.session.get(NovoPaf, paf_id)
    if not paf:
        flash("Registro não encontrado.", "danger")
        return redirect(url_for("paf.minhas"))

    ano = paf.ano_referencia

    if request.method == "POST":
        # homologação feita direto da lista (/paf/recebimento) volta pra lista
        nxt = request.form.get("next") or ""
        destino = nxt if (nxt.startswith("/") and not nxt.startswith("//")) \
            else url_for("paf.validar", paf_id=paf.id)
        nome = paf.militar.nome_completo if paf.militar else f"PAF #{paf.id}"

        if request.form.get("acao") == "auto":
            if _alocar_automaticamente(paf):
                database.session.commit()
                flash("Alocado automaticamente.", "success")
                return redirect(destino)
            paf.status = "aguardando_drh"
            database.session.commit()
            flash("Todas as opções estão cheias. Selecione manualmente.", "warning")
            return redirect(destino)

        # manual
        mes_sel = request.form.get("mes_definido", type=int)
        if not mes_sel or mes_sel < 1 or mes_sel > 12:
            flash("Selecione um mês válido.", "warning")
            return redirect(destino)

        # Mês lotado bloqueia também a DP. A conta exclui a vaga que o próprio
        # militar já ocupa — quem já está no mês (pela 1ª opção) pode ser
        # homologado nele. A trava evita duas homologações na última vaga.
        _travar_mes(ano, mes_sel)
        v = _vagas_por_mes(ano, paf.id)[mes_sel]
        mes_txt = MESES_PT[mes_sel]
        if v["restantes"] is not None and v["restantes"] <= 0:
            database.session.rollback()
            flash(f"{mes_txt} está lotado ({v['ocupadas']}/{v['limite']}). {nome} não foi homologado — "
                  "escolha outro mês ou aumente o limite em Capacidade.", "danger")
            return redirect(destino)

        _homologar(paf, mes_sel)
        database.session.commit()
        flash(f"{nome}: homologado em {mes_txt}.", "success")
        return redirect(destino)

    return render_template("paf/paf_validar.html", paf=paf, vagas=_vagas_por_mes(ano, paf.id))


@bp_paf.route("/recebimento/homologar-alocados", methods=["POST"])
@login_required
def homologar_alocados():
    if not _pode_homologar_paf():
        flash("Apenas a DP pode homologar.", "danger")
        return redirect(url_for("paf.minhas"))

    ano = request.form.get("ano", type=int)
    if not ano:
        flash("Informe um ano de referência válido.", "danger")
        return redirect(url_for("paf.recebimento"))

    data_corte_raw = request.form.get("data_corte", "")
    try:
        data_corte = date.fromisoformat(data_corte_raw)
    except ValueError:
        flash("Informe uma data de corte válida.", "danger")
        return redirect(url_for("paf.recebimento", ano=ano or _ano_atual_manaus()))

    inicio_corte = datetime.combine(
        data_corte, datetime.min.time(), tzinfo=ZoneInfo("America/Manaus"))
    pendentes = (
        database.session.query(NovoPaf)
        .join(Militar, Militar.id == NovoPaf.militar_id)
        .filter(
            NovoPaf.ano_referencia == ano,
            NovoPaf.created_at >= inicio_corte,
            NovoPaf.status.in_(STATUS_A_HOMOLOGAR),
            Militar.inativo.isnot(True),
        )
        .order_by(NovoPaf.id.asc())
        .all()
    )

    if not pendentes:
        flash(
            f"Nenhum PAF pendente do ano {ano} foi encontrado a partir de "
            f"{data_corte.strftime('%d/%m/%Y')}.",
            "warning",
        )
        return redirect(url_for("paf.recebimento", ano=ano, status="a_homologar"))

    homologados = 0
    sem_vaga = 0
    for paf in pendentes:
        if _alocar_automaticamente(paf):
            homologados += 1
        else:
            paf.status = "aguardando_drh"
            sem_vaga += 1

    database.session.commit()
    flash(
        f"Lote concluído: {homologados} homologado(s); "
        f"{sem_vaga} permaneceu(ram) pendente(s) por falta de vaga.",
        "success" if sem_vaga == 0 else "warning",
    )
    return redirect(url_for("paf.recebimento", ano=ano, status="a_homologar"))


@bp_paf.route("/capacidade", methods=["GET", "POST"])
@login_required
def capacidade():
    if not _pode_homologar_paf():
        flash("Apenas o Diretor DRH (ou SUPER USER) pode alterar capacidade.", "danger")
        return redirect(url_for("paf.minhas"))

    ano = request.values.get("ano", type=int) or _ano_atual_manaus()

    # ---- efetivo total da corporação (militares com vínculo ativo em alguma OBM)
    MOF = MilitarObmFuncao
    efetivo_total = (database.session.query(func.count(func.distinct(MOF.militar_id)))
                     .filter(MOF.data_fim.is_(None))
                     .scalar() or 0)

    # Ação: distribuir automaticamente 1/12
    if request.method == "POST" and (request.form.get("acao") == "auto"):
        base = efetivo_total // 12
        resto = efetivo_total % 12
        for m in range(1, 13):
            sugestao = base + (1 if m <= resto else 0)
            row = (database.session.query(PafCapacidade)
                   .filter_by(ano=ano, mes=m).first())
            if not row:
                row = PafCapacidade(ano=ano, mes=m, limite=max(sugestao, 0))
                database.session.add(row)
            else:
                row.limite = max(sugestao, 0)
        database.session.commit()
        flash("Capacidade distribuída automaticamente (1/12 do efetivo).", "success")
        return redirect(url_for("paf.capacidade", ano=ano))

    # Ação: salvar edição manual
    if request.method == "POST":
        for m in range(1, 13):
            lim = request.form.get(f"limite_{m}", type=int)
            if lim is None:
                continue
            row = database.session.query(
                PafCapacidade).filter_by(ano=ano, mes=m).first()
            if not row:
                row = PafCapacidade(ano=ano, mes=m, limite=max(lim, 0))
                database.session.add(row)
            else:
                row.limite = max(lim, 0)
        database.session.commit()
        flash("Capacidade salva.", "success")
        return redirect(url_for("paf.capacidade", ano=ano))

    # ---- carregar dados para exibir
    rows = (database.session.query(PafCapacidade)
            .filter(PafCapacidade.ano == ano).all())
    limite_map = {r.mes: r.limite for r in rows}

    usado_map = _ocupacao_por_mes(ano)

    soma_limites = sum(limite_map.values()) if limite_map else 0
    diferenca = max(efetivo_total - soma_limites, 0)

    return render_template(
        "paf/paf_capacidade.html",
        ano=ano,
        limite_map=limite_map,
        usado_map=usado_map,
        efetivo_total=efetivo_total,
        soma_limites=soma_limites,
        diferenca=diferenca,
    )


# O PAF vai direto para a DP (sem etapa da chefia). "pendente"/"aprovado_chefe"
# ficaram só em registros antigos e contam como aguardando a DP.
STATUS_LABEL = {
    "nao_enviou": "Não enviou",
    "enviado": "Aguardando DP",
    "pendente": "Aguardando DP",
    "aprovado_chefe": "Aguardando DP",
    "aguardando_drh": "Aguardando DP",
    "reprovado_chefe": "Reprovado",
    "validado_drh": "Homologado (DP)",
}
# PAF enviado que a DP ainda não homologou (reprovado volta pro militar corrigir)
STATUS_A_HOMOLOGAR = ["enviado", "pendente", "aprovado_chefe", "aguardando_drh"]


def _recebimento_filtros() -> dict:
    a = request.args
    return dict(
        ano=a.get("ano", type=int) or _ano_atual_manaus(),
        status=(a.get("status") or "todos").lower(),
        q=(a.get("q") or "").strip(),
        obm_id=a.get("obm_id", type=int),
        pg_id=a.get("pg_id", type=int),
        mes=a.get("mes", type=int),
        sort=(a.get("sort") or "chegada").lower(),
        dir=(a.get("dir") or "desc").lower(),
    )


def _recebimento_consulta(f: dict):
    """Monta (rows_q já ordenada, kpi) respeitando filtros e escopo do usuário.
    Usada pela tela e pelo Excel, pra os dois mostrarem exatamente o mesmo recorte."""
    ano = f["ano"]
    D, M, PG, MOF, O = NovoPaf, Militar, PostoGrad, MilitarObmFuncao, Obm

    _is_mysql = "mysql" in os.environ.get("DATABASE_URL", "")

    if _is_mysql:
        sub_paf_max = (
            database.session.query(func.max(D.id).label("max_id"))
            .filter(D.ano_referencia == ano)
            .group_by(D.militar_id)
            .subquery()
        )
        ultimo_paf_sq = (
            database.session.query(
                D.militar_id.label("m_id"),
                D.id.label("paf_id"),
                D.status.label("paf_status"),
                D.opcao_1, D.opcao_2, D.opcao_3,
                D.mes_definido,
                D.recebido_em, D.created_at, D.updated_at,
                D.validado_em,
                D.justificativa,
                D.observacoes,
                literal(1).label("rn")
            )
            .join(sub_paf_max, D.id == sub_paf_max.c.max_id)
            .subquery()
        )
        obm_sq = (
            database.session.query(
                MOF.militar_id.label("m_id"),
                literal_column("GROUP_CONCAT(DISTINCT obm.sigla SEPARATOR ' / ')").label("obm_sigla"),
            )
            .join(O, O.id == MOF.obm_id)
            .filter(MOF.data_fim.is_(None))
            .group_by(MOF.militar_id)
            .subquery()
        )
    else:
        rn = func.row_number().over(
            partition_by=D.militar_id,
            order_by=(D.updated_at.desc().nullslast(), D.id.desc())
        ).label("rn")
        ultimo_paf_sq = (
            database.session.query(
                D.militar_id.label("m_id"),
                D.id.label("paf_id"),
                D.status.label("paf_status"),
                D.opcao_1, D.opcao_2, D.opcao_3,
                D.mes_definido,
                D.recebido_em, D.created_at, D.updated_at,
                D.validado_em,
                D.justificativa,
                D.observacoes,
                rn
            )
            .filter(D.ano_referencia == ano)
            .subquery()
        )
        obm_sq = (
            database.session.query(
                MOF.militar_id.label("m_id"),
                func.string_agg(func.distinct(O.sigla), literal(" / ")).label("obm_sigla"),
            )
            .join(O, O.id == MOF.obm_id)
            .filter(MOF.data_fim.is_(None))
            .group_by(MOF.militar_id)
            .subquery()
        )

    # ---- BASE: militares ativos com vínculo ativo em OBM — ou, mesmo sem
    # vínculo, com PAF no ano (senão o PAF conta no painel de vagas e some
    # da lista). Chefe continua limitado às OBMs dele (filtro abaixo). ----
    tem_paf_no_ano = exists().where(and_(D.militar_id == M.id, D.ano_referencia == ano))
    base_q = (
        database.session.query(M.id.label("m_id"))
        .outerjoin(MOF, and_(MOF.militar_id == M.id, MOF.data_fim.is_(None)))
        .filter(M.inativo.isnot(True))
        .filter(or_(MOF.id.isnot(None), tem_paf_no_ano))
    )
    if f["obm_id"]:
        base_q = base_q.filter(MOF.obm_id.in_(_obm_subtree_ids(f["obm_id"])))
    if f["pg_id"]:
        base_q = base_q.filter(M.posto_grad_id == f["pg_id"])
    if not _pode_homologar_paf():
        user_obms = _user_obm_ids()
        if user_obms:
            base_q = base_q.filter(MOF.obm_id.in_(user_obms))
        else:
            base_q = base_q.filter(literal(False))
    if f["q"]:
        ilike = f"%{f['q']}%"
        base_q = (
            base_q
            .join(PG, PG.id == M.posto_grad_id, isouter=True)
            .join(O, O.id == MOF.obm_id, isouter=True)
            .filter(or_(
                M.nome_completo.ilike(ilike),
                M.matricula.ilike(ilike),
                PG.sigla.ilike(ilike),
                O.sigla.ilike(ilike)
            ))
        )
    base_cte = base_q.distinct().subquery("base_militares")

    paf_join = and_(ultimo_paf_sq.c.m_id == base_cte.c.m_id, ultimo_paf_sq.c.rn == 1)
    st = ultimo_paf_sq.c.paf_status
    kpi_row = (
        database.session.query(
            func.count().label("total"),
            func.sum(case((ultimo_paf_sq.c.paf_id.is_(None), 1), else_=0)).label("nao_enviaram"),
            func.sum(case((st.in_(["pendente", "enviado"]), 1), else_=0)).label("pendentes"),
            func.sum(case((st == "aprovado_chefe", 1), else_=0)).label("aprovados_chefe"),
            func.sum(case((st == "aguardando_drh", 1), else_=0)).label("aguardando"),
            func.sum(case((st == "validado_drh", 1), else_=0)).label("validados"),
            func.sum(case((st == "reprovado_chefe", 1), else_=0)).label("reprovados"),
            func.sum(case((st.in_(STATUS_A_HOMOLOGAR), 1), else_=0)).label("a_homologar"),
        )
        .select_from(base_cte)
        .outerjoin(ultimo_paf_sq, paf_join)
    ).one()
    kpi = {k: int(getattr(kpi_row, k) or 0) for k in (
        "total", "nao_enviaram", "pendentes", "aprovados_chefe", "aguardando",
        "validados", "reprovados", "a_homologar")}

    # mês em que o militar ocupa vaga: definido pela DP ou 1ª opção
    mes_vaga = func.coalesce(ultimo_paf_sq.c.mes_definido, ultimo_paf_sq.c.opcao_1)

    cols = [
        M,
        PG.sigla.label("pg_sigla"),
        obm_sq.c.obm_sigla,
        ultimo_paf_sq.c.paf_id,
        ultimo_paf_sq.c.paf_status,
        ultimo_paf_sq.c.opcao_1,
        ultimo_paf_sq.c.opcao_2,
        ultimo_paf_sq.c.opcao_3,
        ultimo_paf_sq.c.mes_definido,
        mes_vaga.label("mes_vaga"),
        ultimo_paf_sq.c.recebido_em,
        ultimo_paf_sq.c.created_at,
        ultimo_paf_sq.c.validado_em,
        ultimo_paf_sq.c.justificativa,
        ultimo_paf_sq.c.observacoes,
    ]
    rows_q = (
        database.session.query(*cols)
        .join(base_cte, base_cte.c.m_id == M.id)
        .outerjoin(obm_sq, obm_sq.c.m_id == M.id)
        .outerjoin(PG, PG.id == M.posto_grad_id)
        .outerjoin(ultimo_paf_sq, and_(ultimo_paf_sq.c.m_id == M.id, ultimo_paf_sq.c.rn == 1))
    )

    status = f["status"]
    if status == "nao_enviou":
        rows_q = rows_q.filter(ultimo_paf_sq.c.paf_id.is_(None))
    elif status == "pendente":
        rows_q = rows_q.filter(st.in_(["pendente", "enviado"]))
    elif status == "a_homologar":
        rows_q = rows_q.filter(st.in_(STATUS_A_HOMOLOGAR))
    elif status != "todos":
        rows_q = rows_q.filter(st == status)

    if f["mes"] and 1 <= f["mes"] <= 12:
        rows_q = rows_q.filter(mes_vaga == f["mes"])

    desc = f["dir"] == "desc"
    chegada = func.coalesce(ultimo_paf_sq.c.recebido_em, ultimo_paf_sq.c.created_at, ultimo_paf_sq.c.updated_at)
    ordem = {
        "chegada": chegada,
        "nome": M.nome_completo,
        "pg": PG.id,
        "obm": obm_sq.c.obm_sigla,
        "status": st,
        "mes": mes_vaga,
        "paf": ultimo_paf_sq.c.paf_id,
    }.get(f["sort"], M.nome_completo)
    if _is_mysql:
        ob = (case((ordem.is_(None), 1), else_=0), ordem.desc() if desc else ordem.asc())
        rows_q = rows_q.order_by(*ob, M.nome_completo.asc())
    else:
        ob = ordem.desc().nullslast() if desc else ordem.asc().nullslast()
        rows_q = rows_q.order_by(ob, M.nome_completo.asc())

    return rows_q, kpi


def _anos_paf() -> list[int]:
    anos = {_ano_atual_manaus()}
    anos.update(a for (a,) in database.session.query(NovoPaf.ano_referencia).distinct())
    anos.update(a for (a,) in database.session.query(PafCapacidade.ano).distinct())
    return sorted(anos, reverse=True)


@bp_paf.route("/recebimento", methods=["GET"])
@login_required
def recebimento():
    if not _pode_homologar_paf():
        flash("Acesso restrito ao Diretor DRH (ou SUPER USER).", "danger")
        return redirect(url_for("home"))

    f = _recebimento_filtros()
    page = max(1, request.args.get("page", type=int) or 1)
    per_page = min(200, request.args.get("per_page", type=int) or 50)

    rows_q, kpi = _recebimento_consulta(f)
    total = database.session.execute(
        rows_q.order_by(None).statement.with_only_columns(func.count())).scalar() or 0
    rows_page = rows_q.limit(per_page).offset((page - 1) * per_page).all()
    total_pages = max(ceil(total / per_page), 1)

    is_drh = _pode_homologar_paf()
    obms, postos = _cached_obms_postos()

    # filtros ativos (sem page) pra montar links de paginação, cards e Excel
    qs = {k: v for k, v in dict(f, per_page=per_page).items() if v not in (None, "", "todos")}

    return render_template(
        "paf/paf_recebimento.html",
        linhas=rows_page,
        f=f, qs=qs,
        ano=f["ano"], anos=_anos_paf(),
        obms=obms, postos=postos,
        is_drh=is_drh,
        kpi=kpi,
        vagas=_vagas_por_mes(f["ano"]) if is_drh else None,
        meses=MESES_PT,
        status_label=STATUS_LABEL,
        page=page, per_page=per_page, total=total, total_pages=total_pages,
    )


@bp_paf.route("/recebimento/excel", methods=["GET"])
@login_required
def recebimento_excel():
    if not _pode_homologar_paf():
        flash("Acesso restrito ao Diretor DRH (ou SUPER USER).", "danger")
        return redirect(url_for("home"))

    f = _recebimento_filtros()
    rows_q, _kpi = _recebimento_consulta(f)
    ano = f["ano"]

    def dt(v, fmt="%d/%m/%Y"):
        return v.strftime(fmt) if v else ""

    def mes(n):
        return MESES_PT[n] if n and 1 <= n <= 12 else ""

    data = []
    for r in rows_q.all():
        m = r[0]
        st = (r.paf_status or "nao_enviou").lower()
        data.append({
            "PAF": r.paf_id or "",
            "Posto/Graduação": r.pg_sigla or "",
            "Nome": m.nome_completo,
            "Matrícula": m.matricula,
            "OBM": r.obm_sigla or "",
            "Status": STATUS_LABEL.get(st, r.paf_status or ""),
            "1ª opção": mes(r.opcao_1),
            "2ª opção": mes(r.opcao_2),
            "3ª opção": mes(r.opcao_3),
            "Mês da vaga": mes(r.mes_vaga),
            "Mês homologado (DP)": mes(r.mes_definido),
            "Homologado em": dt(r.validado_em, "%d/%m/%Y %H:%M"),
            "Enviado em": dt(r.recebido_em or r.created_at, "%d/%m/%Y %H:%M"),
            "Justificativa do militar": r.justificativa or "",
            "Motivo da reprovação": r.observacoes or "",
        })
    colunas = list(data[0].keys()) if data else ["PAF", "Nome"]
    df = pd.DataFrame(data, columns=colunas)

    vagas = _vagas_por_mes(ano)
    df_vagas = pd.DataFrame([{
        "Mês": MESES_PT[m],
        "Limite": v["limite"] if v["limite"] is not None else "sem limite",
        "Ocupadas": v["ocupadas"],
        "Restantes": v["restantes"] if v["restantes"] is not None else "",
    } for m, v in vagas.items()])

    output = BytesIO()
    with pd.ExcelWriter(output, engine="xlsxwriter") as writer:
        for nome_aba, frame in (("PAF", df), ("Vagas por mês", df_vagas)):
            frame.to_excel(writer, index=False, sheet_name=nome_aba)
            ws = writer.sheets[nome_aba]
            ws.freeze_panes(1, 0)
            ws.autofilter(0, 0, max(len(frame), 1), len(frame.columns) - 1)
            for i, col in enumerate(frame.columns):
                maior = max([len(str(col))] + [len(str(x)) for x in frame[col].head(500)])
                ws.set_column(i, i, min(maior + 2, 45))
    output.seek(0)

    registrar_log_download(f"PAF Recebimento {ano}", colunas,
                           {k: v for k, v in f.items() if v not in (None, "", "todos")})

    return send_file(
        output,
        download_name=f"paf_recebimento_{ano}.xlsx",
        as_attachment=True,
        mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )


@bp_paf.route("/editar/<int:paf_id>", methods=["GET", "POST"])
@login_required
def editar(paf_id):
    paf = database.session.get(NovoPaf, paf_id)
    if not paf:
        flash("Registro não encontrado.", "danger")
        return redirect(url_for("paf.minhas"))

    # Só o próprio militar (ou SUPER) edita o PAF reprovado
    meu_militar = get_militar_por_user(current_user)
    if not (_is_super_user() or (meu_militar and meu_militar.id == paf.militar_id)):
        flash("Você não pode editar este PAF.", "danger")
        return redirect(url_for("paf.minhas"))

    # Somente quando reprovado
    if (paf.status or "").lower() not in ("reprovado_chefe",):
        flash("Este PAF não está disponível para edição.", "warning")
        return redirect(url_for("paf.minhas"))

    if request.method == "POST":
        # --- Meses (pagamento) ---
        opcao_1_anterior = paf.opcao_1
        opcoes_anteriores = {paf.opcao_1, paf.opcao_2, paf.opcao_3}
        try:
            paf.opcao_1 = int(request.form.get("opcao_1"))
            paf.opcao_2 = int(request.form.get("opcao_2"))
            paf.opcao_3 = int(request.form.get("opcao_3"))
        except (TypeError, ValueError):
            flash("Selecione as três opções de pagamento.", "warning")
            return redirect(request.url)

        if len({paf.opcao_1, paf.opcao_2, paf.opcao_3}) < 3:
            database.session.rollback()
            flash("As três opções de pagamento devem ser diferentes.", "warning")
            return redirect(request.url)

        # trocou a 1ª opção (e a DP ainda não definiu mês): precisa ter vaga no novo mês
        if (paf.mes_definido is None and paf.opcao_1 != opcao_1_anterior
                and not _tem_vaga_1a_opcao(paf.ano_referencia, paf.opcao_1, paf.id)):
            database.session.rollback()
            flash("O mês escolhido como 1ª opção não tem mais vagas. Escolha outro.", "warning")
            return redirect(request.url)

        # 2ª/3ª opção: mês novo (que ele ainda não tinha) não pode estar lotado
        lotados = _meses_lotados(paf.ano_referencia, paf.id)
        for ordem, mes in ((2, paf.opcao_2), (3, paf.opcao_3)):
            if mes in lotados and mes not in opcoes_anteriores:
                database.session.rollback()
                flash(f"{MESES_PT[mes]} está lotado e não pode ser escolhido como {ordem}ª opção. Escolha outro.", "warning")
                return redirect(request.url)

        paf.justificativa = (request.form.get("observacoes") or "").strip()

        # Reenvia para a esteira
        paf.status = "pendente"
        paf.aprovado_por_user_id = None
        paf.aprovado_em = None
        paf.validado_por_user_id = None
        paf.validado_em = None

        database.session.commit()
        flash("Alterações salvas e reenviadas à DP.", "success")
        return redirect(url_for("paf.minhas"))

    # GET — renderiza
    ctx = dict(
        paf=paf,
        ano=paf.ano_referencia,
        militar=paf.militar,
        posto_grad_sigla=(
            paf.militar.posto_grad.sigla if paf.militar and paf.militar.posto_grad else ""),
        opcao_1=paf.opcao_1,
        opcao_2=paf.opcao_2,
        opcao_3=paf.opcao_3,
        observacoes=paf.justificativa or "",
        motivo_reprovacao=paf.observacoes or "",
        vagas=_vagas_por_mes(paf.ano_referencia, paf.id),
    )
    return render_template("paf/paf_editar.html", **ctx)


@bp_paf.route("/detalhe/<int:paf_id>", methods=["GET"])
@login_required
def detalhe(paf_id):
    paf = database.session.get(NovoPaf, paf_id)
    if not paf:
        flash("PAF não encontrado.", "danger")
        return redirect(url_for("paf.minhas"))

    # Permissão: Diretor DRH ou o próprio militar
    is_drh = _pode_homologar_paf()
    sou_dono = False
    try:
        meu_militar = get_militar_por_user(current_user)
        sou_dono = bool(meu_militar and meu_militar.id == paf.militar_id)
    except Exception:
        pass
    pode_ver = is_drh or sou_dono
    if not pode_ver:
        flash("Você não tem permissão para ver este PAF.", "warning")
        return redirect(url_for("paf.minhas"))

    # Dados do militar/PG/OBM (atuais)
    M, PG, MOF, O = Militar, PostoGrad, MilitarObmFuncao, Obm
    m_row = (database.session.query(M, PG.sigla.label("pg_sigla"), O.sigla.label("obm_sigla"))
             .outerjoin(PG, PG.id == M.posto_grad_id)
             .outerjoin(MOF, and_(MOF.militar_id == M.id, MOF.data_fim.is_(None)))
             .outerjoin(O, O.id == MOF.obm_id)
             .filter(M.id == paf.militar_id)
             .first())
    militar, pg_sigla, obm_sigla = (m_row or (None, None, None))

    return render_template(
        "paf/paf_detalhe.html",
        paf=paf, militar=militar, pg_sigla=pg_sigla, obm_sigla=obm_sigla
    )


@bp_paf.route("/relatorio-geral", methods=["GET"])
@login_required
def relatorio_geral():
    ano = request.args.get("ano", type=int) or 2026

    q = (
        database.session.query(
            Militar,
            NovoPaf.mes_definido.label("mes_definido"),
            PafFeriasPlano.direito_total_dias,
            PafFeriasPlano.qtd_dias_p1, PafFeriasPlano.inicio_p1, PafFeriasPlano.fim_p1, PafFeriasPlano.mes_usufruto_p1,
            PafFeriasPlano.qtd_dias_p2, PafFeriasPlano.inicio_p2, PafFeriasPlano.fim_p2, PafFeriasPlano.mes_usufruto_p2,
            PafFeriasPlano.qtd_dias_p3, PafFeriasPlano.inicio_p3, PafFeriasPlano.fim_p3, PafFeriasPlano.mes_usufruto_p3,
        )
        .outerjoin(NovoPaf, and_(NovoPaf.militar_id==Militar.id, NovoPaf.ano_referencia==ano))
        .outerjoin(PafFeriasPlano, and_(PafFeriasPlano.militar_id==Militar.id, PafFeriasPlano.ano_referencia==ano))
        .order_by(Militar.nome_completo.asc())
    )

    rows = q.all()

    # índice 0 vazio para permitir acesso direto por número do mês (1..12)
    meses_pt = ["", "Janeiro","Fevereiro","Março","Abril","Maio","Junho",
                "Julho","Agosto","Setembro","Outubro","Novembro","Dezembro"]

    return render_template("paf/relatorio_geral.html", ano=ano, rows=rows, meses_pt=meses_pt)


@bp_paf.route("/relatorio-geral-excel")
@login_required
def relatorio_geral_excel():
    ano = request.args.get("ano", type=int) or 2026

    # 🔤 Mapeamento dos meses
    meses_pt = [
        "", "Janeiro", "Fevereiro", "Março", "Abril", "Maio", "Junho",
        "Julho", "Agosto", "Setembro", "Outubro", "Novembro", "Dezembro"
    ]

    def fmt_dt(d):
        return d.strftime("%d/%m/%Y") if d else ""

    def nome_mes(num):
        try:
            return meses_pt[num] if num and 1 <= num <= 12 else ""
        except Exception:
            return ""

    def cat(status):
        if status is None:
            return "Não enviou"
        if status.lower() == "pendente":
            return "Pendente (chefia)"
        return "Enviou"

    # 🧮 Query base — agora trazendo também o Posto/Grad
    q = (
        database.session.query(
            Militar.nome_completo,
            Militar.matricula,
            PostoGrad.sigla.label("pg_sigla"),      # 🔥 NOVO: posto/grad
            NovoPaf.mes_definido.label("mes_definido"),
            PafFeriasPlano.direito_total_dias,
            PafFeriasPlano.qtd_dias_p1, PafFeriasPlano.inicio_p1, PafFeriasPlano.fim_p1, PafFeriasPlano.mes_usufruto_p1,
            PafFeriasPlano.qtd_dias_p2, PafFeriasPlano.inicio_p2, PafFeriasPlano.fim_p2, PafFeriasPlano.mes_usufruto_p2,
            PafFeriasPlano.qtd_dias_p3, PafFeriasPlano.inicio_p3, PafFeriasPlano.fim_p3, PafFeriasPlano.mes_usufruto_p3,
            NovoPaf.status.label("status_paf"),
        )
        .outerjoin(NovoPaf, and_(NovoPaf.militar_id == Militar.id,
                                 NovoPaf.ano_referencia == ano))
        .outerjoin(PafFeriasPlano, and_(PafFeriasPlano.militar_id == Militar.id,
                                        PafFeriasPlano.ano_referencia == ano))
        .outerjoin(PostoGrad, PostoGrad.id == Militar.posto_grad_id)  # 👈 join no PG
        .filter(Militar.inativo == False)  # ✅ só militares ativos
        .order_by(Militar.nome_completo.asc())
    )

    rows = q.all()

    # 🧾 Construção dos dados
    data = []
    for (nome, matricula, pg_sigla, mes_definido, direito_total_dias,
         q1, i1, f1, mu1,
         q2, i2, f2, mu2,
         q3, i3, f3, mu3,
         status_paf) in rows:

        data.append({
            "Posto/Graduação": pg_sigla or "",      # 🔥 NOVO CAMPO
            "Nome": nome,
            "Matrícula": matricula,
            "Categoria": cat(status_paf),
            "Status bruto": status_paf or "",
            "Direito total (dias)": direito_total_dias or "",
            "1º Período - Qtde": q1 or "",
            "1º Período - Início": fmt_dt(i1),
            "1º Período - Fim": fmt_dt(f1),
            "1º Período - Mês usufruto": nome_mes(mu1),
            "2º Período - Qtde": q2 or "",
            "2º Período - Início": fmt_dt(i2),
            "2º Período - Fim": fmt_dt(f2),
            "2º Período - Mês usufruto": nome_mes(mu2),
            "3º Período - Qtde": q3 or "",
            "3º Período - Início": fmt_dt(i3),
            "3º Período - Fim": fmt_dt(f3),
            "3º Período - Mês usufruto": nome_mes(mu3),
            "Mês validado (mes_definido)": nome_mes(mes_definido),
        })

    df = pd.DataFrame(data)
    output = BytesIO()

    with pd.ExcelWriter(output, engine="xlsxwriter") as writer:
        df.to_excel(writer, index=False, sheet_name="Geral")
        df[df["Categoria"] == "Não enviou"].to_excel(writer, index=False, sheet_name="Não enviou")
        df[df["Categoria"] == "Pendente (chefia)"].to_excel(writer, index=False, sheet_name="Pendente chefia")
        df[df["Categoria"] == "Enviou"].to_excel(writer, index=False, sheet_name="Enviou")

    output.seek(0)
    return send_file(
        output,
        download_name=f"relatorio_geral_{ano}.xlsx",
        as_attachment=True,
        mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )
