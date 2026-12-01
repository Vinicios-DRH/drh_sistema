
from flask import current_app
from flask_login import login_required
from flask import request, jsonify, current_app, make_response
from flask import render_template, request, jsonify, redirect, url_for, flash
from flask_login import login_required
from src import app, database
from src.forms import (FormFiltroMilitar)
from src.models import (Militar, Modalidade)
from src.decorators.control import checar_ocupacao
from datetime import datetime, date
from sqlalchemy.orm import joinedload

from src.routes.helpers import build_tabela_militares_query
from src.services.militares_listagem_service import (
    PER_PAGE,
    montar_choices_filtro_militar,
    extrair_filtros_militares,
    construir_query_militares,
    serializar_militar_linha,
)
from src.services.lts_service import listar_militares_lts
from src.services.militar_situacao_service import (
    processar_fim_de_lts,
    processar_inicio_situacoes_extras,
    mapa_doe_atual,
    parse_date_flex,
    listar_pendencias_disposicao_vencida,
    prorrogar_disposicao,
    reverter_disposicao,
    mapa_situacoes_extras_vigentes,
)
from src.services.paf_service import mapa_ferias_vigentes
from src.services.situacoes_militares_service import (
    listar_militares_agregados,
    listar_militares_a_disposicao,
    listar_licencas_especiais,
    montar_resumo_dashboard,
    gerar_planilha_situacao,
    gerar_planilha_disposicao_completa,
    COLUNAS_EXPORTACAO_SITUACAO,
    GRUPOS_COLUNAS_DISPOSICAO,
    COLUNAS_DISPOSICAO_DISPONIVEIS,
    COLUNAS_DISPOSICAO_PADRAO,
    ABAS_EXTRAS_DISPOSICAO,
    STATUS_DISPOSICAO,
)
from src.decorators.business_logic import (
    processar_militares_agregados,
    processar_militares_a_disposicao,
    processar_militares_le,
)
from src.utils.utils import registrar_log_download


@app.route("/militares", methods=["GET"])
@login_required
@checar_ocupacao(
    "DIRETOR",
    "CHEFE",
    "MAPA DA FORÇA",
    "DRH",
    "SUPER USER",
    "DIRETOR DRH",
    "ATUALIZACAO CADASTRAL",
)
def militares():
    form_filtro = FormFiltroMilitar()
    montar_choices_filtro_militar(form_filtro)

    filtros = extrair_filtros_militares(request.args)

    query = construir_query_militares(filtros)
    query = query.order_by(Militar.nome_completo.asc())

    militares_paginados = query.paginate(
        page=filtros.page, per_page=PER_PAGE, error_out=False
    )

    ferias_por_militar = mapa_ferias_vigentes([m.id for m in militares_paginados.items])
    militares_linhas = []
    for militar in militares_paginados.items:
        linha = serializar_militar_linha(militar)
        linha["ferias"] = ferias_por_militar.get(militar.id)
        militares_linhas.append(linha)

    total = militares_paginados.total

    return render_template(
        "militares.html",
        militares=militares_linhas,
        form_militar=form_filtro,
        page=filtros.page,
        has_next=militares_paginados.has_next,
        has_prev=militares_paginados.has_prev,
        next_page=militares_paginados.next_num,
        prev_page=militares_paginados.prev_num,
        pages=militares_paginados.pages,
        total=total,
        start=((filtros.page - 1) * PER_PAGE) + 1 if total else 0,
        end=min(filtros.page * PER_PAGE, total),
        has_novo_militar=("adicionar_militar" in current_app.view_functions),
    )


