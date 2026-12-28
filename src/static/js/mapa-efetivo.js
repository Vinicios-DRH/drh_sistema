/* Mapa do efetivo (/mapa-efetivo-teste) */
(() => {
    'use strict';

    const BASE = document.body.dataset.base;
    const $ = id => document.getElementById(id);
    const celular = matchMedia('(max-width: 820px)');
    const semMovimento = matchMedia('(prefers-reduced-motion: reduce)');
    const numero = n => Number(n || 0).toLocaleString('pt-BR');
    const plural = (n, um, varios) => `${numero(n)} ${n === 1 ? um : varios}`;
    const semAcento = t => String(t ?? '').normalize('NFD').replace(/[\u0300-\u036f]/g, '').toLowerCase();
    const esc = t => String(t ?? '').replace(/[&<>"']/g, c => `&#${c.charCodeAt(0)};`);
    const icone = nome => `<svg aria-hidden="true"><use href="#i-${nome}"></use></svg>`;

    // Cada indicador do topo também é a métrica mostrada nos pinos, na lista e nas cores do mapa.
    const METRICAS = {
        efetivo: { nome: 'Efetivo ativo', cor: '#ff6b62' },
        prontos: { nome: 'Prontos', cor: '#43a047' },
        em_licenca: { nome: 'Licença/afastados', cor: '#ffb300' },
        fora_obm: { nome: 'Fora da OBM', cor: '#64b5f6' },
        dirigindo_hoje: { nome: 'Em viatura hoje', cor: '#ce93d8' },
    };
    const SITUACOES = [
        { classe: 'pronto', campo: 'prontos', nome: 'Prontos', cor: METRICAS.prontos.cor },
        { classe: 'licenca', campo: 'em_licenca', nome: 'Afastados', cor: METRICAS.em_licenca.cor },
        { classe: 'fora', campo: 'fora_obm', nome: 'Fora', cor: METRICAS.fora_obm.cor },
    ];

    const estado = { metrica: 'efetivo', regiao: '', cidade: '', termo: '', destaques: null, aberta: null };
    let obms = [];
    let efetivoTotal = null;
    let pedidoFicha = 0;
    let pedidoCurso = 0;
    const marcadores = new Map();

    async function buscar(caminho) {
        const resposta = await fetch(BASE + caminho, { headers: { Accept: 'application/json' } });
        // Sessão expirou com o mapa aberto: recarregar leva para o login.
        if (resposta.status === 401) location.reload();
        if (!resposta.ok) throw new Error(`${caminho}: ${resposta.status}`);
        return resposta.json();
    }

    // ------------------------------------------------------------------ mapa
    const mapa = L.map('mapa', { zoomControl: false, minZoom: 4, zoomSnap: 0.5 }).setView([-4.2, -64.8], 6);
    L.control.zoom({ position: 'bottomright', zoomInTitle: 'Aproximar', zoomOutTitle: 'Afastar' }).addTo(mapa);
    mapa.attributionControl.setPrefix(false);

    // O CARTO passou a exigir chave (escreve "API KEY REQUIRED" sobre o mapa).
    // O OpenStreetMap não pede chave, mas exige o Referer: daí o referrerPolicy.
    L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png', {
        attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a>',
        maxZoom: 19,
        className: 'fundo-escuro',
        referrerPolicy: 'strict-origin-when-cross-origin',
    }).addTo(mapa);

    const LIMITES_AM = L.latLngBounds([-9.82, -73.8], [2.25, -56.1]);

    // Parte do mapa que não está coberta pela lista (no celular ela fica por cima).
    function margens(extra = 24) {
        const coberto = celular.matches && !document.body.classList.contains('foco') ? alturas()[0] : 0;
        return { paddingTopLeft: [extra, extra], paddingBottomRight: [extra, extra + coberto] };
    }
    const verEstado = () => mapa.fitBounds(LIMITES_AM, margens(8));

    function fatias(o) {
        const total = SITUACOES.reduce((s, x) => s + o[x.campo], 0);
        if (!total) return '#666';
        let de = 0;
        const partes = SITUACOES.filter(x => o[x.campo]).map(x => {
            const ate = de + o[x.campo] / total * 360;
            const parte = `${x.cor} ${de}deg ${ate}deg`;
            de = ate;
            return parte;
        });
        return `conic-gradient(${partes.join(',')})`;
    }

    const soma = (lista, campo) => lista.reduce((s, o) => s + o[campo], 0);
    // "43º GBM - TABATINGA" vira "43º GBM": a cidade o próprio mapa já mostra.
    const nomeCurto = o => o.cidade === 'MANAUS' ? o.obm : o.obm.split(/\s+-\s+/)[0];

    function iconeObm(o) {
        const classes = ['pino-corpo'];
        if (estado.destaques) classes.push(estado.destaques.has(o.obm_id) ? 'destaque' : 'apagado');
        else if (!o[estado.metrica]) classes.push('apagado');
        if (estado.aberta === o.obm_id) classes.push('ativo');
        return L.divIcon({
            className: 'pino',
            iconSize: [0, 0],
            html: `<div class="${classes.join(' ')}"><div class="anel-pino" style="--fatias:${fatias(o)}"><b>${numero(o[estado.metrica])}</b></div><div class="pino-nome">${esc(nomeCurto(o))}</div></div>`,
        });
    }

    const grupo = L.markerClusterGroup({
        maxClusterRadius: 44,
        showCoverageOnHover: false,
        disableClusteringAtZoom: 14,
        spiderfyOnMaxZoom: false,
        iconCreateFunction(cluster) {
            const filhos = cluster.getAllChildMarkers().map(m => m.obm);
            const resumo = Object.fromEntries(Object.keys(METRICAS).map(c => [c, soma(filhos, c)]));
            let classe = '';
            if (estado.destaques) classe = filhos.some(o => estado.destaques.has(o.obm_id)) ? 'destaque' : 'apagado';
            else if (!resumo[estado.metrica]) classe = 'apagado';
            return L.divIcon({
                className: 'pino',
                iconSize: [0, 0],
                html: `<div class="pino-corpo grupo ${classe}"><div class="anel-pino" style="--fatias:${fatias(resumo)}"><b>${numero(resumo[estado.metrica])}</b></div><div class="pino-nome">${filhos.length} OBMs</div></div>`,
            });
        },
    }).addTo(mapa);

    const marcarZoom = () => $('mapa').classList.toggle('zoom-longe', mapa.getZoom() < 6);
    mapa.on('zoomend', () => { marcarZoom(); colorirMunicipios(); });
    marcarZoom();

    const dica = o => `<strong>${esc(o.obm)}</strong><span>Comando:</span> ${esc(o.comandante)}<br>
        <span>Efetivo:</span> ${numero(o.efetivo)} · ${SITUACOES.map(s => `${s.nome.toLowerCase()} ${numero(o[s.campo])}`).join(' · ')}
        ${o.cidade === 'MANAUS' ? '<br><span>Posição aproximada na capital</span>' : ''}`;
    const podePassarMouse = matchMedia('(hover: hover)').matches;

    function montarMarcadores() {
        marcadores.clear();
        for (const o of obms) {
            const m = L.marker([o.lat, o.lng], { icon: iconeObm(o), title: podePassarMouse ? '' : o.obm, alt: o.obm });
            m.obm = o;
            if (podePassarMouse) m.bindTooltip(dica(o), { className: 'dica', direction: 'top', offset: [0, -22], opacity: 1 });
            m.on('click', () => abrirFicha(o.obm_id, false));
            marcadores.set(o.obm_id, m);
        }
    }


    // -------------------------------------------------- municípios coloridos
    let municipios = null;
    let faixas = [1, 10, 25, 50, 100];

    const porCidade = () => {
        const mapaCidades = new Map();
        for (const o of obms) {
            const chave = semAcento(o.cidade);
            if (!mapaCidades.has(chave)) mapaCidades.set(chave, []);
            mapaCidades.get(chave).push(o);
        }
        return mapaCidades;
    };

    function colorirMunicipios() {
        const cidades = porCidade();
        const { cor, nome } = METRICAS[estado.metrica];
        const interior = [...cidades].filter(([c]) => c !== 'manaus').map(([, l]) => soma(l, estado.metrica));
        faixas = Math.max(0, ...interior) < 25 ? [1, 3, 6, 10, 20] : [1, 10, 25, 50, 100];
        const opacidade = v => [0, .12, .22, .34, .46, .6][faixas.filter(f => v >= f).length];
        // De perto a cor cobriria a tela inteira e esconderia as ruas.
        const forca = mapa.getZoom() >= 9 ? .15 : 1;

        municipios?.eachLayer(camada => {
            const chave = semAcento(camada.feature.properties.name);
            const valor = soma(cidades.get(chave) || [], estado.metrica);
            const escolhida = chave === semAcento(estado.cidade);
            camada.setStyle({
                color: escolhida ? '#fff' : '#d32f2f',
                weight: escolhida ? 2.5 : 0.8,
                opacity: escolhida ? 1 : 0.55,
                fillColor: cor,
                fillOpacity: opacidade(valor) * forca,
            });
            if (escolhida) camada.bringToFront();
        });

        $('legenda').innerHTML = `<strong>${nome} por município</strong>
            <div class="escala">${faixas.map((f, i) => `<span><i style="background:${cor};opacity:${opacidade(f)}"></i>${faixas[i + 1] ? `${f}–${faixas[i + 1] - 1}` : `${f}+`}</span>`).join('')}</div>
            <div class="anel">Anel: ${SITUACOES.map(s => `<span><i style="background:${s.cor}"></i>${s.nome.toLowerCase()}</span>`).join('')}</div>`;
    }

    fetch(document.body.dataset.municipios).then(r => r.json()).then(geo => {
        municipios = L.geoJSON(geo, {
            style: { weight: 0.8, color: '#d32f2f', fillOpacity: 0 },
            onEachFeature(f, camada) {
                if (podePassarMouse) camada.bindTooltip(() => {
                    const lista = porCidade().get(semAcento(f.properties.name)) || [];
                    return `<strong>${esc(f.properties.name)}</strong>${lista.length
                        ? `${plural(lista.length, 'OBM', 'OBMs')} · ${esc(METRICAS[estado.metrica].nome.toLowerCase())}: ${numero(soma(lista, estado.metrica))}`
                        : '<span>Sem OBM</span>'}`;
                }, { sticky: true, className: 'dica', opacity: 1 });
                camada.on('click', () => {
                    const chave = semAcento(f.properties.name);
                    if (!porCidade().has(chave)) return;
                    const mesma = chave === semAcento(estado.cidade);
                    filtrarCidade(mesma ? '' : f.properties.name);
                    if (!mesma) mapa.flyToBounds(chave === 'manaus' ? limitesCapital() : camada.getBounds(), { ...margens(), duration: .7, maxZoom: 13 });
                });
            },
        }).addTo(mapa);
        municipios.bringToBack();
        colorirMunicipios();
    }).catch(erro => console.warn('Contorno dos municípios indisponível', erro));

    const limitesCapital = () => L.latLngBounds(obms.filter(o => o.cidade === 'MANAUS').map(o => [o.lat, o.lng]));

    // ------------------------------------------------------------ indicadores
    function desenharIndicadores() {
        const focado = document.activeElement?.dataset?.metrica;
        const base = soma(obms, 'efetivo');
        $('indicadores').innerHTML = Object.entries(METRICAS).map(([campo, m]) => {
            const valor = campo === 'efetivo' ? efetivoTotal : (obms.length ? soma(obms, campo) : null);
            const fatia = campo !== 'efetivo' && base ? `${Math.round(valor / base * 100)}%` : '';
            return `<button type="button" class="indicador" data-metrica="${campo}" aria-pressed="${campo === estado.metrica}" style="--cor:${m.cor}"
                title="${campo === 'efetivo' ? 'Militares ativos' : 'Soma das OBMs. Quem está em duas OBMs conta nas duas.'}">
                <b>${valor == null ? '–' : numero(valor)}</b><small>${fatia}</small><span>${m.nome}</span></button>`;
        }).join('');
        if (focado) $('indicadores').querySelector(`[data-metrica=${focado}]`)?.focus();
    }

    $('indicadores').addEventListener('click', e => {
        const botao = e.target.closest('[data-metrica]');
        if (!botao) return;
        estado.metrica = botao.dataset.metrica;
        for (const b of $('indicadores').children) b.setAttribute('aria-pressed', b === botao);
        botao.scrollIntoView({ block: 'nearest', inline: 'nearest' });
        atualizarTudo();
    });

    // ------------------------------------------------------------------ lista
    function filtradas() {
        const termo = semAcento(estado.termo.trim());
        const cidade = semAcento(estado.cidade);
        return obms.filter(o =>
            (!estado.regiao || (o.cidade === 'MANAUS') === (estado.regiao === 'capital')) &&
            (!cidade || semAcento(o.cidade) === cidade) &&
            (!termo || semAcento(`${o.obm} ${o.cidade} ${o.comandante}`).includes(termo)) &&
            (estado.metrica === 'efetivo' || o[estado.metrica] > 0));
    }

    const barra = o => `<span class="barra" aria-hidden="true">${SITUACOES.filter(s => o[s.campo]).map(s => `<i style="flex:${o[s.campo]};background:${s.cor}"></i>`).join('')}</span>`;

    function desenharLista() {
        const lista = filtradas().sort((a, b) => b[estado.metrica] - a[estado.metrica] || a.obm.localeCompare(b.obm, 'pt-BR'));
        const nome = METRICAS[estado.metrica].nome.toLowerCase();
        $('contagem').textContent = obms.length ? `${plural(lista.length, 'OBM', 'OBMs')} · ${nome}: ${numero(soma(lista, estado.metrica))}` : 'Carregando…';
        $('lista-obms').innerHTML = lista.map(o => `<li><button type="button" class="item" data-obm="${o.obm_id}" aria-current="${o.obm_id === estado.aberta}">
            <span class="item-nome">${esc(o.obm)}</span><span class="item-valor">${numero(o[estado.metrica])}</span>
            <span class="item-sub">${esc(o.comandante)}</span>${barra(o)}</button></li>`).join('')
            || (obms.length ? '<li class="vazio">Nenhuma OBM com esses filtros.</li>' : '');

        // O mapa mostra as mesmas OBMs da lista.
        const visiveis = new Set(lista.map(o => o.obm_id));
        if (estado.aberta) visiveis.add(estado.aberta);
        if (estado.destaques) estado.destaques.forEach(id => visiveis.add(id));
        grupo.clearLayers();
        grupo.addLayers([...marcadores].filter(([id]) => visiveis.has(id)).map(([, m]) => m));
    }

    function atualizarTudo() {
        marcadores.forEach(m => m.setIcon(iconeObm(m.obm)));
        desenharLista();
        colorirMunicipios();
    }

    function filtrarCidade(cidade) {
        estado.cidade = cidade;
        if (cidade) marcarRegiao('');
        $('chip-cidade').hidden = !cidade;
        $('chip-cidade').textContent = `${cidade} ✕`;
        $('chip-cidade').setAttribute('aria-label', `Remover filtro ${cidade}`);
        if (cidade) trocarAba('obms');
        atualizarTudo();
    }

    function marcarRegiao(regiao) {
        estado.regiao = regiao;
        for (const b of $('chips-regiao').querySelectorAll('[data-regiao]')) b.setAttribute('aria-pressed', b.dataset.regiao === regiao);
    }

    $('chips-regiao').addEventListener('click', e => {
        const b = e.target.closest('button');
        if (!b) return;
        if (b.id === 'chip-cidade') return filtrarCidade('');
        marcarRegiao(b.dataset.regiao);
        filtrarCidade('');
        if (b.dataset.regiao === 'capital' && obms.length) mapa.flyToBounds(limitesCapital(), { ...margens(), duration: .7 });
        else verEstado();
    });

    let esperaBusca;
    $('busca-obm').addEventListener('input', e => {
        estado.termo = e.target.value;
        clearTimeout(esperaBusca);
        esperaBusca = setTimeout(desenharLista, 150);
    });
    $('busca-obm').addEventListener('focus', () => celular.matches && definirAltura(2));
    $('lista-obms').addEventListener('click', e => {
        const b = e.target.closest('[data-obm]');
        if (b) abrirFicha(Number(b.dataset.obm), true);
    });

    // --------------------------------------------------------- especialidades
    let cursosCarregados = false;

    function trocarAba(qual) {
        const esp = qual === 'esp';
        $('aba-obms').setAttribute('aria-selected', !esp);
        $('aba-esp').setAttribute('aria-selected', esp);
        $('vista-obms').hidden = esp;
        $('vista-esp').hidden = !esp;
        if (esp && !cursosCarregados) carregarCursos();
        if (!esp && estado.destaques) limparEspecialidade();
        if (celular.matches && nivel === 0) definirAltura(1);
    }
    $('aba-obms').addEventListener('click', () => trocarAba('obms'));
    $('aba-esp').addEventListener('click', () => trocarAba('esp'));

    async function carregarCursos() {
        cursosCarregados = true;
        try {
            const cursos = await buscar('/api-teste/cursos');
            $('select-curso').append(...cursos.map(c => new Option(c.nome, c.id)));
        } catch {
            cursosCarregados = false;
            $('contagem-esp').textContent = 'Não foi possível carregar as especialidades. Toque na aba para tentar de novo.';
        }
    }

    function limparEspecialidade() {
        pedidoCurso++;
        estado.destaques = null;
        $('select-curso').value = '';
        $('lista-esp').innerHTML = '';
        $('contagem-esp').textContent = 'As OBMs com militares formados ficam destacadas no mapa.';
        atualizarTudo();
    }

    $('select-curso').addEventListener('change', async e => {
        const id = e.target.value;
        if (!id) return limparEspecialidade();
        const pedido = ++pedidoCurso;
        $('contagem-esp').textContent = 'Buscando especialistas…';
        $('lista-esp').innerHTML = '';
        try {
            const militares = await buscar(`/api-teste/militares-por-especialidade/${id}`);
            if (pedido !== pedidoCurso) return;
            estado.destaques = new Set(militares.map(m => m.obm_id));
            $('contagem-esp').textContent = militares.length
                ? `${plural(militares.length, 'militar', 'militares')} em ${plural(estado.destaques.size, 'OBM', 'OBMs')}`
                : 'Nenhum militar com essa especialidade.';
            $('lista-esp').innerHTML = militares.map(m => `<li><button type="button" class="item" data-obm="${m.obm_id}">
                <span class="item-nome">${esc(m.nome_completo)}</span>${icone('seta')}
                <span class="item-sub">${esc(m.obm)}</span></button></li>`).join('');
            atualizarTudo();
            verEstado();
        } catch {
            if (pedido === pedidoCurso) $('contagem-esp').textContent = 'Não foi possível buscar os militares. Escolha a especialidade de novo.';
        }
    });
    $('lista-esp').addEventListener('click', e => {
        const b = e.target.closest('[data-obm]');
        if (b) abrirFicha(Number(b.dataset.obm), true);
    });

    // ----------------------------------------------------------- ficha da OBM
    // A OBM aberta fica no endereço (#obm=5): dá para compartilhar o link e o
    // botão voltar do celular fecha a ficha em vez de sair da página.
    const obmDoEndereco = () => Number(/^#obm=(\d+)$/.exec(location.hash)?.[1]) || null;

    function abrirFicha(id, irAteEla) {
        if (irAteEla) voarAte(id);
        if (obmDoEndereco() === id) mostrarFicha(id);
        else if (estado.aberta) { history.replaceState(history.state, '', `#obm=${id}`); mostrarFicha(id); }
        else { history.pushState({ ficha: true }, '', `#obm=${id}`); mostrarFicha(id); }
    }

    function fecharFicha() {
        if (!estado.aberta) return;
        if (history.state?.ficha) history.back();
        else { history.replaceState(null, '', location.pathname + location.search); esconderFicha(); }
    }

    addEventListener('popstate', () => {
        const id = obmDoEndereco();
        if (id) mostrarFicha(id); else esconderFicha();
    });

    function esconderFicha() {
        if (!estado.aberta) return;
        const id = estado.aberta;
        const focoDentro = $('ficha').contains(document.activeElement);
        estado.aberta = null;
        pedidoFicha++;
        $('ficha').classList.remove('aberta');
        $('ficha').inert = true;
        atualizarTudo();
        if (focoDentro) document.querySelector(`.vista:not([hidden]) [data-obm="${id}"]`)?.focus({ preventScroll: true });
    }

    function voarAte(id) {
        const o = obms.find(x => x.obm_id === id);
        if (!o) return;
        const zoom = Math.max(mapa.getZoom(), o.cidade === 'MANAUS' ? 14 : 8);
        // No computador a ficha cobre a direita do mapa: centraliza no que sobra.
        const sobra = celular.matches ? 0 : Math.min(420, mapa.getSize().x / 2) / 2;
        const centro = mapa.unproject(mapa.project([o.lat, o.lng], zoom).add([sobra, 0]), zoom);
        mapa.flyTo(centro, zoom, { duration: .8, animate: !semMovimento.matches });
    }

    async function mostrarFicha(id) {
        const o = obms.find(x => x.obm_id === id);
        const pedido = ++pedidoFicha;
        estado.aberta = id;
        $('ficha-titulo').textContent = o?.obm || 'OBM';
        $('ficha-sub').textContent = o ? `${o.cidade} · Comando: ${o.comandante}` : '';
        $('ficha-corpo').innerHTML = '<p class="vazio" role="status">Buscando militares e viaturas…</p>';
        $('ficha-corpo').scrollTop = 0;
        $('ficha').inert = false;
        $('ficha').classList.add('aberta');
        $('ficha').focus({ preventScroll: true });
        atualizarTudo();
        try {
            const dados = await buscar(`/api-teste/militares-obm/${id}`);
            if (pedido === pedidoFicha) desenharFicha(dados);
        } catch {
            if (pedido !== pedidoFicha) return;
            $('ficha-corpo').innerHTML = '<p class="vazio">Não foi possível buscar os dados desta OBM.<br><button type="button" class="tentar">Tentar de novo</button></p>';
            $('ficha-corpo').querySelector('.tentar').onclick = () => mostrarFicha(id);
        }
    }

    const linha = (titulo, valor) => valor ? `<div><dt>${titulo}</dt><dd>${valor}</dd></div>` : '';
    const digitos = t => String(t ?? '').replace(/\D/g, '');
    const telefone = t => digitos(t).length >= 8
        ? `<a class="ligar" href="tel:${digitos(t)}">${icone('fone')}${esc(t)}</a>` : esc(t);

    function cartaoMilitar(m) {
        const cor = SITUACOES.find(s => s.classe === m.situacao_classe)?.cor;
        const v = m.viatura_diaria;
        return `<details class="militar" data-classe="${esc(m.situacao_classe)}" data-busca="${esc(semAcento(`${m.posto} ${m.nome} ${m.rg} ${m.quadro}`))}">
            <summary>
                <span class="militar-nome">${esc(m.posto)} ${esc(m.nome)} <small>${esc(m.quadro)} · RG ${esc(m.rg)}</small></span>
                ${icone('seta')}
                <span class="militar-tags"><span class="tag" style="--cor:${cor}">${esc(m.situacao)}</span>${m.is_comandante ? `<span class="tag funcao">${esc(m.funcao)}</span>` : ''}</span>
            </summary>
            <dl>
                ${linha('Período', (m.inicio_periodo || m.fim_periodo) && `${esc(m.inicio_periodo || '–')} até ${esc(m.fim_periodo || '–')}`)}
                ${linha('Local/observação', esc(m.local_disposicao))}
                ${linha('Viatura do dia', v && `${esc(v.prefixo)} · ${esc(v.marca_modelo)} · placa ${esc(v.placa)}`)}
                ${linha('Celular', telefone(m.celular))}
                ${linha(`Emergência: ${esc(m.contato_emergencia_nome)}`, telefone(m.contato_emergencia_tel))}
                ${linha('Especialidades', m.cursos?.length ? m.cursos.map(esc).join(', ') : 'Nenhuma registrada')}
            </dl></details>`;
    }

    function desenharFicha({ militares = [], viaturas = [] }) {
        const qtd = classe => militares.filter(m => m.situacao_classe === classe).length;
        const corpo = $('ficha-corpo');
        corpo.innerHTML = `
            ${militares.length ? `
            <label class="campo">${icone('busca')}<input type="search" placeholder="Buscar por nome, posto ou RG" aria-label="Buscar militar" autocomplete="off"></label>
            <div class="chips" role="group" aria-label="Situação">
                <button type="button" data-classe="" aria-pressed="true">Todos ${militares.length}</button>
                ${SITUACOES.filter(s => qtd(s.classe)).map(s => `<button type="button" data-classe="${s.classe}" aria-pressed="false"><i style="background:${s.cor}"></i>${s.nome} ${qtd(s.classe)}</button>`).join('')}
                <button type="button" data-ir="viaturas">Viaturas ${viaturas.length}</button>
            </div>` : ''}
            <div class="militares">${militares.map(cartaoMilitar).join('') || '<p class="vazio">Nenhum militar registrado.</p>'}</div>
            <p class="vazio sem-resultado" hidden>Nenhum militar com esses filtros.</p>
            <h3 id="titulo-viaturas">Viaturas</h3>
            ${viaturas.map(v => `<div class="viatura"><strong>${esc(v.prefixo)}</strong><p>${esc(v.marca_modelo)} · placa ${esc(v.placa)}</p>
                <p>${v.motoristas.length ? `Hoje: ${v.motoristas.map(esc).join(', ')}` : 'Sem motorista escalado hoje'}</p></div>`).join('')
            || '<p class="vazio">Nenhuma viatura cadastrada.</p>'}`;

        const campo = corpo.querySelector('input');
        if (!campo) return;
        let classe = '';
        const filtrar = () => {
            const termo = semAcento(campo.value.trim());
            let achou = 0;
            for (const c of corpo.querySelectorAll('.militar')) {
                c.hidden = !((!classe || c.dataset.classe === classe) && c.dataset.busca.includes(termo));
                achou += !c.hidden;
            }
            corpo.querySelector('.sem-resultado').hidden = achou > 0;
        };
        campo.addEventListener('input', filtrar);
        corpo.querySelector('.chips').addEventListener('click', e => {
            const b = e.target.closest('button');
            if (!b) return;
            if (b.dataset.ir) return $('titulo-viaturas').scrollIntoView({ behavior: semMovimento.matches ? 'auto' : 'smooth' });
            classe = b.dataset.classe;
            for (const x of corpo.querySelectorAll('.chips [data-classe]')) x.setAttribute('aria-pressed', x === b);
            filtrar();
        });
    }

    $('btn-fechar-ficha').addEventListener('click', fecharFicha);
    addEventListener('keydown', e => {
        if (e.key === 'Escape' && !$('janela-idades').open) fecharFicha();
    });

    // ------------------------------------------- gaveta da lista (no celular)
    let nivel = 0;
    function alturas() {
        const total = document.querySelector('.palco').clientHeight;
        const recolhida = $('puxador').offsetHeight + 45;
        return [recolhida, Math.max(recolhida, Math.round(total * .55)), total];
    }
    function definirAltura(n) {
        nivel = n;
        const a = alturas();
        $('painel').style.setProperty('--altura', `${a[n]}px`);
        document.documentElement.style.setProperty('--recolhida', `${a[0]}px`);
        $('puxador').setAttribute('aria-expanded', n > 0);
    }

    const puxador = $('puxador');
    let arraste = null;
    puxador.addEventListener('pointerdown', e => {
        puxador.setPointerCapture(e.pointerId);
        arraste = { y: e.clientY, altura: $('painel').offsetHeight, moveu: false };
    });
    puxador.addEventListener('pointermove', e => {
        if (!arraste) return;
        if (Math.abs(e.clientY - arraste.y) > 6) arraste.moveu = true;
        if (!arraste.moveu) return;
        const [min, , max] = alturas();
        $('painel').classList.add('arrastando');
        $('painel').style.setProperty('--altura', `${Math.min(max, Math.max(min, arraste.altura + arraste.y - e.clientY))}px`);
    });
    const soltar = () => {
        if (!arraste) return;
        $('painel').classList.remove('arrastando');
        if (arraste.moveu) {
            const atual = $('painel').offsetHeight;
            const distancias = alturas().map(a => Math.abs(a - atual));
            definirAltura(distancias.indexOf(Math.min(...distancias)));
        }
        ignorarClique = arraste.moveu;
        arraste = null;
    };
    let ignorarClique = false;
    puxador.addEventListener('pointerup', soltar);
    puxador.addEventListener('pointercancel', soltar);
    puxador.addEventListener('click', () => {
        if (ignorarClique) { ignorarClique = false; return; }
        definirAltura(nivel ? 0 : 1);
    });
    mapa.on('dragstart', () => celular.matches && nivel === 1 && definirAltura(0));

    // --------------------------------------------------------------- controles
    $('btn-foco').addEventListener('click', () => {
        const ligado = document.body.classList.toggle('foco');
        $('btn-foco').setAttribute('aria-pressed', ligado);
        $('btn-foco').title = ligado ? 'Sair do modo foco' : 'Modo foco';
    });
    $('btn-estado').addEventListener('click', verEstado);
    $('btn-atualizar').addEventListener('click', carregar);

    new ResizeObserver(() => {
        mapa.invalidateSize({ pan: false });
        definirAltura(nivel);
    }).observe(document.querySelector('.area-mapa'));

    // ------------------------------------------------------------------ idades
    $('btn-idades').addEventListener('click', async () => {
        $('janela-idades').showModal();
        const alvo = $('grafico-idades');
        alvo.innerHTML = '<p class="vazio">Carregando…</p>';
        try {
            const dados = await buscar('/api/media-idade-posto');
            const maior = Math.max(...dados.map(d => d.media));
            alvo.innerHTML = dados.map(d => `<div class="linha-idade"><span>${esc(d.posto)}</span>
                <div><i style="width:${d.media / maior * 80}%"></i><b>${d.media.toLocaleString('pt-BR', { minimumFractionDigits: 1 })}</b></div></div>`).join('')
                || '<p class="vazio">Sem datas de nascimento cadastradas.</p>';
        } catch {
            alvo.innerHTML = '<p class="vazio">Não foi possível carregar as idades. Feche e tente de novo.</p>';
        }
    });
    $('btn-fechar-idades').addEventListener('click', () => $('janela-idades').close());
    $('janela-idades').addEventListener('click', e => e.target === $('janela-idades') && $('janela-idades').close());

    // ------------------------------------------------------------------- dados
    async function carregar() {
        const botao = $('btn-atualizar');
        if (botao.disabled) return;
        botao.disabled = true;
        botao.classList.add('girando');
        const [dados, gerais] = await Promise.allSettled([buscar('/api/mapa-dados-teste'), buscar('/api/estatisticas-gerais-teste')]);

        if (gerais.status === 'fulfilled') {
            const g = gerais.value;
            efetivoTotal = g.total;
            $('stat-combatentes').textContent = numero(g.combatentes);
            $('stat-saude').textContent = numero(g.saude);
            $('stat-idade').textContent = `${Number(g.media_idade).toLocaleString('pt-BR')} anos`;
        }
        if (dados.status === 'fulfilled') {
            obms = dados.value;
            montarMarcadores();
            atualizarTudo();
        }
        desenharIndicadores();

        const falhou = dados.status === 'rejected' || gerais.status === 'rejected';
        $('aviso').hidden = !falhou;
        if (falhou) {
            $('aviso').innerHTML = `${dados.status === 'rejected' ? 'Não foi possível carregar as OBMs.' : 'Não foi possível carregar os totais.'} <button type="button">Tentar de novo</button>`;
            $('aviso').querySelector('button').onclick = carregar;
            if (!obms.length) $('contagem').textContent = 'Sem dados.';
        }
        botao.disabled = false;
        botao.classList.remove('girando');
        return !falhou;
    }

    desenharIndicadores();
    desenharLista();
    definirAltura(0);
    verEstado();
    carregar().then(() => {
        const id = obmDoEndereco();
        if (id && obms.some(o => o.obm_id === id)) { voarAte(id); mostrarFicha(id); }
    });
})();
