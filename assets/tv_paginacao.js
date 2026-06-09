// Paginação/rotação das "telas" do modo TV (aba Visualização).
//
// Estrutura no DOM (gerada por base_operacao.default_tv_renderer e pelo
// _tv_view do Rastreadores):
//   <div class="dashboard-tv-pages" data-tv-rotate-secs="15">
//       <div class="tv-page tv-page-active"> ...gráficos... </div>
//       <div class="tv-page"> ...gráficos... </div>
//   </div>
//   <div class="dashboard-tv-nav">
//       <button class="tv-nav-btn tv-nav-prev">…</button>
//       <div class="tv-nav-dots"><button class="tv-nav-dot" data-tv-goto="0">…</div>
//       <button class="tv-nav-btn tv-nav-next">…</button>
//       <button class="tv-nav-btn tv-nav-play">…</button>
//       <div class="tv-rotate-bar"><div class="tv-rotate-fill"></div></div>
//   </div>
//
// JS estático global (mesmo padrão de theme.js/auto_refresh.js) — não usa
// callback do Dash. Conteúdo do TV é injetado por callback ao ativar a aba
// e a cada filtro, então re-inicializamos via MutationObserver. Plotly mede
// largura no evento 'resize': ao trocar de tela disparamos 'resize' pros
// gráficos da página recém-exibida (estavam display:none, largura 0).
//
// Rotação: setTimeout RESSINCRONIZADO a cada troca (não setInterval) — assim
// navegar manualmente reinicia a contagem e a barra de progresso fica em
// sincronia com o flip. Independe de animação CSS, então funciona mesmo com
// prefers-reduced-motion (aí a barra não anima, mas a rotação continua).
(function () {
    "use strict";

    function paginas(container) {
        return Array.prototype.slice.call(
            container.querySelectorAll(":scope > .tv-page")
        );
    }

    // A barra de navegação é irmã do .dashboard-tv-pages (mesmo pai).
    function nav(container) {
        var pai = container.parentElement;
        return pai ? pai.querySelector(".dashboard-tv-nav") : null;
    }

    function fillBarra(container) {
        var barra = nav(container);
        return barra ? barra.querySelector(".tv-rotate-fill") : null;
    }

    // Plotly só recalcula largura no resize; a página recém-mostrada estava
    // com largura 0. Alguns ticks cobrem a transição do CSS.
    function ajustarGraficos() {
        [60, 300, 700].forEach(function (d) {
            setTimeout(function () {
                window.dispatchEvent(new Event("resize"));
            }, d);
        });
    }

    function limparTimer(container) {
        if (container._tvTimer) {
            clearTimeout(container._tvTimer);
            container._tvTimer = null;
        }
    }

    function agendar(container) {
        limparTimer(container);
        if (container._tvPausado || container._tvHover) return;
        if (paginas(container).length < 2) return;
        var secs = container._tvSecs || 15;
        container._tvTimer = setTimeout(function () {
            if (!document.contains(container)) return;
            mostrar(container, (container._tvIdx || 0) + 1);
        }, secs * 1000);
    }

    // Reinicia o ciclo da tela atual: barra 0→100% no intervalo + reagenda o
    // próximo flip. Chamado ao trocar de tela e ao retomar (pausa/hover).
    function reiniciarCiclo(container) {
        var fill = fillBarra(container);
        var secs = container._tvSecs || 15;
        var rodando = paginas(container).length > 1
            && !container._tvPausado && !container._tvHover;
        if (fill) {
            fill.style.transition = "none";
            fill.style.width = "0%";
            void fill.offsetWidth; // força reflow pra resetar a transição
            if (rodando) {
                fill.style.transition = "width " + secs + "s linear";
                fill.style.width = "100%";
            }
        }
        agendar(container);
    }

    function congelarBarra(container) {
        var fill = fillBarra(container);
        if (!fill) return;
        var w = window.getComputedStyle(fill).width; // largura atual em px
        fill.style.transition = "none";
        fill.style.width = w;
    }

    function mostrar(container, idx) {
        var ps = paginas(container);
        if (!ps.length) return;
        idx = ((idx % ps.length) + ps.length) % ps.length; // wrap nos 2 sentidos
        ps.forEach(function (pg, i) {
            pg.classList.toggle("tv-page-active", i === idx);
        });
        var barra = nav(container);
        if (barra) {
            var dots = barra.querySelectorAll(".tv-nav-dot");
            Array.prototype.forEach.call(dots, function (dot, i) {
                dot.classList.toggle("tv-nav-dot-active", i === idx);
            });
        }
        // Mural do grupo: cada tela carrega data-tv-titulo (o nome do painel).
        // Atualiza o título no topo (dashboard-tv-op-nome) pra dizer qual dash
        // está na tela. Páginas sem data-tv-titulo (TV de op única) não mexem.
        var titulo = ps[idx] && ps[idx].getAttribute("data-tv-titulo");
        if (titulo) {
            var elNome = document.querySelector(".dashboard-tv-op-nome");
            if (elNome) elNome.textContent = titulo;
        }
        container._tvIdx = idx;
        ajustarGraficos();
        reiniciarCiclo(container);
    }

    function pausar(container, pausado) {
        container._tvPausado = pausado;
        var barra = nav(container);
        if (barra) {
            var btn = barra.querySelector(".tv-nav-play");
            if (btn) {
                var icone = btn.querySelector("i");
                if (icone) {
                    icone.className = pausado ? "bi bi-play-fill" : "bi bi-pause-fill";
                }
                btn.setAttribute(
                    "title",
                    pausado ? "Retomar rotação automática" : "Pausar rotação automática"
                );
            }
        }
        if (pausado) {
            limparTimer(container);
            congelarBarra(container);
        } else {
            reiniciarCiclo(container);
        }
    }

    function init(container) {
        if (container._tvInit) return;
        container._tvInit = true;
        container._tvIdx = 0;
        container._tvPausado = false;
        container._tvHover = false;

        var secs = parseInt(container.getAttribute("data-tv-rotate-secs"), 10);
        if (!secs || secs < 3) secs = 15;
        container._tvSecs = secs;

        // Pausa enquanto o mouse está sobre a área (alguém olhando de perto).
        container.addEventListener("mouseenter", function () {
            container._tvHover = true;
            limparTimer(container);
            congelarBarra(container);
        });
        container.addEventListener("mouseleave", function () {
            container._tvHover = false;
            if (!container._tvPausado) reiniciarCiclo(container);
        });

        mostrar(container, 0);
    }

    // Container visível atual (a aba TV ativa). offsetParent null = oculto.
    function containerVisivel() {
        var conts = document.querySelectorAll(".dashboard-tv-pages");
        var alvo = null;
        Array.prototype.forEach.call(conts, function (c) {
            if (c.offsetParent !== null) alvo = c;
        });
        return alvo;
    }

    // Cliques de navegação por delegação (sobrevivem a re-renders do Dash).
    document.addEventListener("click", function (e) {
        if (!e.target.closest) return;
        var alvo = e.target.closest(".dashboard-tv-nav button");
        if (!alvo) return;
        var barra = alvo.closest(".dashboard-tv-nav");
        var wrapper = barra && barra.parentElement;
        var container = wrapper && wrapper.querySelector(".dashboard-tv-pages");
        if (!container) return;

        if (alvo.classList.contains("tv-nav-prev")) {
            mostrar(container, (container._tvIdx || 0) - 1);
        } else if (alvo.classList.contains("tv-nav-next")) {
            mostrar(container, (container._tvIdx || 0) + 1);
        } else if (alvo.classList.contains("tv-nav-play")) {
            pausar(container, !container._tvPausado);
        } else if (alvo.classList.contains("tv-nav-dot")) {
            var idx = parseInt(alvo.getAttribute("data-tv-goto"), 10);
            if (!isNaN(idx)) mostrar(container, idx);
        }
    });

    // Teclado no modo TV: ←/→ trocam de tela, espaço pausa/retoma. Só age em
    // tela cheia (body.tv-mode-active) pra não sequestrar teclas no resto.
    // Escape (sair do TV) já é tratado em base_operacao/_JS_TV_MODE.
    document.addEventListener("keydown", function (e) {
        if (!document.body || !document.body.classList.contains("tv-mode-active")) return;
        var container = containerVisivel();
        if (!container) return;
        if (e.key === "ArrowRight") {
            e.preventDefault();
            mostrar(container, (container._tvIdx || 0) + 1);
        } else if (e.key === "ArrowLeft") {
            e.preventDefault();
            mostrar(container, (container._tvIdx || 0) - 1);
        } else if (e.key === " " || e.key === "Spacebar") {
            e.preventDefault();
            pausar(container, !container._tvPausado);
        }
    });

    function scan() {
        var nodes = document.querySelectorAll(".dashboard-tv-pages");
        Array.prototype.forEach.call(nodes, init);
    }

    // O modo TV é injetado depois (callback Dash) — observa o DOM e
    // inicializa qualquer .dashboard-tv-pages que apareça.
    var obs = new MutationObserver(function (muts) {
        for (var i = 0; i < muts.length; i++) {
            if (muts[i].addedNodes && muts[i].addedNodes.length) {
                scan();
                break;
            }
        }
    });

    function start() {
        scan();
        if (document.body) {
            obs.observe(document.body, { childList: true, subtree: true });
        }
    }

    if (document.readyState === "loading") {
        document.addEventListener("DOMContentLoaded", start);
    } else {
        start();
    }
})();
