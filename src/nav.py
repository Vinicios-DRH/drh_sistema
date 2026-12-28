# src/nav.py
from __future__ import annotations

from typing import Any, Callable, Dict, List, Optional

from flask import session, url_for
from flask_login import current_user
from src.decorators.control import has_perm, _get_pg_id_user, _is_auditor_vinculo
from src.authz import (
    can_manage_cursos_cbmam,
    can_see_taf_panel,
    can_view_pesquisa_institucional_resultados,
    is_super,
    is_super_or_perm,
    pode_ver_autoatendimento_militar,
)


def _safe_url(endpoint: str, **values) -> str:
    """
    Gera url_for sem quebrar.
    Se endpoint exigir parâmetro e ele não vier, devolve '#'.
    """
    try:
        return url_for(endpoint, **values)
    except Exception:
        return "#"


def _is_super() -> bool:
    return is_super()


def _rule_true() -> bool:
    return True


def _rule_funcao_in(ids: List[int]) -> bool:
    return int(getattr(current_user, "funcao_user_id", 0) or 0) in set(ids)


def _rule_user_id_is(uid: int) -> bool:
    return int(getattr(current_user, "id", 0) or 0) == int(uid)


def _rule_paf_solicitante() -> bool:
    # Mesma regra da rota /paf/novo (paf_service.pode_enviar_paf): conta
    # ATUALIZACAO CADASTRAL ou de comando (chefe/diretor/subdiretor...), e só
    # os postos liberados na etapa atual.
    if not getattr(current_user, "is_authenticated", False):
        return False
    from src.services.paf_service import conta_envia_paf, pode_enviar_paf
    if not conta_envia_paf(current_user):
        return False  # evita consultar o militar pra quem nunca vai ver o menu
    from src.formatar_cpf import get_militar_por_user
    return pode_enviar_paf(current_user, get_militar_por_user(current_user))


def _rule_paf_minhas() -> bool:
    """"Minhas Solicitações" continua visível com a solicitação fechada, para
    quem já enviou PAF do ano (acompanhar a homologação / corrigir reprovado)."""
    if not getattr(current_user, "is_authenticated", False):
        return False
    from datetime import datetime
    from zoneinfo import ZoneInfo
    from src.formatar_cpf import get_militar_por_user
    from src.models import NovoPaf
    from src.services.paf_service import conta_envia_paf
    if not conta_envia_paf(current_user):
        return False
    militar = get_militar_por_user(current_user)
    if not militar:
        return False
    ano = datetime.now(ZoneInfo("America/Manaus")).year + 1  # PAF é sempre do ano seguinte
    return NovoPaf.query.filter_by(militar_id=militar.id, ano_referencia=ano).first() is not None


def _rule_analise_vinculo() -> bool:
    """Quem recebeu as permissões de análise das declarações de vínculo no
    painel, qualquer que seja a função da conta (inclusive ATUALIZACAO
    CADASTRAL). Usa a mesma checagem de ANALISE_VINCULO que a rota faz."""
    return _is_auditor_vinculo() and has_perm("NAV_VALIDACOES_RECEBIMENTO")


def _rule_alunos_total() -> bool:
    """
    Regra original:
      - (funcao == 2 e obm_id_1 == 26) OU funcao in {5,6}
    """
    funcao = int(getattr(current_user, "funcao_user_id", 0) or 0)
    obm = int(getattr(current_user, "obm_id_1", 0) or 0)
    return (funcao == 2 and obm == 26) or (funcao in {5, 6})


def _mk_item(
    label: str,
    endpoint: str,
    icon: str = "",
    perm: Optional[str] = None,
    rule: Callable[[], bool] = _rule_true,
    endpoint_kwargs: Optional[dict] = None,
) -> Dict[str, Any]:
    endpoint_kwargs = endpoint_kwargs or {}

    return {
        "type": "item",
        "label": label,
        "icon": icon,
        "href": _safe_url(endpoint, **endpoint_kwargs),
        "endpoint": endpoint,
        "kwargs": endpoint_kwargs,
        "disabled": False,
        "perm": perm,
        "rule": rule,
    }


