/* Indicador de espacio del editor: cuánto lleva ocupado el sitio y cuánto queda.
   GitHub Pages publica sitios de hasta 1 GB y recomienda repositorios de menos de
   1 GB; cada PDF o imagen que se sube cuenta. Los datos salen de la API pública de
   GitHub (se guardan 15 minutos para no gastar el límite de consultas). */
(function () {
  "use strict";
  var LIMITE = 1024 * 1024 * 1024;          // 1 GB
  var AVISO = 0.80, CRITICO = 0.92;          // desde qué proporción se pone ámbar / rojo
  var CACHE_MIN = 15;
  var REPO = "Resurgir-Nacional-UY/resurgirnacionaluy", RAMA = "main";
  var CLAVE = "rn-espacio-v1";

  function mb(b) { return b >= 1073741824 ? (b / 1073741824).toFixed(2).replace(".", ",") + " GB" : Math.round(b / 1048576) + " MB"; }

  function token() {
    // Si el administrador ya inició sesión en el editor, se usa su sesión (límite más alto).
    try {
      var u = JSON.parse(localStorage.getItem("sveltia-cms.user") || "null");
      return u && u.token ? u.token : "";
    } catch (e) { return ""; }
  }

  function api(ruta) {
    var h = { Accept: "application/vnd.github+json" }, t = token();
    if (t) h.Authorization = "Bearer " + t;
    var url = "https://api.github.com/repos/" + REPO + ruta;
    return fetch(url, { headers: h }).then(function (r) {
      if (r.status === 401 && t) return fetch(url, { headers: { Accept: h.Accept } });  // sesión caducada: sin token
      return r;
    }).then(function (r) {
      if (!r.ok) throw new Error("HTTP " + r.status);
      return r.json();
    });
  }

  function medir(forzar) {
    if (!forzar) {
      try {
        var c = JSON.parse(localStorage.getItem(CLAVE) || "null");
        if (c && Date.now() - c.t < CACHE_MIN * 60000) return Promise.resolve(c);
      } catch (e) { /* sin caché */ }
    }
    return Promise.all([api(""), api("/git/trees/" + RAMA + "?recursive=1")]).then(function (r) {
      var sitio = 0, pdf = 0, img = 0;
      (r[1].tree || []).forEach(function (f) {
        if (f.type !== "blob") return;
        sitio += f.size || 0;
        if (/^media\/biblioteca\/.*\.pdf$/i.test(f.path)) pdf += f.size || 0;
        else if (/^media\//.test(f.path)) img += f.size || 0;
      });
      var d = { t: Date.now(), sitio: sitio, pdf: pdf, img: img, repo: (r[0].size || 0) * 1024, parcial: !!r[1].truncated };
      try { localStorage.setItem(CLAVE, JSON.stringify(d)); } catch (e) { /* ignorar */ }
      return d;
    });
  }

  var caja = document.createElement("div");
  caja.setAttribute("role", "status");
  caja.style.cssText = "position:fixed;left:12px;bottom:12px;z-index:9999;font:12px/1.35 system-ui,sans-serif;" +
    "color:#e9e6de;background:#161b22;border:1px solid #3a4250;border-radius:8px;box-shadow:0 2px 10px rgba(0,0,0,.35);" +
    "max-width:290px;";
  var boton = document.createElement("button");
  boton.type = "button";
  boton.style.cssText = "all:unset;cursor:pointer;display:flex;gap:8px;align-items:center;padding:7px 11px;";
  boton.setAttribute("aria-expanded", "false");
  var punto = document.createElement("span");
  punto.style.cssText = "width:9px;height:9px;border-radius:50%;background:#7d8590;flex:none;";
  var resumen = document.createElement("span");
  resumen.textContent = "Calculando espacio…";
  boton.appendChild(punto); boton.appendChild(resumen);
  var detalle = document.createElement("div");
  detalle.hidden = true;
  detalle.style.cssText = "padding:2px 12px 11px;border-top:1px solid #2a313c;";
  caja.appendChild(boton); caja.appendChild(detalle);

  boton.addEventListener("click", function () {
    detalle.hidden = !detalle.hidden;
    boton.setAttribute("aria-expanded", String(!detalle.hidden));
  });

  function fila(a, b) {
    var f = document.createElement("div");
    f.style.cssText = "display:flex;justify-content:space-between;gap:12px;margin-top:5px;";
    var x = document.createElement("span"), y = document.createElement("span");
    x.style.color = "#9ba4b1"; x.textContent = a; y.textContent = b;
    f.appendChild(x); f.appendChild(y);
    return f;
  }

  function pintar(d) {
    var usado = Math.max(d.sitio, d.repo), prop = usado / LIMITE, queda = Math.max(LIMITE - usado, 0);
    var color = prop >= CRITICO ? "#f85149" : prop >= AVISO ? "#d29922" : "#3fb950";
    punto.style.background = color;
    resumen.textContent = "Espacio: quedan " + mb(queda) + " (" + Math.round(prop * 100) + " % usado)";
    detalle.textContent = "";
    var barra = document.createElement("div");
    barra.style.cssText = "height:7px;background:#2a313c;border-radius:4px;margin-top:9px;overflow:hidden;";
    var rel = document.createElement("div");
    rel.style.cssText = "height:100%;width:" + Math.min(prop * 100, 100).toFixed(1) + "%;background:" + color + ";";
    barra.appendChild(rel); detalle.appendChild(barra);
    detalle.appendChild(fila("Sitio publicado", mb(d.sitio) + " de 1 GB"));
    detalle.appendChild(fila("· PDF de la Biblioteca", mb(d.pdf)));
    detalle.appendChild(fila("· Imágenes subidas", mb(d.img)));
    detalle.appendChild(fila("Repositorio (con historial)", mb(d.repo)));
    var nota = document.createElement("p");
    nota.style.cssText = "margin:9px 0 0;color:#9ba4b1;";
    nota.textContent = prop >= AVISO
      ? "Queda poco espacio. Para libros grandes pega el enlace al PDF en vez de subirlo."
      : "Cada PDF o imagen subida cuenta. Un archivo no puede pasar de 60 MB.";
    detalle.appendChild(nota);
    var otra = document.createElement("button");
    otra.type = "button";
    otra.textContent = "Actualizar";
    otra.style.cssText = "all:unset;cursor:pointer;margin-top:8px;color:#58a6ff;text-decoration:underline;";
    otra.addEventListener("click", function () { cargar(true); });
    detalle.appendChild(otra);
    caja.title = "Actualizado " + new Date(d.t).toLocaleTimeString("es-UY", { hour: "2-digit", minute: "2-digit" });
  }

  function cargar(forzar) {
    resumen.textContent = "Calculando espacio…";
    medir(forzar).then(pintar).catch(function () {
      punto.style.background = "#7d8590";
      resumen.textContent = "Espacio: no se pudo consultar";
    });
  }

  function iniciar() { document.body.appendChild(caja); cargar(false); }
  if (document.body) iniciar(); else document.addEventListener("DOMContentLoaded", iniciar);
})();
