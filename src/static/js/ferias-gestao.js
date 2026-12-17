/* SIGDP — Gestão de Férias (PAF) · /ferias
 *
 * Lista paginada no servidor (/ferias/api/lista), indicadores do exercício,
 * filtros combinados e painel lateral de edição. O salvamento continua em
 * /pafs/update, com as mesmas validações do backend; as validações daqui só
 * antecipam a mensagem para o operador.
 */
(function () {
    "use strict";

    const cfgEl = document.getElementById("gfConfig");
    if (!cfgEl) return;
    const CFG = JSON.parse(cfgEl.textContent);

    const $ = (sel, root) => (root || document).querySelector(sel);
    const $$ = (sel, root) => Array.from((root || document).querySelectorAll(sel));

    const SITUACAO = {
        completo: "Completo",
        parcial: "Parcial",
        sem_paf: "Sem PAF",
        inconsistente: "Inconsistente",
    };
    const VINCULO = { ativos: "Somente ativos", inativos: "Somente inativos", todos: "Ativos e inativos" };
    const FILTROS = ["q", "posto", "quadro", "obm", "inicio", "mes", "situacao", "vinculo"];
    const PADRAO = {
        ano: String(CFG.anoVigente),
        q: "", posto: "", quadro: "", obm: "", inicio: "", mes: "", situacao: "", vinculo: "ativos",
        ordem: "posto", dir: "asc", pagina: "1", por_pagina: String(CFG.porPaginaPadrao),
    };

    // ------------------------------------------------------------------
    // utilidades
    // ------------------------------------------------------------------
    const esc = (v) => String(v == null ? "" : v)
        .replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;")
        .replace(/"/g, "&quot;").replace(/'/g, "&#39;");

    const pad2 = (n) => String(n).padStart(2, "0");
    const nf = new Intl.NumberFormat("pt-BR");
    const pf = new Intl.NumberFormat("pt-BR", { maximumFractionDigits: 1 });

    function parseISO(s) {
        const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(s || "");
        return m ? new Date(+m[1], +m[2] - 1, +m[3]) : null;
    }
    const toISO = (d) => `${d.getFullYear()}-${pad2(d.getMonth() + 1)}-${pad2(d.getDate())}`;
    const fmtBR = (d) => d ? `${pad2(d.getDate())}/${pad2(d.getMonth() + 1)}/${d.getFullYear()}` : "";
    const fmtCurto = (d) => d ? `${pad2(d.getDate())}/${pad2(d.getMonth() + 1)}` : "";
    const addDias = (d, n) => new Date(d.getFullYear(), d.getMonth(), d.getDate() + n);

    function calcFim(inicioISO, dias) {
        const ini = parseISO(inicioISO);
        const n = parseInt(dias || 0, 10);
        return ini && n ? addDias(ini, n - 1) : null;
    }

    function debounce(fn, ms) {
        let t;
        return function () {
            clearTimeout(t);
            const args = arguments;
            t = setTimeout(() => fn.apply(this, args), ms);
        };
    }

    // ------------------------------------------------------------------
    // estado (espelhado na URL para preservar o contexto)
    // ------------------------------------------------------------------
    const state = Object.assign({}, PADRAO);
    (function lerURL() {
        const p = new URLSearchParams(location.search);
        Object.keys(PADRAO).forEach((k) => { if (p.has(k)) state[k] = p.get(k); });
        if (!CFG.anos.map(String).includes(state.ano)) state.ano = PADRAO.ano;
    })();

    function escreverURL() {
        const p = new URLSearchParams();
        Object.keys(PADRAO).forEach((k) => { if (state[k] && state[k] !== PADRAO[k]) p.set(k, state[k]); });
        const qs = p.toString();
        history.replaceState(null, "", location.pathname + (qs ? "?" + qs : ""));
    }

    // ------------------------------------------------------------------
    // elementos
    // ------------------------------------------------------------------
    const el = {
        ano: $("#gfAno"),
        anoLabel: $("#gfAnoLabel"),
        excel: $("#gfBtnExcel"),
        kpis: $("#gfKpis"),
        panel: $("#gfPanel"),
        busca: $("#gfBusca"),
        buscaLimpar: $("#gfBuscaLimpar"),
        limpar: $("#gfLimpar"),
        chips: $("#gfChips"),
        contagem: $("#gfContagem"),
        porPagina: $("#gfPorPagina"),
        tabela: $("#gfTabela"),
        corpo: $("#gfCorpo"),
        wrap: $("#gfTableWrap"),
        pagInfo: $("#gfPagInfo"),
        paginas: $("#gfPaginas"),
        filtrosToggle: $("#gfFiltrosToggle"),
        filtroGrupo: $("#gfFiltroGrupo"),
        filtrosQtd: $("#gfFiltrosQtd"),
        toasts: $("#gfToasts"),
    };
    const selects = {
        posto: $("#gfPosto"), quadro: $("#gfQuadro"), obm: $("#gfObm"), inicio: $("#gfInicio"), mes: $("#gfMes"),
        situacao: $("#gfSituacao"), vinculo: $("#gfVinculo"),
    };

    let dados = { itens: [], indicadores: null, pagina: 1, paginas: 1, total_filtrado: 0 };
    let controlador = null;
    let ultimoFoco = null;

    // ------------------------------------------------------------------
    // toasts e tooltips
    // ------------------------------------------------------------------
    function toast(msg, tipo) {
        const t = document.createElement("div");
        t.className = `gf-toast gf-toast--${tipo || "info"}`;
        t.setAttribute("role", tipo === "error" ? "alert" : "status");
        const icone = tipo === "success" ? "bi-check-circle-fill" : tipo === "error" ? "bi-x-circle-fill" : "bi-info-circle-fill";
        t.innerHTML = `<i class="bi ${icone}" aria-hidden="true"></i><div>${esc(msg)}</div>` +
            `<button type="button" aria-label="Fechar aviso"><i class="bi bi-x-lg" aria-hidden="true"></i></button>`;
        t.querySelector("button").addEventListener("click", () => t.remove());
        el.toasts.appendChild(t);
        setTimeout(() => t.remove(), tipo === "error" ? 9000 : 4500);
    }

    const tip = document.createElement("div");
    tip.className = "gf-tooltip";
    tip.setAttribute("role", "tooltip");
    tip.id = "gfTooltip";
    document.body.appendChild(tip);
    let tipAlvo = null;

    function mostrarTip(alvo) {
        const texto = alvo.getAttribute("data-tip");
        if (!texto) return;
        tipAlvo = alvo;
        tip.textContent = texto;
        tip.classList.add("is-visible");
        const r = alvo.getBoundingClientRect();
        const tr = tip.getBoundingClientRect();
        let top = r.top - tr.height - 6;
        if (top < 4) top = r.bottom + 6;
        let left = r.left + r.width / 2 - tr.width / 2;
        left = Math.max(4, Math.min(left, window.innerWidth - tr.width - 4));
        tip.style.top = `${top}px`;
        tip.style.left = `${left}px`;
    }
    function esconderTip() {
        tipAlvo = null;
        tip.classList.remove("is-visible");
    }
    document.addEventListener("mouseover", (e) => {
        const a = e.target.closest("[data-tip]");
        if (a && a !== tipAlvo) mostrarTip(a);
        else if (!a && tipAlvo) esconderTip();
    });
    document.addEventListener("focusin", (e) => {
        const a = e.target.closest && e.target.closest("[data-tip]");
        if (a) mostrarTip(a); else esconderTip();
    });
    document.addEventListener("scroll", esconderTip, true);
    document.addEventListener("keydown", (e) => { if (e.key === "Escape") esconderTip(); });

    // ------------------------------------------------------------------
    // carregamento da lista
    // ------------------------------------------------------------------
    function parametros() {
        const p = new URLSearchParams();
        Object.keys(PADRAO).forEach((k) => { if (state[k] !== "") p.set(k, state[k]); });
        return p;
    }

    function linhasEsqueleto() {
        const n = Math.min(parseInt(state.por_pagina, 10) || 25, 10);
        let html = "";
        for (let i = 0; i < n; i++) {
            html += `<tr class="gf-skel-row" aria-hidden="true">
                <td class="col-militar"><span class="gf-skel" style="width:70%"></span><span class="gf-skel" style="width:35%"></span></td>
                <td><span class="gf-skel" style="width:70%"></span></td><td><span class="gf-skel" style="width:50%"></span></td>
                <td><span class="gf-skel" style="width:70%"></span></td>
                <td><span class="gf-skel" style="width:50%"></span><span class="gf-skel" style="width:80%"></span></td>
                <td><span class="gf-skel" style="width:50%"></span><span class="gf-skel" style="width:80%"></span></td>
                <td><span class="gf-skel" style="width:40%"></span></td>
                <td><span class="gf-skel" style="width:70%"></span></td><td><span class="gf-skel" style="width:60%"></span></td><td></td></tr>`;
        }
        return html;
    }

    async function carregar(opts) {
        opts = opts || {};
        escreverURL();
        if (controlador) controlador.abort();
        controlador = new AbortController();
        const meu = controlador;

        el.panel.classList.add("is-loading");
        el.tabela.setAttribute("aria-busy", "true");
        if (!dados.itens.length && !opts.silencioso) el.corpo.innerHTML = linhasEsqueleto();

        try {
            const resp = await fetch(`${CFG.urls.lista}?${parametros()}`, {
                signal: meu.signal,
                headers: { "Accept": "application/json" },
                credentials: "same-origin",
            });
            let json = null;
            try { json = await resp.json(); } catch (_) { json = null; }
            if (!resp.ok || !json) {
                throw new Error((json && (json.error || json.message)) ||
                    (resp.status === 403 ? "Sem permissão para consultar o PAF." :
                        resp.redirected ? "Sua sessão expirou. Entre novamente." : "Não foi possível carregar a lista."));
            }
            if (meu !== controlador) return;
            dados = json;
            state.pagina = String(json.pagina);
            renderIndicadores();
            renderLinhas(opts.destacar);
            renderPaginacao();
            renderContagem();
            escreverURL();
        } catch (err) {
            if (err.name === "AbortError") return;
            renderErro(err.message);
        } finally {
            if (meu === controlador) {
                el.panel.classList.remove("is-loading");
                el.tabela.setAttribute("aria-busy", "false");
                el.kpis.classList.remove("is-loading");
            }
        }
    }

    // ------------------------------------------------------------------
    // renderização
    // ------------------------------------------------------------------
    function renderIndicadores() {
        const ind = dados.indicadores;
        if (!ind) return;
        const total = ind.total || 0;
        $$("[data-kpi]", el.kpis).forEach((n) => {
            const k = n.getAttribute("data-kpi");
            if (k === "percentual") n.textContent = `${pf.format(ind.percentual_preenchimento)}%`;
            else if (k === "percentual_sub") n.textContent = `${pf.format(ind.percentual_completo)}% completos · ${nf.format(total - ind.sem_paf)} com algum período`;
            else if (k in ind) n.textContent = nf.format(ind[k]);
        });
        $$("[data-kpi-pct]", el.kpis).forEach((n) => {
            const k = n.getAttribute("data-kpi-pct");
            n.textContent = total ? `${pf.format(100 * ind[k] / total)}% do total` : "—";
        });
        $$("[data-bar]", el.kpis).forEach((n) => {
            const k = n.getAttribute("data-bar");
            n.style.width = total ? `${100 * ind[k] / total}%` : "0";
        });
        $$(".gf-kpi[data-situacao]", el.kpis).forEach((b) => {
            b.setAttribute("aria-pressed", b.getAttribute("data-situacao") === state.situacao ? "true" : "false");
        });
    }

    function celulaPeriodo(p) {
        if (p.estado === "vazio") {
            return `<span class="gf-per-empty" aria-label="Não utilizado">—</span>`;
        }
        const ini = parseISO(p.inicio);
        const fim = parseISO(p.fim) || calcFim(p.inicio, p.dias);
        const cls = p.estado === "inconsistente" ? " gf-per--inconsistente" : "";
        const dias = p.dias ? `${p.dias} dias` : "Sem dias";
        const faixa = ini ? `${fmtCurto(ini)} — ${fim ? fmtCurto(fim) : "?"}` : "Sem data de início";
        const completo = ini ? `${p.numero}º período: ${dias}, de ${fmtBR(ini)} a ${fmtBR(fim)}` : `${p.numero}º período: ${dias}`;
        const dica = p.aviso ? `${completo}. ${p.aviso}` : completo;
        const alerta = p.aviso ? ` <i class="bi bi-exclamation-triangle-fill" aria-hidden="true"></i>` : "";
        return `<div class="gf-per${cls}" data-tip="${esc(dica)}" tabindex="-1">
            <b>${esc(dias)}${alerta}</b><span>${esc(faixa)}</span>
            <span class="visually-hidden">${esc(dica)}</span></div>`;
    }

    function badgeSituacao(sit) {
        return `<span class="gf-badge gf-badge--${esc(sit)}"><span class="gf-dot gf-dot--${esc(sit)}"></span>${esc(SITUACAO[sit] || sit)}</span>`;
    }

    function renderLinhas(destacarId) {
        const itens = dados.itens || [];
        if (!itens.length) {
            const comFiltro = filtrosAtivos().length > 0;
            el.corpo.innerHTML = `<tr class="gf-state"><td colspan="10">
                <i class="bi ${comFiltro ? "bi-funnel" : "bi-people"} gf-state-icon" aria-hidden="true"></i>
                <span class="gf-state-title">${comFiltro ? "Nenhum militar encontrado com esses filtros" : "Nenhum militar para exibir"}</span>
                ${comFiltro ? `<span>Revise a pesquisa ou <button type="button" class="gf-btn gf-btn--sm gf-btn--ghost d-inline-flex" data-acao="limpar">limpe os filtros</button>.</span>` : ""}
            </td></tr>`;
            return;
        }
        const ano = state.ano;
        el.corpo.innerHTML = itens.map((it, idx) => {
            const posto = it.posto || "Civil";
            const tags = [];
            if (it.direito_dias === 40) tags.push(`<span class="gf-tag gf-tag--info" data-tip="Direito a 40 dias de férias (raio-X): 20 + 20">40 dias</span>`);
            if (it.excecao_virada_ano) tags.push(`<span class="gf-tag gf-tag--warning" data-tip="Exceção de virada de ano habilitada para ${esc(ano)}">Virada de ano</span>`);
            if (it.inativo) tags.push(`<span class="gf-tag">Inativo</span>`);
            const alt = it.alterado_em
                ? `<span class="gf-alt" tabindex="0" data-tip="${esc(`Alterado por ${it.alterado_por || "—"} em ${it.alterado_em}`)}">${esc(it.alterado_em.slice(0, 10))}</span>
                   <span class="visually-hidden">por ${esc(it.alterado_por || "—")} às ${esc(it.alterado_em.slice(11))}</span>`
                : `<span class="gf-muted">—</span>`;
            const sub = it.situacao === "sem_paf" ? "" :
                `<span class="gf-sit-sub">${it.total_dias} de ${it.direito_dias} dias</span>`;
            const acao = CFG.podeEditar ? "Editar" : "Ver";
            return `<tr tabindex="0" data-idx="${idx}" data-id="${it.id}" class="${String(it.id) === String(destacarId) ? "is-updated" : ""}"
                        aria-label="${esc(`${posto} ${it.nome}, situação ${SITUACAO[it.situacao] || ""}. Enter para ${acao.toLowerCase()}.`)}">
                <td class="col-militar" data-label="Militar">
                    <span class="gf-name">${esc(it.nome)}</span>
                    <span class="gf-rank"><span>${esc(posto)}</span>${it.obm ? `<span class="gf-obm">${esc(it.obm)}</span>` : ""}${tags.join("")}</span>
                </td>
                <td class="col-mat gf-num" data-label="Matrícula">${esc(it.matricula) || `<span class="gf-muted">—</span>`}</td>
                <td class="col-quadro" data-label="Quadro">${esc(it.quadro) || `<span class="gf-muted">—</span>`}</td>
                <td class="col-mes" data-label="Mês usufruto">${esc(it.mes_usufruto) || `<span class="gf-muted">—</span>`}</td>
                <td class="col-per" data-label="1º período">${celulaPeriodo(it.periodos[0])}</td>
                <td class="col-per" data-label="2º período">${celulaPeriodo(it.periodos[1])}</td>
                <td class="col-per" data-label="3º período">${celulaPeriodo(it.periodos[2])}</td>
                <td class="col-sit" data-label="Situação">${badgeSituacao(it.situacao)}${sub}</td>
                <td class="col-alt" data-label="Alterado em">${alt}</td>
                <td class="col-acoes">
                    <button type="button" class="gf-btn gf-btn--ghost gf-btn--icon" data-acao="editar" tabindex="-1"
                            aria-label="${acao} férias de ${esc(it.nome)}" data-tip="${acao} férias">
                        <i class="bi ${CFG.podeEditar ? "bi-pencil-square" : "bi-eye"}" aria-hidden="true"></i>
                    </button>
                </td>
            </tr>`;
        }).join("");
        if (drawer.idx != null && drawer.aberto) marcarLinhaAtiva(drawer.item && drawer.item.id);
    }

    function renderErro(msg) {
        el.corpo.innerHTML = `<tr class="gf-state gf-state--error"><td colspan="10">
            <i class="bi bi-exclamation-octagon gf-state-icon" aria-hidden="true"></i>
            <span class="gf-state-title">${esc(msg)}</span>
            <button type="button" class="gf-btn gf-btn--sm mt-2" data-acao="recarregar"><i class="bi bi-arrow-clockwise" aria-hidden="true"></i> Tentar novamente</button>
        </td></tr>`;
        el.contagem.textContent = "Erro ao carregar";
        el.paginas.innerHTML = "";
        el.pagInfo.textContent = "";
    }

    function renderContagem() {
        const t = dados.total_filtrado || 0;
        el.contagem.innerHTML = `<strong class="gf-num">${nf.format(t)}</strong> ${t === 1 ? "militar encontrado" : "militares encontrados"}`;
    }

    function renderPaginacao() {
        const pg = dados.pagina, total = dados.paginas, pp = dados.por_pagina, tf = dados.total_filtrado;
        const de = tf ? (pg - 1) * pp + 1 : 0;
        const ate = Math.min(pg * pp, tf);
        el.pagInfo.textContent = tf ? `Exibindo ${nf.format(de)}–${nf.format(ate)} de ${nf.format(tf)}` : "";

        if (total <= 1) { el.paginas.innerHTML = ""; return; }
        const nums = new Set([1, total, pg - 1, pg, pg + 1]);
        if (pg <= 3) [2, 3, 4].forEach((n) => nums.add(n));
        if (pg >= total - 2) [total - 1, total - 2, total - 3].forEach((n) => nums.add(n));
        const lista = [...nums].filter((n) => n >= 1 && n <= total).sort((a, b) => a - b);

        let html = `<li><button type="button" class="gf-page" data-pagina="${pg - 1}" ${pg <= 1 ? "disabled" : ""} aria-label="Página anterior"><i class="bi bi-chevron-left" aria-hidden="true"></i></button></li>`;
        let anterior = 0;
        lista.forEach((n) => {
            if (n - anterior > 1) html += `<li><span class="gf-page gf-page--gap" aria-hidden="true">…</span></li>`;
            html += `<li><button type="button" class="gf-page" data-pagina="${n}" ${n === pg ? 'aria-current="page"' : ""} aria-label="Página ${n}">${n}</button></li>`;
            anterior = n;
        });
        html += `<li><button type="button" class="gf-page" data-pagina="${pg + 1}" ${pg >= total ? "disabled" : ""} aria-label="Próxima página"><i class="bi bi-chevron-right" aria-hidden="true"></i></button></li>`;
        el.paginas.innerHTML = html;
    }

    function rotuloFiltro(k) {
        const v = state[k];
        if (k === "q") return ["Pesquisa", `“${v}”`];
        if (k === "vinculo") return ["Vínculo", VINCULO[v] || v];
        if (k === "situacao") return ["Situação", SITUACAO[v] || v];
        const sel = selects[k];
        const opt = sel && sel.querySelector(`option[value="${CSS.escape(v)}"]`);
        return [sel ? sel.getAttribute("data-rotulo") : k, opt ? opt.textContent : v];
    }

    function filtrosAtivos() {
        return FILTROS.filter((k) => state[k] !== "" && state[k] !== PADRAO[k]);
    }

    function renderFiltros() {
        el.busca.value = state.q;
        el.buscaLimpar.hidden = !state.q;
        Object.entries(selects).forEach(([k, s]) => {
            s.value = state[k];
            s.classList.toggle("is-active", state[k] !== "" && state[k] !== PADRAO[k]);
        });
        el.porPagina.value = state.por_pagina;
        el.ano.value = state.ano;
        el.anoLabel.textContent = state.ano;
        const base = el.excel.getAttribute("data-base");
        el.excel.href = `${base}?ano=${encodeURIComponent(state.ano)}`;

        const ativos = filtrosAtivos();
        el.limpar.hidden = !ativos.length;
        el.filtrosQtd.textContent = ativos.filter((k) => k !== "q").length ? `(${ativos.filter((k) => k !== "q").length})` : "";
        el.chips.innerHTML = ativos.map((k) => {
            const [r, v] = rotuloFiltro(k);
            return `<span class="gf-chip"><b>${esc(r)}:</b> ${esc(v)}
                <button type="button" data-remover="${k}" aria-label="Remover filtro ${esc(r)}"><i class="bi bi-x" aria-hidden="true"></i></button></span>`;
        }).join("");

        $$(".gf-sort").forEach((b) => {
            const ativo = b.getAttribute("data-ordem") === state.ordem;
            b.setAttribute("aria-sort-active", ativo ? "true" : "false");
            const th = b.closest("th");
            th.setAttribute("aria-sort", ativo ? (state.dir === "desc" ? "descending" : "ascending") : "none");
            const i = b.querySelector("i");
            i.className = "bi " + (ativo ? (state.dir === "desc" ? "bi-sort-down" : "bi-sort-up") : "bi-arrow-down-up");
        });
    }

    function aplicar(mudancas, opts) {
        Object.assign(state, mudancas);
        if (!("pagina" in mudancas)) state.pagina = "1";
        renderFiltros();
        return carregar(opts);
    }

    // ------------------------------------------------------------------
    // eventos da lista
    // ------------------------------------------------------------------
    const buscar = debounce(() => aplicar({ q: el.busca.value.trim() }), 300);
    el.busca.addEventListener("input", () => { el.buscaLimpar.hidden = !el.busca.value; buscar(); });
    el.busca.addEventListener("keydown", (e) => {
        if (e.key === "Enter") { e.preventDefault(); aplicar({ q: el.busca.value.trim() }); }
        if (e.key === "ArrowDown") { const tr = $("tr[data-idx]", el.corpo); if (tr) { e.preventDefault(); tr.focus(); } }
    });
    el.buscaLimpar.addEventListener("click", () => { el.busca.value = ""; aplicar({ q: "" }); el.busca.focus(); });

    Object.entries(selects).forEach(([k, s]) => s.addEventListener("change", () => aplicar({ [k]: s.value })));
    el.porPagina.addEventListener("change", () => aplicar({ por_pagina: el.porPagina.value }));

    el.ano.addEventListener("change", () => {
        const novo = el.ano.value;
        pedirDescarte(() => { fecharDrawer(true); aplicar({ ano: novo }); }, () => { el.ano.value = state.ano; });
    });

    el.limpar.addEventListener("click", limparFiltros);
    function limparFiltros() {
        const m = {};
        FILTROS.forEach((k) => { m[k] = PADRAO[k]; });
        aplicar(m);
    }

    el.chips.addEventListener("click", (e) => {
        const b = e.target.closest("[data-remover]");
        if (!b) return;
        const k = b.getAttribute("data-remover");
        aplicar({ [k]: PADRAO[k] });
    });

    el.kpis.addEventListener("click", (e) => {
        const b = e.target.closest(".gf-kpi[data-situacao]");
        if (!b) return;
        const s = b.getAttribute("data-situacao");
        aplicar({ situacao: state.situacao === s ? "" : s });
    });

    $$(".gf-sort").forEach((b) => b.addEventListener("click", () => {
        const o = b.getAttribute("data-ordem");
        const dir = state.ordem === o && state.dir === "asc" ? "desc" : "asc";
        aplicar({ ordem: o, dir });
    }));

    el.paginas.addEventListener("click", (e) => {
        const b = e.target.closest("[data-pagina]");
        if (!b || b.disabled) return;
        aplicar({ pagina: b.getAttribute("data-pagina") }).then(() => { el.wrap.scrollTop = 0; });
    });

    el.filtrosToggle.addEventListener("click", () => {
        const aberto = el.filtroGrupo.classList.toggle("is-open");
        el.filtrosToggle.setAttribute("aria-expanded", aberto ? "true" : "false");
    });

    el.corpo.addEventListener("click", (e) => {
        const acao = e.target.closest("[data-acao]");
        if (acao && acao.getAttribute("data-acao") === "recarregar") { carregar(); return; }
        if (acao && acao.getAttribute("data-acao") === "limpar") { limparFiltros(); return; }
        if (e.target.closest("a")) return;
        const tr = e.target.closest("tr[data-idx]");
        if (tr) abrirComConfirmacao(+tr.getAttribute("data-idx"));
    });

    el.corpo.addEventListener("keydown", (e) => {
        const tr = e.target.closest("tr[data-idx]");
        if (!tr) return;
        const linhas = $$("tr[data-idx]", el.corpo);
        const i = linhas.indexOf(tr);
        let alvo = null;
        if (e.key === "ArrowDown") alvo = linhas[i + 1];
        else if (e.key === "ArrowUp") alvo = i === 0 ? el.busca : linhas[i - 1];
        else if (e.key === "Home") alvo = linhas[0];
        else if (e.key === "End") alvo = linhas[linhas.length - 1];
        else if (e.key === "PageDown" && dados.pagina < dados.paginas) { e.preventDefault(); aplicar({ pagina: String(dados.pagina + 1) }).then(() => focarLinha(0)); return; }
        else if (e.key === "PageUp" && dados.pagina > 1) { e.preventDefault(); aplicar({ pagina: String(dados.pagina - 1) }).then(() => focarLinha(0)); return; }
        else if (e.key === "Enter" || e.key === " ") { e.preventDefault(); abrirComConfirmacao(i); return; }
        if (alvo) { e.preventDefault(); alvo.focus(); }
    });

    function focarLinha(idx) {
        const tr = el.corpo.querySelector(`tr[data-idx="${idx}"]`);
        if (tr) tr.focus({ preventScroll: false });
    }

    document.addEventListener("keydown", (e) => {
        if (e.key !== "/" || e.ctrlKey || e.metaKey || e.altKey) return;
        const t = e.target;
        if (t.closest("input, select, textarea, [contenteditable]") || drawer.aberto) return;
        e.preventDefault();
        el.busca.focus();
        el.busca.select();
    });

    // ------------------------------------------------------------------
    // painel lateral de edição
    // ------------------------------------------------------------------
    const dEl = {
        root: $("#gfDrawer"),
        titulo: $("#gfDrawerTitulo"),
        ano: $("#gfDrawerAno"),
        meta: $("#gfDrawerMeta"),
        situacao: $("#gfDrawerSituacao"),
        form: $("#gfForm"),
        erro: $("#gfFormErro"),
        mes: $("#gfMesUsufruto"),
        total: $("#gfTotalDias"),
        direito: $("#gfDireito"),
        totalBar: $("#gfTotalBar"),
        regras: $("#gfRegrasInfo"),
        auditoria: $("#gfAuditoria"),
        salvar: $("#gfSalvar"),
        salvarProx: $("#gfSalvarProximo"),
        cancelar: $("#gfCancelar"),
        fechar: $("#gfFechar"),
        anterior: $("#gfAnterior"),
        proximo: $("#gfProximo"),
        confirmar: $("#gfConfirmar"),
        confirmarOk: $("#gfConfirmarOk"),
        confirmarVoltar: $("#gfConfirmarVoltar"),
    };
    const oc = bootstrap.Offcanvas.getOrCreateInstance(dEl.root);
    const drawer = { aberto: false, idx: null, item: null, snapshot: "", salvando: false, forcarFechar: false, pendente: null };

    const podeSalvar = () => CFG.podeEditar && (CFG.dentroJanela || CFG.podeForaJanela);

    function periodosEls(n) {
        const fs = dEl.form.querySelector(`fieldset[data-periodo="${n}"]`);
        return {
            fs,
            dias: fs.querySelector('[data-campo="dias"]'),
            inicio: fs.querySelector('[data-campo="inicio"]'),
            fim: fs.querySelector("output"),
            msgs: fs.querySelector("[data-msgs]"),
            limpar: fs.querySelector("[data-limpar]"),
        };
    }

    function opcoesDias(n, item, atual) {
        let ops = (CFG.opcoesQtd[String(n)] || []).slice();
        // 40 dias num período só existe para quem tem direito a 40 (antes da regra 20+20)
        ops = ops.filter((v) => v !== 40 || (item.direito_dias === 40 && +state.ano < CFG.anoRegra40));
        if (n === 1 && item.direito_dias !== 40) ops = ops.filter((v) => v <= 30);
        if (atual && !ops.includes(+atual)) ops.push(+atual); // valor gravado fora do padrão não some
        ops.sort((a, b) => a - b);
        return `<option value="">—</option>` + ops.map((v) => `<option value="${v}">${v} dias</option>`).join("");
    }

    function serializar() {
        const p = { mes: dEl.mes.value };
        [1, 2, 3].forEach((n) => {
            const e = periodosEls(n);
            p[`d${n}`] = e.dias.value;
            p[`i${n}`] = e.inicio.value;
        });
        return JSON.stringify(p);
    }

    const sujo = () => drawer.aberto && podeSalvar() && serializar() !== drawer.snapshot;

    function preencher(item) {
        drawer.item = item;
        dEl.titulo.textContent = item.nome;
        dEl.ano.textContent = state.ano;
        const meta = [
            ["Posto/grad.", item.posto || "Civil"],
            ["Matrícula", item.matricula || "—"],
            ["Quadro", item.quadro || "—"],
            ["Exercício", state.ano],
        ];
        dEl.meta.innerHTML = meta.map(([k, v]) => `<div><dt>${esc(k)}:</dt> <dd>${esc(v)}</dd></div>`).join("");
        dEl.situacao.innerHTML = badgeSituacao(item.situacao);
        dEl.direito.textContent = item.direito_dias;
        dEl.mes.value = item.mes_usufruto || "";
        if (item.mes_usufruto && dEl.mes.value !== item.mes_usufruto) {
            dEl.mes.insertAdjacentHTML("beforeend", `<option value="${esc(item.mes_usufruto)}" data-extra>${esc(item.mes_usufruto)}</option>`);
            dEl.mes.value = item.mes_usufruto;
        }

        item.periodos.forEach((p) => {
            const e = periodosEls(p.numero);
            e.dias.innerHTML = opcoesDias(p.numero, item, p.dias);
            e.dias.value = p.dias ? String(p.dias) : "";
            e.inicio.value = p.inicio || "";
        });

        const info = [];
        if (item.direito_dias === 40) {
            info.push(+state.ano >= CFG.anoRegra40
                ? "Direito a 40 dias (raio-X): 20 dias no 1º semestre + 20 dias no 2º semestre, sem 3º período."
                : "Direito a 40 dias (raio-X).");
        }
        if (item.excecao_virada_ano) {
            info.push(CFG.podeExcecao
                ? "Exceção de virada de ano habilitada: períodos podem atravessar o ano."
                : "Exceção de virada de ano habilitada: somente o Super User pode salvar as férias deste militar.");
        }
        dEl.regras.innerHTML = info.map((t) => `<li class="is-info"><i class="bi bi-info-circle" aria-hidden="true"></i><span>${esc(t)}</span></li>`).join("");

        const aud = [
            ["Última alteração por", item.alterado_por || "—"],
            ["Data e hora", item.alterado_em || "—"],
            ["Registro do PAF", item.tem_paf ? `Existe para ${state.ano}` : `Ainda não criado para ${state.ano}`],
            ["Exceção de virada de ano", item.excecao_virada_ano ? "Habilitada" : "Não"],
            ["Direito de férias", `${item.direito_dias} dias`],
        ];
        dEl.auditoria.innerHTML = aud.map(([k, v]) => `<dt>${esc(k)}</dt><dd>${esc(v)}</dd>`).join("");

        const editavel = podeSalvar() && !(item.excecao_virada_ano && !CFG.podeExcecao);
        $$("select, input", dEl.form).forEach((c) => { c.disabled = !editavel; });
        $$("[data-limpar]", dEl.form).forEach((b) => { b.hidden = !editavel; });
        dEl.salvar.hidden = !editavel;
        dEl.salvarProx.innerHTML = editavel
            ? `Salvar e próximo <i class="bi bi-arrow-down" aria-hidden="true"></i>`
            : `Próximo <i class="bi bi-arrow-down" aria-hidden="true"></i>`;
        dEl.salvarProx.dataset.somenteNavegar = editavel ? "" : "1";
        dEl.cancelar.textContent = editavel ? "Cancelar" : "Fechar";

        mostrarErroForm("");
        esconderConfirmacao();
        atualizarCalculos();
        drawer.snapshot = serializar();
        dEl.root.classList.remove("is-dirty");
        atualizarNav();
    }

    function atualizarNav() {
        const temAnterior = drawer.idx > 0 || dados.pagina > 1;
        const temProximo = drawer.idx < dados.itens.length - 1 || dados.pagina < dados.paginas;
        dEl.anterior.disabled = !temAnterior;
        dEl.proximo.disabled = !temProximo;
        if (!temProximo && dEl.salvarProx.dataset.somenteNavegar) dEl.salvarProx.disabled = true;
        else dEl.salvarProx.disabled = false;
    }

    function validar() {
        const item = drawer.item;
        const ano = +state.ano;
        const res = { 1: [], 2: [], 3: [], geral: [] };
        const ps = [1, 2, 3].map((n) => {
            const e = periodosEls(n);
            const dias = parseInt(e.dias.value || 0, 10);
            const ini = parseISO(e.inicio.value);
            return { n, dias, ini, fim: ini && dias ? addDias(ini, dias - 1) : null };
        });
        const teto = new Date(new Date().getFullYear() + 1, 11, 31);
        let total = 0;

        ps.forEach((p) => {
            if (p.dias && !p.ini) res[p.n].push(["erro", "Informe a data de início."]);
            if (p.ini && !p.dias) res[p.n].push(["erro", "Informe a quantidade de dias."]);
            if (p.fim && p.fim > teto) res[p.n].push(["erro", `As férias não podem ultrapassar 31/12/${teto.getFullYear()}.`]);
            if (p.fim && p.fim.getFullYear() !== p.ini.getFullYear() && !item.excecao_virada_ano) {
                res[p.n].push(["erro", "O período não pode virar de um ano para o outro sem a exceção de virada de ano habilitada."]);
            }
            if (p.ini && p.ini.getFullYear() !== ano) res[p.n].push(["aviso", `Início fora do exercício ${ano}.`]);
            total += p.dias;
        });

        for (let a = 0; a < 3; a++) {
            for (let b = a + 1; b < 3; b++) {
                const x = ps[a], y = ps[b];
                if (x.ini && y.ini && x.fim && y.fim && x.ini <= y.fim && y.ini <= x.fim) {
                    res[y.n].push(["aviso", `Sobrepõe o ${x.n}º período.`]);
                }
            }
        }

        if (total > item.direito_dias) {
            res.geral.push(["erro", `A soma dos períodos (${total} dias) ultrapassa o direito de férias (${item.direito_dias} dias).`]);
        }

        if (item.direito_dias === 40 && ano >= CFG.anoRegra40 && total > 0) {
            const [p1, p2, p3] = ps;
            if (p1.dias !== 20 || p2.dias !== 20 || p3.dias) {
                res.geral.push(["erro", "Direito a 40 dias: as férias são obrigatoriamente 20 + 20 dias, sem 3º período."]);
            }
            if (p1.ini && p1.ini.getMonth() > 5) res[1].push(["erro", "Deve começar no 1º semestre (janeiro a junho)."]);
            if (p2.ini && p2.ini.getMonth() <= 5) res[2].push(["erro", "Deve começar no 2º semestre (julho a dezembro)."]);
            if (p1.fim && p2.ini && p2.ini <= p1.fim) res[2].push(["erro", `Deve começar depois do fim do 1º período (${fmtBR(p1.fim)}).`]);
            if (p1.ini && p2.fim && p2.fim > new Date(p1.ini.getFullYear(), 11, 31)) res[2].push(["erro", `Precisa terminar até 31/12/${p1.ini.getFullYear()}.`]);
        }
        return { res, ps, total };
    }

    function atualizarCalculos() {
        const { res, ps, total } = validar();
        const item = drawer.item;
        const superUser = CFG.ehSuper;

        ps.forEach((p) => {
            const e = periodosEls(p.n);
            e.fim.textContent = p.fim ? fmtBR(p.fim) : "—";
            const erros = res[p.n].filter((m) => m[0] === "erro");
            e.fs.classList.toggle("is-filled", !!(p.dias && p.ini) && !erros.length);
            e.fs.classList.toggle("is-invalid", erros.length > 0);
            e.dias.classList.toggle("is-invalid", erros.length > 0 && !p.dias);
            e.inicio.classList.toggle("is-invalid", erros.length > 0 && !!p.dias);
            e.inicio.setAttribute("aria-invalid", erros.length ? "true" : "false");
            e.msgs.innerHTML = res[p.n].map(([tipo, t]) => linhaMsg(tipo, t, superUser)).join("");
            e.limpar.disabled = !p.dias && !p.ini;
        });

        dEl.total.textContent = total;
        dEl.totalBar.style.width = `${Math.min(100, item.direito_dias ? 100 * total / item.direito_dias : 0)}%`;
        dEl.totalBar.className = total > item.direito_dias ? "p-inconsistente" : total === item.direito_dias ? "p-completo" : "p-parcial";

        const gerais = res.geral.map(([tipo, t]) => linhaMsg(tipo, t, superUser)).join("");
        $$("[data-geral]", dEl.regras).forEach((n) => n.remove());
        if (gerais) dEl.regras.insertAdjacentHTML("beforeend", gerais.replace(/<li /g, "<li data-geral "));

        dEl.root.classList.toggle("is-dirty", sujo());
        const temErro = Object.values(res).some((l) => l.some((m) => m[0] === "erro"));
        return temErro && !superUser;
    }

    function linhaMsg(tipo, texto, superUser) {
        if (tipo === "erro" && superUser) {
            return `<li class="is-warn"><i class="bi bi-shield-exclamation" aria-hidden="true"></i><span>${esc(texto)} (Super User pode salvar mesmo assim.)</span></li>`;
        }
        const cls = tipo === "erro" ? "is-error" : "is-warn";
        const ic = tipo === "erro" ? "bi-x-circle" : "bi-exclamation-triangle";
        return `<li class="${cls}"><i class="bi ${ic}" aria-hidden="true"></i><span>${esc(texto)}</span></li>`;
    }

    function mostrarErroForm(msg) {
        if (!msg) { dEl.erro.hidden = true; dEl.erro.innerHTML = ""; return; }
        dEl.erro.hidden = false;
        dEl.erro.innerHTML = `<div class="gf-notice gf-notice--warning m-0" role="alert"><i class="bi bi-x-octagon" aria-hidden="true"></i><div>${esc(msg)}</div></div>`;
    }

    dEl.form.addEventListener("input", () => atualizarCalculos());
    dEl.form.addEventListener("change", () => atualizarCalculos());
    dEl.form.addEventListener("click", (e) => {
        const b = e.target.closest("[data-limpar]");
        if (!b) return;
        const p = periodosEls(+b.getAttribute("data-limpar"));
        p.dias.value = "";
        p.inicio.value = "";
        atualizarCalculos();
        p.dias.focus();
    });

    function marcarLinhaAtiva(id) {
        $$("tr.is-active", el.corpo).forEach((tr) => tr.classList.remove("is-active"));
        if (id == null) return;
        const tr = el.corpo.querySelector(`tr[data-id="${id}"]`);
        if (tr) {
            tr.classList.add("is-active");
            tr.scrollIntoView({ block: "nearest" });
        }
    }

    function abrir(idx) {
        const item = dados.itens[idx];
        if (!item) return;
        if (!drawer.aberto) ultimoFoco = document.activeElement;
        drawer.idx = idx;
        preencher(item);
        marcarLinhaAtiva(item.id);
        if (!drawer.aberto) {
            drawer.aberto = true;
            oc.show();
        }
        setTimeout(() => {
            const alvo = podeSalvar() ? (dEl.mes.disabled ? dEl.cancelar : dEl.mes) : dEl.cancelar;
            alvo.focus();
        }, 60);
    }

    function abrirComConfirmacao(idx) {
        if (drawer.aberto && drawer.idx === idx) return;
        pedirDescarte(() => abrir(idx));
    }

    async function irPara(delta) {
        const alvo = drawer.idx + delta;
        if (alvo >= 0 && alvo < dados.itens.length) { abrir(alvo); return true; }
        if (delta > 0 && dados.pagina < dados.paginas) {
            await aplicar({ pagina: String(dados.pagina + 1) });
            if (dados.itens.length) { abrir(0); return true; }
        }
        if (delta < 0 && dados.pagina > 1) {
            await aplicar({ pagina: String(dados.pagina - 1) });
            if (dados.itens.length) { abrir(dados.itens.length - 1); return true; }
        }
        return false;
    }

    function navegar(delta) {
        pedirDescarte(() => irPara(delta));
    }

    function fecharDrawer(forcar) {
        if (!drawer.aberto) return;
        drawer.forcarFechar = !!forcar;
        oc.hide();
    }

    function pedirDescarte(seguir, voltar) {
        if (!sujo()) { seguir(); return; }
        drawer.pendente = { seguir, voltar };
        dEl.confirmar.hidden = false;
        dEl.confirmarVoltar.focus();
    }

    function esconderConfirmacao() {
        dEl.confirmar.hidden = true;
        drawer.pendente = null;
    }

    dEl.confirmarOk.addEventListener("click", () => {
        const p = drawer.pendente;
        esconderConfirmacao();
        drawer.snapshot = serializar(); // descarta: deixa de estar "sujo"
        if (p) p.seguir();
    });
    dEl.confirmarVoltar.addEventListener("click", () => {
        const p = drawer.pendente;
        esconderConfirmacao();
        if (p && p.voltar) p.voltar();
        dEl.mes.focus();
    });

    dEl.root.addEventListener("hide.bs.offcanvas", (e) => {
        if (!drawer.forcarFechar && sujo()) {
            e.preventDefault();
            pedirDescarte(() => fecharDrawer(true));
            return;
        }
        drawer.forcarFechar = false;
    });
    dEl.root.addEventListener("hidden.bs.offcanvas", () => {
        drawer.aberto = false;
        esconderConfirmacao();
        const id = drawer.item && drawer.item.id;
        marcarLinhaAtiva(null);
        const tr = id != null && el.corpo.querySelector(`tr[data-id="${id}"]`);
        (tr || ultimoFoco || el.busca).focus && (tr || ultimoFoco || el.busca).focus();
    });

    dEl.cancelar.addEventListener("click", () => fecharDrawer(false));
    dEl.fechar.addEventListener("click", () => fecharDrawer(false));
    dEl.anterior.addEventListener("click", () => navegar(-1));
    dEl.proximo.addEventListener("click", () => navegar(1));
    dEl.salvar.addEventListener("click", () => salvar(false));
    dEl.salvarProx.addEventListener("click", () => {
        if (dEl.salvarProx.dataset.somenteNavegar) navegar(1);
        else salvar(true);
    });

    dEl.root.addEventListener("keydown", (e) => {
        if (e.key === "Escape") {
            e.preventDefault();
            if (!dEl.confirmar.hidden) { dEl.confirmarVoltar.click(); return; }
            fecharDrawer(false);
            return;
        }
        if ((e.ctrlKey || e.metaKey) && (e.key === "s" || e.key === "S")) {
            e.preventDefault();
            if (!dEl.salvar.hidden) salvar(false);
            return;
        }
        if ((e.ctrlKey || e.metaKey) && e.key === "Enter") {
            e.preventDefault();
            dEl.salvarProx.click();
            return;
        }
        if (e.altKey && (e.key === "ArrowDown" || e.key === "ArrowUp")) {
            e.preventDefault();
            navegar(e.key === "ArrowDown" ? 1 : -1);
        }
    });

    function setSalvando(on, botao) {
        drawer.salvando = on;
        [dEl.salvar, dEl.salvarProx, dEl.cancelar, dEl.anterior, dEl.proximo].forEach((b) => { b.disabled = on; });
        if (on && botao) {
            botao.dataset.label = botao.innerHTML;
            botao.innerHTML = `<span class="gf-spinner" aria-hidden="true"></span> Salvando…`;
        } else {
            [dEl.salvar, dEl.salvarProx].forEach((b) => { if (b.dataset.label) { b.innerHTML = b.dataset.label; delete b.dataset.label; } });
            if (!on) atualizarNav();
        }
        dEl.form.setAttribute("aria-busy", on ? "true" : "false");
    }

    async function salvar(eProximo) {
        if (drawer.salvando || !podeSalvar()) return;
        const bloqueado = atualizarCalculos();
        if (bloqueado) {
            mostrarErroForm("Corrija os campos destacados antes de salvar.");
            const inval = dEl.form.querySelector(".gf-periodo.is-invalid select, .gf-periodo.is-invalid input") || dEl.mes;
            inval.focus();
            return;
        }
        mostrarErroForm("");

        const item = drawer.item;
        const idxAtual = drawer.idx;
        const proximo = dados.itens[idxAtual + 1];

        if (!sujo() && item.tem_paf) {
            // nada mudou: não grava de novo (não altera a auditoria à toa)
            toast("Nenhuma alteração para salvar.", "info");
            if (eProximo) await irPara(1);
            return;
        }

        const payload = new URLSearchParams();
        payload.append("militar_id", item.id);
        payload.append("ano_referencia", state.ano);
        payload.append("mes_usufruto", dEl.mes.value);
        [1, 2, 3].forEach((n) => {
            const e = periodosEls(n);
            const fim = calcFim(e.inicio.value, e.dias.value);
            payload.append(`qtd_dias_${n}`, e.dias.value);
            payload.append(`inicio_${n}`, e.inicio.value);
            payload.append(`fim_${n}`, fim ? toISO(fim) : "");
        });

        setSalvando(true, eProximo ? dEl.salvarProx : dEl.salvar);
        try {
            const r = await fetch(CFG.urls.salvar, {
                method: "POST",
                body: payload,
                credentials: "same-origin",
                headers: { "Accept": "application/json", "X-Requested-With": "XMLHttpRequest" },
            });
            let resp = null;
            try { resp = await r.json(); } catch (_) { resp = null; }
            if (!r.ok || !resp) {
                const msg = (resp && (resp.error || resp.message)) || "Não foi possível salvar. Verifique sua conexão e tente novamente.";
                setSalvando(false);
                mostrarErroForm(msg);
                toast(msg, "error");
                return;
            }

            drawer.snapshot = serializar();
            dEl.root.classList.remove("is-dirty");
            toast(`Férias salvas: ${item.nome}.`, "success");

            await carregar({ destacar: item.id, silencioso: true });
            setSalvando(false);

            if (eProximo) {
                let novoIdx = proximo ? dados.itens.findIndex((it) => it.id === proximo.id) : -1;
                if (novoIdx >= 0) { abrir(novoIdx); return; }
                if (dados.pagina < dados.paginas) {
                    await aplicar({ pagina: String(dados.pagina + 1) });
                    if (dados.itens.length) { abrir(0); return; }
                }
                fecharDrawer(true);
                toast("Fim da lista.", "info");
            } else {
                const i = dados.itens.findIndex((it) => it.id === item.id);
                if (i >= 0) { drawer.idx = i; preencher(dados.itens[i]); marcarLinhaAtiva(item.id); }
            }
        } catch (err) {
            setSalvando(false);
            const msg = "Não foi possível salvar. Verifique sua conexão e tente novamente.";
            mostrarErroForm(msg);
            toast(msg, "error");
        }
    }

    window.addEventListener("beforeunload", (e) => {
        if (sujo()) { e.preventDefault(); e.returnValue = ""; }
    });

    // ------------------------------------------------------------------
    // gráfico
    // ------------------------------------------------------------------
    const modalGrafico = bootstrap.Modal.getOrCreateInstance($("#gfModalGrafico"));
    const corpoGrafico = $("#gfGraficoCorpo");

    function descricaoFiltrosGrafico() {
        const partes = filtrosAtivos().filter((k) => k !== "inicio" && k !== "vinculo")
            .map((k) => rotuloFiltro(k).join(": "));
        const vinc = state.vinculo === "inativos" ? "inativos" : state.vinculo === "todos" ? "ativos e inativos" : "ativos";
        return { vinc, partes };
    }

    $("#gfBtnGrafico").addEventListener("click", async () => {
        $("#gfGraficoAno").textContent = state.ano;
        corpoGrafico.innerHTML = `<div class="text-center py-5" role="status"><span class="gf-spinner d-inline-block" aria-hidden="true"></span><div class="mt-2 gf-muted">Carregando gráfico…</div></div>`;
        modalGrafico.show();
        try {
            const p = parametros();
            ["inicio", "pagina", "por_pagina", "ordem", "dir"].forEach((k) => p.delete(k));
            const r = await fetch(`${CFG.urls.grafico}?${p}`, { credentials: "same-origin", headers: { "Accept": "application/json" } });
            const j = await r.json();
            if (!r.ok) throw new Error(j.error || "Erro");
            const max = Math.max(1, ...j.meses.map((m) => m.militares));
            const totalPer = j.meses.reduce((s, m) => s + m.periodos, 0);
            const { vinc, partes } = descricaoFiltrosGrafico();
            const filtrosTxt = partes.length ? ` Filtros: ${partes.join(" · ")}.` : "";
            corpoGrafico.innerHTML = `
                <p class="gf-muted mb-2" style="font-size:.8125rem">Militares ${esc(vinc)} com período de férias iniciando em cada mês do exercício ${esc(j.ano)} (${nf.format(totalPer)} períodos lançados).${esc(filtrosTxt)}
                    <br><i class="bi bi-hand-index" aria-hidden="true"></i> Clique numa barra para listar só os militares daquele mês.</p>
                <div class="gf-chart" role="group" aria-label="Clique num mês para filtrar a lista">${j.meses.map((m) => `
                    <button type="button" class="gf-chart-col${String(m.numero) === state.inicio ? " is-selected" : ""}" data-inicio="${m.numero}"
                            ${m.militares ? "" : "disabled"}
                            aria-label="${esc(`${m.mes}: ${m.militares} militares. Filtrar a lista por ${m.mes}`)}"
                            data-tip="${esc(`${m.mes}: ${m.militares} militares, ${m.periodos} períodos. Clique para filtrar`)}">
                        <span class="gf-chart-val">${m.militares || ""}</span>
                        <span class="gf-chart-bar" style="height:${(100 * m.militares / max).toFixed(1)}%"></span>
                    </button>`).join("")}</div>
                <div class="gf-chart-labels" aria-hidden="true">${j.meses.map((m) => `<span>${esc(m.mes.slice(0, 3))}</span>`).join("")}</div>
                <details class="mt-3"><summary class="gf-muted" style="font-size:.8125rem;cursor:pointer">Ver dados em tabela</summary>
                <table class="gf-chart-table mt-2"><caption class="visually-hidden">Férias por mês de início</caption>
                <thead><tr><th scope="col">Mês</th><th scope="col" class="text-end">Militares</th><th scope="col" class="text-end">Períodos</th></tr></thead>
                <tbody>${j.meses.map((m) => `<tr><th scope="row">${esc(m.mes)}</th><td>${m.militares}</td><td>${m.periodos}</td></tr>`).join("")}</tbody></table></details>`;
        } catch (err) {
            corpoGrafico.innerHTML = `<div class="gf-notice gf-notice--warning m-0" role="alert"><i class="bi bi-x-octagon" aria-hidden="true"></i><div>Não foi possível carregar o gráfico.</div></div>`;
        }
    });

    corpoGrafico.addEventListener("click", (e) => {
        const b = e.target.closest("[data-inicio]");
        if (!b || b.disabled) return;
        esconderTip();
        modalGrafico.hide();
        const n = b.getAttribute("data-inicio");
        aplicar({ inicio: state.inicio === n ? "" : n });  // clicar de novo no mês marcado tira o filtro
    });

    // ------------------------------------------------------------------
    // início
    // ------------------------------------------------------------------
    renderFiltros();
    carregar();
})();