def _mk_group(label: str, icon: str, children: List[Dict[str, Any]], perm=None, rule=_rule_true):
    return {
        "type": "group",
        "label": label,
        "icon": icon,
        "children": children,
        "perm": perm,
        "rule": rule,
    }


def _is_visible(node: Dict[str, Any]) -> bool:
    # regra (condição)
    if not node.get("rule", _rule_true)():
        return False

    # permissão (se houver)
    perm = node.get("perm")
    if perm and not has_perm(perm):
        return False

    # grupo: precisa ter pelo menos 1 filho visível
    if node.get("type") == "group":
        visible_children = [c for c in node.get(
            "children", []) if _is_visible(c)]
        node["children"] = visible_children
        return len(visible_children) > 0

    return True


def _rule_paf_usufruto() -> bool:
    if not getattr(current_user, "is_authenticated", False):
        return False
    from src.services.paf_service import conta_envia_paf
    return conta_envia_paf(current_user) or _is_super()


def _rule_paf_chefia_usufruto() -> bool:
    if not getattr(current_user, "is_authenticated", False):
        return False
    from src.services.paf_usufruto_service import usuario_eh_chefe_ou_gestor_paf
    return usuario_eh_chefe_ou_gestor_paf(current_user)


def _rule_painel_usufruto() -> bool:
    from src.routes.painel_usufruto import pode_ver_painel_usufruto
    return pode_ver_painel_usufruto()


def pode_ver_ferias_super() -> bool:
    return is_super_or_perm("NAV_FERIAS_SUPER")