@app.route("/militares-inativos", methods=['GET'])
@login_required
def militares_inativos():
    try:
        page = request.args.get('page', 1, type=int)
        search = request.args.get('search', '', type=str)

        query = Militar.query.options(
            joinedload(Militar.posto_grad),
            joinedload(Militar.quadro),
            joinedload(Militar.especialidade),
            joinedload(Militar.localidade),
            joinedload(Militar.modalidade),
            joinedload(Militar.obm_funcoes)
        ).filter(Militar.modalidade.has(Modalidade.descricao.in_(['RESERVA', 'INATIVO'])))

        if search:
            query = query.filter(Militar.nome_completo.ilike(f"%{search}%"))

        militares_inativos = query.order_by(
            Militar.nome_completo.asc()).paginate(page=page, per_page=100)

        return render_template(
            'militares_inativos.html',
            militares=militares_inativos.items,
            page=page,
            has_next=militares_inativos.has_next,
            has_prev=militares_inativos.has_prev,
            next_page=militares_inativos.next_num,
            prev_page=militares_inativos.prev_num
        )

    except Exception as e:
        app.logger.error(f"Erro ao processar a requisição: {str(e)}")
        return jsonify({'error': 'Ocorreu um erro ao processar a requisição.', 'details': str(e)}), 500


@app.route("/tabela-militares", methods=["GET", "POST"])
@login_required
@checar_ocupacao(
    "DIRETOR",
    "CHEFE",
    "MAPA DA FORÇA",
    "SUPER USER",
    "DRH",
    "DIRETOR DRH",
    "ATUALIZACAO CADASTRAL",
)
def tabela_militares():
    today = date.today()

    try:
        page = request.args.get("page", 1, type=int)
        per_page = 50

        # Esta consulta já contém TODOS os filtros recebidos.
        query = build_tabela_militares_query()

        total_militares = (
            Militar.query
            .filter(Militar.inativo.is_(False))
            .count()
        )

        militares_filtrados = query.all()

        agregados_count = sum(
            1
            for militar in militares_filtrados
            if (militar.situacao or "").strip().upper() == "AGREGADO"
        )

        adisposicao_count = sum(
            1
            for militar in militares_filtrados
            if militar.modalidade_id == 3  # À DISPOSIÇÃO (SIGA)
        )

        militares_paginados = (
            query
            .order_by(Militar.nome_completo.asc())
            .paginate(
                page=page,
                per_page=per_page,
                error_out=False,
            )
        )

        militares_filtrados_data = []
        doe_por_militar = mapa_doe_atual([militar.id for militar in militares_paginados.items])
        ferias_por_militar = mapa_ferias_vigentes([militar.id for militar in militares_paginados.items])

        for militar in militares_paginados.items:
            obm_funcoes_ativas = sorted(
                [
                    vinculo
                    for vinculo in militar.obm_funcoes
                    if vinculo.data_fim is None
                ],
                # data_criacao é DateTime; use datetime.min, não date.min.
                key=lambda vinculo: vinculo.data_criacao or datetime.min,
                reverse=True,
            )

            obms = [
                vinculo.obm.sigla
                if vinculo.obm
                else "OBM não encontrada"
                for vinculo in obm_funcoes_ativas
            ]

            funcoes = [
                vinculo.funcao.ocupacao
                if vinculo.funcao
                else "Função não encontrada"
                for vinculo in obm_funcoes_ativas
            ]

            destino_txt = (
                militar.destino.local
                if militar.destino and militar.destino.local
                else "N/A"
            )

            inclusao_fmt = (
                militar.inclusao.strftime("%d/%m/%Y")
                if militar.inclusao
                else "N/A"
            )

            situacao_exibe = (militar.situacao or "").strip().upper()

            if not situacao_exibe:
                situacao_exibe = "N/A"

            # Modalidade permanece uma informação separada da situação.
            modalidade_exibe = (
                militar.modalidade.descricao
                if militar.modalidade and militar.modalidade.descricao
                else "N/A"
            )

            sexo_raw = (militar.sexo or "").strip().lower()
            sexo_exibe = (
                "Masculino"
                if sexo_raw.startswith("m")
                else "Feminino"
                if sexo_raw.startswith("f")
                else (militar.sexo or "N/A")
            )

            militares_filtrados_data.append({
                "id": militar.id,
                "nome_completo": militar.nome_completo or "N/A",
                "nome_guerra": militar.nome_guerra or "N/A",
                "sexo": sexo_exibe,
                "raca": militar.raca or "N/A",
                "cpf": militar.cpf or "N/A",
                "rg": militar.rg or "N/A",
                "matricula": militar.matricula or "N/A",
                "posto_grad": (
                    militar.posto_grad.sigla
                    if militar.posto_grad
                    else "N/A"
                ),
                "quadro": (
                    militar.quadro.quadro
                    if militar.quadro
                    else "N/A"
                ),
                "especialidade": (
                    militar.especialidade.ocupacao
                    if militar.especialidade
                    else "N/A"
                ),
                "localidade": (
                    militar.localidade.sigla
                    if militar.localidade
                    else "N/A"
                ),
                "situacao": situacao_exibe,
                "modalidade": modalidade_exibe,
                "destino": destino_txt,
                "doe": doe_por_militar.get(militar.id) or "N/A",
                "ferias": ferias_por_militar.get(militar.id),
                "inclusao": inclusao_fmt,
                "obms": obms,
                "funcoes": funcoes,
                "data_nascimento": (
                    militar.data_nascimento.strftime("%d/%m/%Y")
                    if militar.data_nascimento
                    else "N/A"
                ),
                "graduacao": militar.graduacao or "N/A",
                "grau_instrucao": militar.grau_instrucao or "N/A",
                "pos_graduacao": militar.pos_graduacao or "N/A",
                "mestrado": militar.mestrado or "N/A",
                "doutorado": militar.doutorado or "N/A",
            })

        return render_template(
            "relacao_militares.html",
            militares=militares_filtrados_data,
            total_militares=total_militares,
            militares_filtrados_count=militares_paginados.total,
            agregados_count=agregados_count,
            adisposicao_count=adisposicao_count,
            page=page,
            total_pages=militares_paginados.pages,
            has_next=militares_paginados.has_next,
            has_prev=militares_paginados.has_prev,
            per_page=per_page,
        )

    except Exception as exc:
        app.logger.exception("Erro ao processar /tabela-militares")
        return jsonify({
            "error": "Ocorreu um erro ao processar a requisição.",
            "details": str(exc),
        }), 500


