// Alterna o tema claro/escuro do Hub.
//
// Estratégia: a preferência fica em localStorage e é aplicada ao
// <html> ANTES do primeiro paint — o body já nasce com data-theme
// correto, então não tem flash de tela branca virando preta.
//
// data-theme dispara as overrides em [data-theme="dark"] do style.css
// (tokens próprios do design system). data-bs-theme aproveita o suporte
// nativo do Bootstrap 5.3+ para componentes da biblioteca.
//
// O botão é renderizado pelo Dash DEPOIS deste script rodar — por isso
// usamos delegação no document para o click (não precisa esperar o
// elemento existir) e um MutationObserver pontual só para sincronizar o
// ícone quando o botão aparecer.
//
// Plotly: paper_bgcolor/plot_bgcolor são "rgba(0,0,0,0)" no Python, então
// o card por trás define a cor de fundo. Mas font/grid/eixo são SVG
// renderizados pelo Plotly e NÃO seguem CSS — precisamos chamar
// Plotly.relayout em cada figura ao trocar de tema (e também quando uma
// figura nova entra no DOM, via MutationObserver).
(function () {
  var STORAGE_KEY = 'hub-theme';
  var ICONE_PARA_DARK = 'bi bi-moon-stars-fill'; // mostrado no modo claro (clique → escuro)
  var ICONE_PARA_LIGHT = 'bi bi-sun-fill';       // mostrado no modo escuro (clique → claro)

  // Paleta de cores para o Plotly por tema. Os valores batem com os
  // design tokens de style.css (--color-text, --color-text-muted,
  // --color-border, --color-surface).
  var PLOTLY_THEMES = {
    light: {
      font: '#212529',
      grid: '#F1F3F5',
      axis: '#DEE2E6',
      hoverBg: '#FFFFFF',
      hoverFont: '#212529',
    },
    dark: {
      font: '#E9ECEF',
      grid: '#2E2E2E',
      axis: '#3A3A3A',
      hoverBg: '#1E1E1E',
      hoverFont: '#E9ECEF',
    },
  };

  function aplicar(tema) {
    document.documentElement.setAttribute('data-theme', tema);
    document.documentElement.setAttribute('data-bs-theme', tema);
    atualizarIcone(tema);
    relayoutPlotly(tema);
  }

  function atualizarIcone(tema) {
    var icone = document.getElementById('theme-toggle-icone');
    if (icone) {
      icone.className = tema === 'dark' ? ICONE_PARA_LIGHT : ICONE_PARA_DARK;
    }
  }

  // Reaplica font/grid/eixos/hover em todos os gráficos Plotly da página.
  // Roda no toggle de tema e também quando uma nova figura aparece (a
  // troca de aba Dashboards↔Visualização recria os Graph). Silenciosa se
  // o Plotly ainda não estiver carregado.
  function relayoutPlotly(tema) {
    if (typeof window === 'undefined' || !window.Plotly) return;
    var t = PLOTLY_THEMES[tema] || PLOTLY_THEMES.light;
    // Atualizações que valem pro gráfico todo (não dependem de eixo).
    var base = {
      // Força os 2 fundos a transparente — o card por trás define a cor.
      // Aplicar no relayout (e não só no Python) garante que figuras que
      // esqueceram de setar (ex.: mapa) ou que voltam ao default sejam
      // pintadas corretamente, e que o toggle de tema reaplique sempre.
      'paper_bgcolor': 'rgba(0,0,0,0)',
      'plot_bgcolor': 'rgba(0,0,0,0)',
      'font.color': t.font,
      'hoverlabel.bgcolor': t.hoverBg,
      'hoverlabel.bordercolor': t.axis,
      'hoverlabel.font.color': t.hoverFont,
      // Títulos dos subplots (annotations) — alinha com a cor base do texto.
      'annotationdefaults.font.color': t.font,
    };
    var plots = document.querySelectorAll('.js-plotly-plot');
    plots.forEach(function (el) {
      var update = {};
      for (var k in base) { update[k] = base[k]; }
      // Recolore TODOS os eixos do gráfico, não só o primeiro. make_subplots
      // (ex.: "Comparativo por placa") cria xaxis, xaxis2…xaxisN e yaxis,
      // yaxis2…yaxisN — antes só xaxis/yaxis era recolorido e os demais
      // subplots ficavam com a grade clara (quase branca) no dark mode.
      var lay = el._fullLayout || el.layout || {};
      var achouEixo = false;
      Object.keys(lay).forEach(function (key) {
        if (/^[xy]axis\d*$/.test(key)) {
          achouEixo = true;
          update[key + '.linecolor'] = t.axis;
          update[key + '.tickcolor'] = t.axis;
          update[key + '.gridcolor'] = t.grid;
        }
      });
      // Fallback: figura sem eixos nomeados ainda (render incompleto).
      if (!achouEixo) {
        update['xaxis.linecolor'] = t.axis;
        update['xaxis.tickcolor'] = t.axis;
        update['xaxis.gridcolor'] = t.grid;
        update['yaxis.linecolor'] = t.axis;
        update['yaxis.tickcolor'] = t.axis;
        update['yaxis.gridcolor'] = t.grid;
      }
      try { window.Plotly.relayout(el, update); } catch (e) { /* ignora */ }
      // Os rótulos de valor das barras usam textfont (propriedade de TRACE,
      // não de layout) — relayout não os alcança. Sem isto, no dark mode os
      // números ficavam escuros sobre fundo escuro. restyle pinta todas as
      // traces; em traces sem texto é inócuo.
      try { window.Plotly.restyle(el, { 'textfont.color': t.font }); } catch (e) { /* ignora */ }
    });
  }

  function temaAtual() {
    return document.documentElement.getAttribute('data-theme') || 'light';
  }

  // Aplica imediatamente — antes do parse do body completar.
  var salvo = localStorage.getItem(STORAGE_KEY);
  var inicial = salvo === 'dark' ? 'dark' : 'light';
  aplicar(inicial);

  // Quando o botão entrar no DOM (Dash renderiza após este script), ajusta
  // o ícone para refletir o tema atual.
  var obsIcone = new MutationObserver(function () {
    if (document.getElementById('theme-toggle-icone')) {
      atualizarIcone(temaAtual());
      obsIcone.disconnect();
    }
  });
  obsIcone.observe(document.documentElement, { childList: true, subtree: true });

  // Quando um gráfico novo entrar no DOM (troca de aba, render do Dash),
  // reaplica o tema corrente. Debounce simples pra não disparar 1 vez por
  // mutação. Mantemos o observer ativo durante toda a vida da página.
  var pendente = null;
  var observados = new WeakSet();
  function agendarRelayout() {
    if (pendente) return;
    pendente = setTimeout(function () {
      pendente = null;
      relayoutPlotly(temaAtual());
    }, 80);
  }
  var obsGrafico = new MutationObserver(function (mutacoes) {
    for (var i = 0; i < mutacoes.length; i++) {
      var m = mutacoes[i];
      for (var j = 0; j < m.addedNodes.length; j++) {
        var n = m.addedNodes[j];
        if (n.nodeType !== 1) continue;
        if (n.classList && n.classList.contains('js-plotly-plot')) {
          if (!observados.has(n)) { observados.add(n); agendarRelayout(); }
        } else if (n.querySelector && n.querySelector('.js-plotly-plot')) {
          agendarRelayout();
        }
      }
    }
  });
  // Aguarda o body existir antes de observar.
  function ligarObsGrafico() {
    if (document.body) {
      obsGrafico.observe(document.body, { childList: true, subtree: true });
    } else {
      setTimeout(ligarObsGrafico, 50);
    }
  }
  ligarObsGrafico();

  // Delegação no document: sobrevive a navegação client-side do Dash sem
  // precisar religar handler a cada mudança de página.
  document.addEventListener('click', function (e) {
    var alvo = e.target;
    if (!alvo || !alvo.closest) return;
    var btn = alvo.closest('#theme-toggle');
    if (!btn) return;
    var atual = temaAtual();
    var novo = atual === 'dark' ? 'light' : 'dark';
    localStorage.setItem(STORAGE_KEY, novo);
    aplicar(novo);
  });
})();