def build_nav(militar_id_atual: Optional[int] = None) -> List[Dict[str, Any]]:
    """
    Retorna a árvore de menus (itens e grupos).
    - SUPER USER vê tudo.
    - Para o resto, o controle principal vira PERMISSÃO (UserPermissao),
      mas mantendo algumas regras antigas onde faz sentido (funcao/obm/pg_id).
    """
    is_super = _is_super()
    is_super_or_perm = pode_ver_ferias_super()
    funcao_id = int(getattr(current_user, "funcao_user_id", 0) or 0)

    # ===== Regras antigas equivalentes =====
    pode_novo = (funcao_id == 12)  # declaração vínculo (antigo)
    pode_recebimento = funcao_id in {1, 2, 5, 6, 7}
    pode_ver_validacoes = pode_recebimento or _rule_user_id_is(394)
    pode_paf = _rule_paf_solicitante()
    pode_paf_minhas = (not pode_paf) and _rule_paf_minhas()
    # "PAF do Efetivo": só DIRETOR DRH e SUPER USER (mesma regra das rotas)
    from src.services.paf_service import pode_homologar_paf
    pode_paf_efetivo = pode_homologar_paf(current_user)

    nav: List[Dict[str, Any]] = []

    # Início
    nav.append(_mk_item("Início", "home", icon="fas fa-home"))

    # PAF do Efetivo: só DIRETOR DRH e SUPER USER (veem todo o efetivo e
    # homologam). Chefes, diretores, comandantes e contas DRH não veem.
    nav.append(
        _mk_item(
            "PAF do Efetivo",
            "paf.recebimento",
            icon="fas fa-calendar-check",
            rule=(lambda: pode_paf_efetivo),
        )
    )

    # Declaração de Vínculo (no antigo, estava “apagado” / comentado)
    # Aqui eu deixo como item controlável por permissão, mas respeitando o "pode_novo".
    nav.append(
        _mk_item(
            "Declaração de Vínculo",
            "acumulo.novo",
            icon="fas fa-user",
            perm="NAV_DECLARACAO_VINCULO",
            rule=(lambda: is_super or pode_novo) if militar_id_atual else (
                lambda: False),
            endpoint_kwargs={
                "militar_id": militar_id_atual} if militar_id_atual else {},
        )
    )

    # Meus Cursos CBMAM (autoatendimento): além do ATUALIZACAO CADASTRAL de
    # sempre, também quem foi promovido a CHEFE mas continua sendo militar.
    # Sem `perm` de propósito: teria que ser concedida individualmente pra
    # cada militar no painel de permissões, o que é inviável em escala. A
    # regra de negócio (rule) já resolve sozinha quem deve ver o item, e a
    # rota tem a mesma checagem (pode_ver_autoatendimento_militar) por trás.
    nav.append(
        _mk_item(
            "Meus Cursos CBMAM",
            "meus_cursos",
            icon="fas fa-graduation-cap",
            rule=(lambda: is_super or pode_ver_autoatendimento_militar()) if militar_id_atual else (
                lambda: False),
        )
    )

    # Pesquisa Institucional (LNTD / ESASP): disponível para todos os militares
    # com perfil ATUALIZACAO CADASTRAL (e autoatendimento militar).
    nav.append(
        _mk_item(
            "Pesquisa Institucional",
            "pesquisa_institucional_form",
            icon="fas fa-poll-h",
            rule=(lambda: is_super or pode_ver_autoatendimento_militar()),
        )
    )

    # Validações
    nav.append(
        _mk_group(
            "Validações",
            icon="fas fa-user-friends",
            # Sem `perm` no grupo: quem tem a análise de vínculo liberada vê o
            # menu mesmo sem NAV_VALIDACOES e fora das funções de sempre.
            rule=(lambda: is_super
                  or (pode_ver_validacoes and has_perm("NAV_VALIDACOES"))
                  or _rule_analise_vinculo()),
            children=[
                _mk_item(
                    "Declarações — Recebimento",
                    "acumulo.recebimento",
                    perm="NAV_VALIDACOES_RECEBIMENTO",
                ),
                _mk_item(
                    "Processos Inclusão de Dependentes",
                    "dep.drh_lista_processos",
                    perm="NAV_VALIDACOES_DEP_PROCESSOS",
                    rule=(lambda: is_super or (
                        pode_recebimento and has_perm("NAV_VALIDACOES"))),
                ),
            ],
        )
    )

    nav.append(
        _mk_group(
            "TAF",
            icon="fas fa-stopwatch",
            perm="NAV_TAF",
            rule=(lambda: is_super or can_see_taf_panel()),
            children=[
                _mk_item(
                    "Painel de Avaliações",
                    "taf_admin.painel",
                    icon="fas fa-clipboard-check",
                    perm="NAV_TAF_PAINEL",
                    rule=(lambda: is_super or can_see_taf_panel()),
                ),
            ],
        )
    )

    nav.append(
        _mk_group(
            "Cursos CBMAM (BM-3)",
            icon="fas fa-graduation-cap",
            rule=(lambda: is_super or can_manage_cursos_cbmam() or can_view_pesquisa_institucional_resultados()),
            children=[
                _mk_item(
                    "Painel administrativo",
                    "cursos_cbmam_admin",
                    rule=(lambda: is_super or can_manage_cursos_cbmam()),
                ),
                _mk_item(
                    "Histórico",
                    "cursos_cbmam_historico",
                    rule=(lambda: is_super or can_manage_cursos_cbmam()),
                ),
                _mk_item(
                    "Pesquisa Institucional — Resultados",
                    "pesquisa_institucional_resultados",
                    rule=(lambda: is_super or can_view_pesquisa_institucional_resultados()),
                ),
            ],
        )
    )

    # Plano Anual de Férias (Solicitante e Validação da Chefia)
    nav.append(
        _mk_group(
            "Plano Anual de Férias",
            icon="fas fa-calendar-alt",
            rule=(lambda: _rule_paf_usufruto() or _rule_paf_chefia_usufruto() or pode_paf or pode_paf_minhas
                  or _is_super() or _rule_painel_usufruto()),
            children=[
                _mk_item(
                    "Solicitar Datas de Usufruto",
                    "paf.usufruto",
                    rule=_rule_paf_usufruto,
                ),
                _mk_item(
                    "Minhas Solicitações",
                    "paf.minhas",
                    rule=_rule_paf_usufruto,
                ),
                _mk_item(
                    "Validação da Chefia (Usufruto)",
                    "paf.chefia_usufruto",
                    rule=_rule_paf_chefia_usufruto,
                ),
                _mk_item(
                    "Painel do Usufruto",
                    "painel_usufruto",
                    rule=_rule_painel_usufruto,
                ),
                _mk_item(
                    "Abrir/Fechar Serviços do PAF",
                    "paf_servicos",
                    rule=_is_super,
                ),
                _mk_item(
                    "Janela de Alteração de Férias",
                    "ferias_janela",
                    rule=_is_super,
                ),
                _mk_item(
                    "Direito a 40 dias",
                    "ferias_40_dias",
                    rule=_is_super,
                ),
            ],
        )
    )

    # Inclusão de Dependentes (Solicitante)
    nav.append(
        _mk_group(
            "Inclusão de Dependentes",
            icon="fas fa-user-friends",
            perm="NAV_DEP_SOLICITANTE",
            rule=_rule_true,  # regra específica em cada item, pois pode ser diferente
            children=[
                _mk_item("Solicitar Inclusão", "dep.requerimento_form",
                         perm="NAV_DEP_REQUERER"),
                _mk_item("Acompanhar solicitação",
                         "dep.militar_acompanhar", perm="NAV_DEP_ACOMPANHAR"),
            ],
        )
    )

    # DRH / SUPER (Documentação, Militares, Motoristas, Pagadoria, Convocação e afins) — regra antiga: funcao in {5,6,7,12}
    rule_drh_like = (lambda: is_super or _rule_funcao_in([1, 2, 5, 6, 7, 12]))

    nav.append(
        _mk_group(
            "Documentação",
            icon="fas fa-id-card",
            perm="NAV_DOCS",
            rule=rule_drh_like,
            children=[
                _mk_item("Licença Especial", "gerar_le", perm="NAV_DOCS_LE"),
                _mk_item("Indeferida Licença Especial",
                         "indeferimento_le", perm="NAV_DOCS_LE_INDEF"),
                _mk_item("Licença Paternidade",
                         "gerar_lp", perm="NAV_DOCS_LP"),
                _mk_item("Certidão de Casamento",
                         "gerar_certidao_casamento", perm="NAV_DOCS_CASAMENTO"),
                _mk_item("Certidão de Óbito", "gerar_certidao_obito",
                         perm="NAV_DOCS_OBITO"),
                _mk_item("Tempo de Serviço", "certidao_tempo_servico",
                         perm="NAV_DOCS_TEMPO"),
                _mk_item("Exercício de Atividade Atípica",
                         "certidao_exercicio_atv_atipica", perm="NAV_DOCS_ATIPICA"),
                _mk_item("Declaração", "declaracao",
                         perm="NAV_DOCS_DECLARACAO"),
                _mk_item("Nota de Elogio", "nota_elogio",
                         perm="NAV_DOCS_ELOGIO"),
            ],
        )
    )

    nav.append(
        _mk_group(
            "Militares Ativos",
            icon="fas fa-user-friends",
            perm="NAV_MIL_ATIVOS",
            rule=rule_drh_like,
            children=[
                _mk_item("Mapa da Força", "militares",
                         perm="NAV_MIL_ATIVOS_MAPA"),
                _mk_item("Adicionar Militar", "adicionar_militar",
                         perm="NAV_MIL_ATIVOS_ADD"),
                _mk_item("Importar Planilha", "tela_importar_militares",
                         perm="NAV_MIL_ATIVOS_IMPORT"),
                _mk_item("Militares a disposição",
                         "militares_a_disposicao", perm="NAV_MIL_ATIVOS_DISP"),
                _mk_item("Militares agregados", "militares_agregados",
                         perm="NAV_MIL_ATIVOS_AGREG"),
                _mk_item("Licença Especial", "licenca_especial",
                         perm="NAV_MIL_ATIVOS_LE"),
                _mk_item("LTS", "lts", perm="NAV_MIL_ATIVOS_LTS"),
                _mk_item("Militares por cadete", "relatorio_cadetes_militares",
                         perm="NAV_MIL_ATIVOS_CADETES"),
                _mk_item(
                    "Histórico do Militar",
                    "historico_militar.pagina_historico",
                    icon="fas fa-history",
                    perm="NAV_HISTORICO_MILITAR",
                    # ou só (lambda: True) se quiser liberar pra qualquer função, desde que tenha perm
                    rule=rule_drh_like,
                ),
            ],
        )
    )

    nav.append(
        _mk_group(
            "Militares Inativos",
            icon="fas fa-user-friends",
            perm="NAV_MIL_INATIVOS",
            rule=rule_drh_like,
            children=[
                _mk_item("Mapa da Força Inativos",
                         "listar_militares_inativos", perm="NAV_MIL_INATIVOS_MAPA"),
                _mk_item("Adicionar Militar Inativo",
                         "adicionar_militar_inativo", perm="NAV_MIL_INATIVOS_ADD"),
            ],
        )
    )

    nav.append(
        _mk_item(
            "Gestão da Chefia",
            "gestao_chefia",
            icon="fas fa-clipboard-list",
            perm="NAV_GESTAO_CHEFIA",
            rule=(lambda: getattr(current_user, "is_authenticated", False)),
        )
    )

    nav.append(
        _mk_group(
            "Junta Médica",
            icon="fas fa-notes-medical",
            perm="NAV_JUNTA",
            children=[
                _mk_item(
                    "Nova Inspeção / Licença",
                    "junta.nova_licenca",
                    icon="fas fa-file-medical",
                    perm="NAV_JUNTA_NOVA",
                ),
                _mk_item(
                    "Registros e Licenças",
                    "junta.listar_licencas",
                    icon="fas fa-list-alt",
                    perm="NAV_JUNTA_LICENCAS",
                ),
                _mk_item(
                    "Consolidado Mensal",
                    "junta.estatisticas_mensais",
                    icon="fas fa-chart-column",
                    perm="NAV_JUNTA_ESTATISTICAS",
                ),
                _mk_item(
                    "Painel de Renovações",
                    "junta.painel_renovacoes",
                    icon="fas fa-sync-alt",
                    perm="NAV_JUNTA_RENOVACOES",
                ),
            ],
        )
    )

    nav.append(
        _mk_group(
            "CSM",
            icon="fas fa-id-card",
            perm="NAV_MOTORISTAS",
            rule=rule_drh_like,
            children=[
                _mk_item("Adicionar Motorista", "adicionar_motorista",
                         perm="NAV_MOTORISTAS_ADD"),
                _mk_item("Mapa Motoristas", "motoristas",
                         perm="NAV_MOTORISTAS_MAPA"),
                _mk_item("Motoristas Desclassificados",
                         "motoristas_desclassificados", perm="NAV_MOTORISTAS_DESC"),
                _mk_item("Listar CNHs", "listar_cnhs",
                         perm="NAV_MOTORISTAS_CNH"),
                _mk_item("Viaturas", "escolher_obm", perm="NAV_VIATURAS"),
            ],
        )
    )

    nav.append(
        _mk_group(
            "Pagadoria",
            icon="fas fa-dollar-sign",
            perm="NAV_PAGADORIA",
            rule=rule_drh_like,
            children=[
                _mk_item("Nova Tabela de Vencimentos",
                         "novo_vencimento", perm="NAV_PAGADORIA_TABELA"),
                _mk_item("Cálculo de Impacto", "calcular_impacto",
                         perm="NAV_PAGADORIA_IMPACTO"),
            ],
        )
    )

    nav.append(
        _mk_group(
            "Conferência de Pagadoria",
            icon="fas fa-money-check-alt",
            perm="NAV_CONFERENCIA_PAGADORIA",
            rule=rule_drh_like,
            children=[
                _mk_item(
                    "Painel",
                    "conferencia_pagadoria.painel",
                    icon="fas fa-clipboard-check",
                    perm="NAV_CONFERENCIA_PAGADORIA_PAINEL",
                ),
            ],
        )
    )

    nav.append(
        _mk_group(
            "Convocação Concurso",
            icon="fas fa-id-card",
            perm="NAV_CONVOCACAO",
            rule=rule_drh_like,
            children=[
                _mk_item("Relatório Convocação",
                         "relatorio_convocacao", perm="NAV_CONVOCACAO_REL"),
                _mk_item("Adicionar Convocado", "adicionar_convocacao",
                         perm="NAV_CONVOCACAO_ADD"),
                _mk_item("Importar Convocados", "importar_convocados",
                         perm="NAV_CONVOCACAO_IMPORT"),
                _mk_item("Controle Convocacao", "controle_convocacao",
                         perm="NAV_CONVOCACAO_CTRL"),
                _mk_item("Dashboard", "dashboard", perm="NAV_CONVOCACAO_DASH"),
            ],
        )
    )

    # Alunos Soldados
    nav.append(
        _mk_group(
            "Alunos Soldados",
            icon="fas fa-user-graduate",
            perm="NAV_ALUNOS",
            rule=(lambda: is_super or _rule_alunos_total()),
            children=[
                _mk_item("Nova Ficha", "ficha_aluno", perm="NAV_ALUNOS_NOVA"),
                _mk_item("Ver Fichas", "listar_fichas",
                         perm="NAV_ALUNOS_LISTAR"),
                _mk_item("Ver Alunos Inativos",
                         "listar_alunos_inativos", perm="NAV_ALUNOS_INATIVOS"),
                _mk_item("Ver Alunos em LTS", "listar_alunos_em_lts",
                         perm="NAV_ALUNOS_LTS"),
                _mk_item("Pelotão Rio Javari", "listar_por_pelotao",
                         perm="NAV_ALUNOS_JAVARI", endpoint_kwargs={"slug": "rio-javari"}),
                _mk_item("Pelotão Rio Juruá", "listar_por_pelotao",
                         perm="NAV_ALUNOS_JURUA", endpoint_kwargs={"slug": "rio-jurua"}),
                _mk_item("Pelotão Rio Japurá", "listar_por_pelotao",
                         perm="NAV_ALUNOS_JAPURA", endpoint_kwargs={"slug": "rio-japura"}),
                _mk_item("Pelotão Rio Purus", "listar_por_pelotao",
                         perm="NAV_ALUNOS_PURUS", endpoint_kwargs={"slug": "rio-purus"}),
            ],
        )
    )

    # Pelotões isolados (funcao 8/9/10/11) — regra antiga
    nav.append(_mk_item("📊 Pelotão Rio Javari", "listar_por_pelotao", perm="NAV_ALUNOS_JAVARI", rule=(
        lambda: is_super or _rule_funcao_in([8])), endpoint_kwargs={"slug": "rio-javari"}))
    nav.append(_mk_item("📊 Pelotão Rio Juruá", "listar_por_pelotao", perm="NAV_ALUNOS_JURUA", rule=(
        lambda: is_super or _rule_funcao_in([9])), endpoint_kwargs={"slug": "rio-jurua"}))
    nav.append(_mk_item("📊 Pelotão Rio Japurá", "listar_por_pelotao", perm="NAV_ALUNOS_JAPURA", rule=(
        lambda: is_super or _rule_funcao_in([10])), endpoint_kwargs={"slug": "rio-japura"}))
    nav.append(_mk_item("📊 Pelotão Rio Purus", "listar_por_pelotao", perm="NAV_ALUNOS_PURUS", rule=(
        lambda: is_super or _rule_funcao_in([11])), endpoint_kwargs={"slug": "rio-purus"}))

    # Utilidades (só super user no antigo)
    nav.append(
        _mk_group(
            "Utilidades",
            icon="fas fa-tools",
            perm="NAV_UTILIDADES",
            rule=(lambda: is_super or _rule_funcao_in([6])),
            children=[
                _mk_item("Usuários", "usuarios", perm="NAV_UTIL_USUARIOS"),
                _mk_item("Adicionar Usuário", "criar_conta",
                         perm="NAV_UTIL_CRIAR"),
            ],
        )
    )

    nav.append(
        _mk_group(
            "Ferramentas",
            icon="fas fa-tools",
            perm="NAV_FERRAMENTAS",
            rule=rule_drh_like,
            children=[
                _mk_item(
                    "Gerar QrCodes",
                    "gerar_qrcodes",
                    icon="fas fa-qrcode",
                    perm="NAV_FERRAMENTAS_QR",
                ),
                _mk_item(
                    "Removedor de Fundo",
                    "remove_bg.remover_fundo",
                    icon="fas fa-image",
                    perm="NAV_FERRAMENTAS_REMOVE_BG",
                ),
            ],
        )
    )

    # Férias (chefe/diretor e super)
    nav.append(
        _mk_group(
            "Férias",
            icon="fas fa-tools",
            perm="NAV_FERIAS",
            rule=(lambda: is_super or _rule_funcao_in([1, 2, 7, 12])),
            children=[_mk_item("Férias", "exibir_ferias_chefe",
                               perm="NAV_FERIAS_CHEFIA")],
        )
    )
    nav.append(
        _mk_group(
            "Férias",
            icon="fas fa-tools",
            perm="NAV_FERIAS",
            rule=(lambda: pode_ver_ferias_super() or _rule_funcao_in([6])),
            children=[_mk_item("Férias", "exibir_ferias",
                               perm="NAV_FERIAS_SUPER")],
        )
    )

    nav.append(
        _mk_item(
            "Atualização Cadastral",
            "atualizacao_cadastral.atualizar",
            icon="fas fa-address-card",
            perm="NAV_ATUALIZACAO_CADASTRAL",
            rule=(lambda: getattr(current_user, "is_authenticated", False)),
        )
    )

    nav.append(
        _mk_group(
            "Gestão Cadastral",
            icon="fas fa-folder-open",
            perm="NAV_ATUALIZACAO_CADASTRAL_PAINEL",
            rule=(lambda: getattr(current_user, "is_authenticated", False)),
            children=[
                _mk_item(
                    "Painel de Atualização",
                    "atualizacao_cadastral.painel",
                    icon="fas fa-chart-line",
                    perm="NAV_ATUALIZACAO_CADASTRAL_PAINEL",
                ),
                _mk_item(
                    "Auditoria Cadastral",
                    "atualizacao_cadastral.auditoria",
                    icon="fas fa-clipboard-list",
                    perm="NAV_ATUALIZACAO_CADASTRAL_AUDITORIA",
                ),
                _mk_item(
                    "Conferência Cadastral",
                    "atualizacao_cadastral.conferencia_lista",
                    icon="fas fa-user-check",
                    perm="NAV_ATUALIZACAO_CADASTRAL_CONFERENCIA",
                ),
            ],
        )
    )

    # Admin (se quiser encaixar no menu do super)
    nav.append(
        _mk_group(
            "Administração",
            icon="fas fa-shield-alt",
            perm="NAV_ADMIN",
            rule=(lambda: is_super),
            children=[
                _mk_item("Permissões (Usuários)",
                         "admin_permissoes.index", perm="NAV_ADMIN_PERMISSOES"),
                _mk_item("OBM Gestão (Gestoras/Subordinadas)",
                         "admin_obm_gestao.index", perm="NAV_ADMIN_OBM_GESTAO"),
                _mk_item("OBMs (listar/adicionar)",
                         "admin_obms.index", perm="NAV_ADMIN_OBMS"),
                _mk_item("E-mail (envio e teste)",
                         "admin_email", rule=(lambda: is_super)),

                # NOVO ITEM ADICIONADO AQUI:
                _mk_item("Auditoria de Exportações",
                         "auditoria_exportacoes", perm="NAV_ADMIN_AUDITORIA"),
                _mk_item("Auditoria de Acessos",
                         "auditoria_acessos", perm="NAV_ADMIN_AUDITORIA_ACESSOS"),
            ],
        )
    )

    print("DEBUG funcao_user_id:", getattr(
        current_user, "funcao_user_id", None))
    print("DEBUG session pg_id:", session.get("pg_id"))

    # Filtra por visibilidade/permissão
    visible = [n for n in nav if _is_visible(n)]
    return visible