@app.route("/militares-a-disposicao")
@login_required
@checar_ocupacao('DIRETOR', 'CHEFE', 'MAPA DA FORÇA', 'DRH', 'SUPER USER', 'DIRETOR DRH')
def militares_a_disposicao():
    # Recalcula o status a partir de hoje antes de listar, pra tela nunca
    # mostrar dado desatualizado.
    processar_militares_a_disposicao()
    processar_inicio_situacoes_extras()
    database.session.commit()

    militares = listar_militares_a_disposicao()
    resumo = montar_resumo_dashboard(militares, campo_fim="fim_periodo_disposicao")
    pendencias = listar_pendencias_disposicao_vencida()

    ids_militares = [m.militar_id for m in militares]
    situacoes_extras_por_militar = mapa_situacoes_extras_vigentes(ids_militares)
    ferias_por_militar = mapa_ferias_vigentes(ids_militares)

    return render_template(
        'militares_a_disposicao.html', militares=militares, resumo=resumo, pendencias=pendencias,
        situacoes_extras_por_militar=situacoes_extras_por_militar, ferias_por_militar=ferias_por_militar,
        # modal "Personalizar planilha"
        grupos_colunas=GRUPOS_COLUNAS_DISPOSICAO, colunas_padrao=COLUNAS_DISPOSICAO_PADRAO,
        abas_extras=ABAS_EXTRAS_DISPOSICAO, status_disposicao=STATUS_DISPOSICAO,
        destinos_disposicao=sorted({m.destino.local for m in militares if m.destino and m.destino.local}))


