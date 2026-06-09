// Auto-refresh dos dashboards a cada 3 horas.
//
// JS estático (servido automaticamente pelo Dash a partir de assets/). Roda
// uma vez no carregamento da página e, a cada 3h, recarrega — apenas se a
// rota atual for de dashboard (/dashboards/...). Não usa callback clientside
// do Dash de propósito: assim não há erro de "namespace/function not a
// function" quando o bundle do dev-reloader fica defasado.
//
// Combinado com o TTL de 3h do cache de banco (data/db_source.py), o reload
// faz a query ser refeita e traz dados novos. É global e não acopla as pages.
(function () {
  var TRES_HORAS_MS = 3 * 60 * 60 * 1000;

  function ehDashboard() {
    return window.location.pathname.indexOf('/dashboards/') === 0;
  }

  setInterval(function () {
    if (ehDashboard()) {
      window.location.reload();
    }
  }, TRES_HORAS_MS);
})();
