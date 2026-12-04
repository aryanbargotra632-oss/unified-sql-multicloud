window.addEventListener("hashchange", App.route);
App.$("menu-toggle").addEventListener("click", () => App.$("sidebar").classList.toggle("open"));
App.route();
App.health();