@app.route("/militares-agregados")
@login_required
@checar_ocupacao('DIRETOR', 'CHEFE', 'MAPA DA FORÇA', 'DRH', 'SUPER USER', 'DIRETOR DRH')
def militares_agregados():
    processar_militares_agregados()
    processar_inicio_situacoes_extras()
    database.session.commit()

    militares = listar_militares_agregados()
    pendencias = [p for p in listar_pendencias_disposicao_vencida() if p["dual"]]
    resumo = montar_resumo_dashboard(
        militares, campo_fim="fim_periodo_agregacao", status_vencido="Término de Agregação")

    ids_militares = [m.militar_id for m in militares]
    situacoes_extras_por_militar = mapa_situacoes_extras_vigentes(ids_militares)
    ferias_por_militar = mapa_ferias_vigentes(ids_militares)

    return render_template(
        'militares_agregados.html', militares=militares, resumo=resumo, pendencias=pendencias,
        situacoes_extras_por_militar=situacoes_extras_por_militar, ferias_por_militar=ferias_por_militar)


@app.route("/situacao-funcional/<int:militar_id>/prorrogar-disposicao", methods=["POST"])
@login_required
@checar_ocupacao('DIRETOR', 'CHEFE', 'MAPA DA FORÇA', 'DRH', 'SUPER USER', 'DIRETOR DRH')
def prorrogar_disposicao_route(militar_id):
    militar = Militar.query.get_or_404(militar_id)
    proxima_pagina = request.form.get("proxima_pagina") or url_for('militares_a_disposicao')

    novo_inicio = parse_date_flex(request.form.get("inicio_periodo"))
    novo_fim = parse_date_flex(request.form.get("fim_periodo"))
    publicacao_texto = (request.form.get("publicacao") or "").strip()
    doe_texto = request.form.get("doe")

    if not novo_inicio or not novo_fim:
        flash("Informe as datas de início e término da prorrogação.", "danger")
        return redirect(proxima_pagina)
    if novo_fim < novo_inicio:
        flash("A data de término não pode ser anterior à data de início.", "danger")
        return redirect(proxima_pagina)
    if not publicacao_texto:
        flash("Informe a publicação (BG) da prorrogação.", "danger")
        return redirect(proxima_pagina)

    prorrogar_disposicao(militar, novo_inicio, novo_fim, publicacao_texto, doe_texto)
    database.session.commit()
    flash(
        f"Disposição de {militar.nome_completo} prorrogada até {novo_fim.strftime('%d/%m/%Y')}.",
        "success",
    )
    return redirect(proxima_pagina)


@app.route("/situacao-funcional/<int:militar_id>/reverter-disposicao", methods=["POST"])
@login_required
@checar_ocupacao('DIRETOR', 'CHEFE', 'MAPA DA FORÇA', 'DRH', 'SUPER USER', 'DIRETOR DRH')
def reverter_disposicao_route(militar_id):
    militar = Militar.query.get_or_404(militar_id)
    proxima_pagina = request.form.get("proxima_pagina") or url_for('militares_a_disposicao')

    data_reversao = parse_date_flex(request.form.get("data_reversao")) or date.today()
    publicacao_texto = (request.form.get("publicacao") or "").strip()
    doe_texto = request.form.get("doe")

    if not publicacao_texto:
        flash("Informe a publicação (BG) da reversão/cessação.", "danger")
        return redirect(proxima_pagina)

    reverter_disposicao(militar, data_reversao, publicacao_texto, doe_texto)
    database.session.commit()
    flash(f"Situação de {militar.nome_completo} revertida para PRONTO.", "success")
    return redirect(proxima_pagina)


