/* Indicador de espacio del editor, con los dos lugares donde se guardan los archivos:
   · Cloudflare R2 (10 GB gratis): los PDF de la Biblioteca y las miniaturas de las
     lecturas. El total lo da el worker rn-archivos en /_uso.
   · GitHub Pages (sitio de hasta 1 GB): las páginas y las imágenes subidas. Sale de la
     API pública de GitHub.
   Se guardan 15 minutos para no gastar el límite de consultas. */
(function () {
  "use strict";
  var LIMITE = 1024 * 1024 * 1024;          // 1 GB (GitHub Pages)
  var LIMITE_R2 = 10 * 1000 * 1000 * 1000;   // 10 GB del plan gratuito de Cloudflare R2
  var URL_R2 = "https://rn-archivos.avvedit.workers.dev/_uso";
  var AVISO = 0.80, CRITICO = 0.92;          // desde qué proporción se pone ámbar / rojo
  var CACHE_MIN = 15;
  var REPO = "Resurgir-Nacional-UY/resurgirnacionaluy", RAMA = "main";
  var CLAVE = "rn-espacio-v2";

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
    // Si uno de los dos no responde, se muestra igual el otro.
    var nube = fetch(URL_R2, { cache: "no-store" }).then(function (r) {
      if (!r.ok) throw new Error("HTTP " + r.status);
      return r.json();
    }).catch(function () { return null; });
    var web = Promise.all([api(""), api("/git/trees/" + RAMA + "?recursive=1")]).catch(function () { return null; });
    return Promise.all([web, nube]).then(function (dos) {
      var r = dos[0], r2 = dos[1];
      if (!r && !r2) throw new Error("sin datos");
      if (!r) return { t: Date.now(), web: false, r2: r2 };
      var sitio = 0, img = 0;
      (r[1].tree || []).forEach(function (f) {
        if (f.type !== "blob") return;
        sitio += f.size || 0;
        if (/^media\//.test(f.path)) img += f.size || 0;
      });
      var d = { t: Date.now(), web: true, sitio: sitio, img: img, repo: (r[0].size || 0) * 1024, r2: r2 };
      if (r2) try { localStorage.setItem(CLAVE, JSON.stringify(d)); } catch (e) { /* ignorar */ }
      return d;
    });
  }

  var caja = document.createElement("div");
  caja.setAttribute("role", "status");
  caja.style.cssText = "position:fixed;left:12px;bottom:12px;z-index:9999;font:12px/1.35 system-ui,sans-serif;" +
    "color:#e9e6de;background:#161b22;border:1px solid #3a4250;border-radius:8px;box-shadow:0 2px 10px rgba(0,0,0,.35);" +
    "max-width:310px;";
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

  function color(prop) { return prop >= CRITICO ? "#f85149" : prop >= AVISO ? "#d29922" : "#3fb950"; }

  // Un bloque por lugar: título, lo que queda, barra y desglose.
  function bloque(titulo, usado, limite, textoLimite, filas) {
    var b = document.createElement("div"), prop = usado / limite;
    b.style.cssText = "margin-top:11px;";
    var h = fila(titulo, "quedan " + gb(Math.max(limite - usado, 0)));
    h.firstChild.style.cssText = "color:#e9e6de;font-weight:600;";
    h.lastChild.style.cssText = "font-weight:600;color:" + color(prop) + ";";
    b.appendChild(h);
    var barra = document.createElement("div"), rel = document.createElement("div");
    barra.style.cssText = "height:7px;background:#2a313c;border-radius:4px;margin-top:6px;overflow:hidden;";
    rel.style.cssText = "height:100%;min-width:3px;width:" + Math.min(prop * 100, 100).toFixed(1) + "%;background:" + color(prop) + ";";
    barra.appendChild(rel); b.appendChild(barra);
    b.appendChild(fila("Usado", mb(usado) + " de " + textoLimite));
    filas.forEach(function (f) { b.appendChild(fila(f[0], f[1])); });
    return b;
  }

  function gb(b) { return b >= 1e9 ? (b / 1e9).toFixed(1).replace(".", ",") + " GB" : mb(b); }

  function aviso(texto) {
    var n = document.createElement("p");
    n.style.cssText = "margin:11px 0 0;color:#9ba4b1;";
    n.textContent = texto;
    return n;
  }

  function pintar(d) {
    var pWeb = d.web ? d.sitio / LIMITE : 0, pR2 = d.r2 ? d.r2.total / LIMITE_R2 : 0;
    punto.style.background = d.web && d.r2 ? color(Math.max(pWeb, pR2)) : "#d29922";
    resumen.textContent = "Quedan · PDF: " + (d.r2 ? gb(Math.max(LIMITE_R2 - d.r2.total, 0)) : "sin datos") +
      " · Web: " + (d.web ? gb(Math.max(LIMITE - d.sitio, 0)) : "sin datos");
    detalle.textContent = "";
    detalle.appendChild(d.r2
      ? bloque("PDF y miniaturas (Cloudflare)", d.r2.total, LIMITE_R2, "10 GB", [
        ["· PDF de la Biblioteca (" + d.r2.pdfs + ")", mb(d.r2.pdf)],
        ["· Miniaturas de lecturas", mb(d.r2.miniaturas)]])
      : aviso("Cloudflare no respondió: no se sabe cuánto queda para los PDF."));
    detalle.appendChild(d.web
      ? bloque("Páginas e imágenes (GitHub)", d.sitio, LIMITE, "1 GB", [
        ["· Imágenes subidas", mb(d.img)],
        ["Repositorio con historial", mb(d.repo)]])
      : aviso("GitHub no respondió: no se sabe cuánto queda para la web."));
    detalle.appendChild(aviso(Math.max(pWeb, pR2) >= AVISO
      ? "Queda poco espacio. Para libros grandes pega el enlace al PDF en vez de subirlo."
      : "Los PDF que subas pasan solos a Cloudflare en unos minutos. Un archivo no puede pasar de 60 MB."));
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