@app.route("/exportar-militares-a-disposicao", methods=["GET", "POST"])
@login_required
@checar_ocupacao('DIRETOR', 'CHEFE', 'MAPA DA FORÇA', 'DRH', 'SUPER USER', 'DIRETOR DRH')
def exportar_militares_a_disposicao():
    # POST = modal "Personalizar planilha" (colunas, abas e filtros escolhidos);
    # GET = link direto, com a seleção padrão.
    if request.method == "POST":
        colunas = [c for c in request.form.getlist("colunas") if c in COLUNAS_DISPOSICAO_DISPONIVEIS]
        if not colunas:
            flash("Selecione ao menos uma coluna para gerar a planilha.", "warning")
            return redirect(url_for("militares_a_disposicao"))
        abas = [a for a in request.form.getlist("abas") if a in ABAS_EXTRAS_DISPOSICAO]
        status_sel = set(request.form.getlist("status")) or set(STATUS_DISPOSICAO)
        destino_sel = (request.form.get("destino") or "").strip()
    else:
        colunas, abas = COLUNAS_DISPOSICAO_PADRAO, ABAS_EXTRAS_DISPOSICAO
        status_sel, destino_sel = set(STATUS_DISPOSICAO), ""

    # mesmo recálculo da tela, pra planilha bater com o que está sendo visto
    processar_militares_a_disposicao()
    processar_inicio_situacoes_extras()
    database.session.commit()

    militares = listar_militares_a_disposicao()
    militares = [
        m for m in militares
        if (m.status if m.status in STATUS_DISPOSICAO else "Inativo") in status_sel
        and (not destino_sel or (m.destino.local if m.destino else "") == destino_sel)
    ]
    ids_militares = [m.militar_id for m in militares]
    output = gerar_planilha_disposicao_completa(
        militares,
        pendencias=listar_pendencias_disposicao_vencida(),
        situacoes_extras_por_militar=mapa_situacoes_extras_vigentes(ids_militares),
        ferias_por_militar=mapa_ferias_vigentes(ids_militares),
        colunas=colunas,
        abas_extras=abas,
    )

    registrar_log_download(
        nome_relatorio="Militares a Disposição",
        colunas_lista=list(colunas),
        filtros_dict={
            "status": sorted(status_sel),
            "destino": destino_sel or "Todos",
            "abas_extras": abas or "nenhuma",
            "registros": len(militares),
        },
    )

    nome = f"militares_a_disposicao_{date.today().strftime('%Y-%m-%d')}.xlsx"
    response = make_response(output.read())
    response.headers["Content-Disposition"] = f"attachment; filename={nome}"
    response.headers["Content-Type"] = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    return response


@app.route("/exportar-militares-agregados")
@login_required
@checar_ocupacao('DIRETOR', 'CHEFE', 'MAPA DA FORÇA', 'DRH', 'SUPER USER', 'DIRETOR DRH')
def exportar_militares_agregados():
    militares = listar_militares_agregados()
    output = gerar_planilha_situacao(
        "Militares Agregados", militares, campo_fim="fim_periodo_agregacao", status_vencido="Término de Agregação")

    registrar_log_download(
        nome_relatorio="Militares Agregados",
        colunas_lista=COLUNAS_EXPORTACAO_SITUACAO,
        filtros_dict="Nenhum filtro aplicado — um registro por militar (o mais recente)",
    )

    response = make_response(output.read())
    response.headers["Content-Disposition"] = "attachment; filename=militares_agregados.xlsx"
    response.headers["Content-Type"] = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    return response


@app.route("/licenca-especial")
@login_required
@checar_ocupacao('DIRETOR', 'CHEFE', 'MAPA DA FORÇA', 'DRH', 'SUPER USER', 'DIRETOR DRH')
def licenca_especial():
    processar_militares_le()
    processar_inicio_situacoes_extras()
    database.session.commit()

    militares_le = listar_licencas_especiais()
    return render_template('licenca_especial.html', militares_le=militares_le)


@app.route("/licenca-para-tratamento-de-saude")
@login_required
@checar_ocupacao('DIRETOR', 'CHEFE', 'MAPA DA FORÇA', 'DRH', 'SUPER USER', 'DIRETOR DRH')
def lts():
    # Recalcula o status de todas as LTS a partir de hoje (e devolve pra
    # PRONTO quem já terminou a licença) antes de listar, pra tela nunca
    # mostrar dado desatualizado.
    processar_fim_de_lts()
    processar_inicio_situacoes_extras()
    database.session.commit()

    militares_lts = listar_militares_lts()

    return render_template('licenca_para_tratamento_de_saude.html', militares_lts=militares_lts)
