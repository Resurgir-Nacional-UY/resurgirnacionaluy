/* Botón «📣 Telegram» del editor, solo para administradores.
   Permite, sin entrar a GitHub:
     · anunciar en el canal de Telegram un libro o artículo ya publicado (p. ej. algo que salió
       antes de activar el bot, o para repetir el aviso);
     · probar el bot (comprueba el token, el canal y los chats de los administradores; manda un
       mensaje de prueba por privado y NO publica nada en el canal).
   Lo hace lanzando a mano el workflow «Avisar en Telegram de lo publicado» con la sesión que el
   administrador ya tiene iniciada en el editor. Los secretos del bot nunca llegan al navegador. */
(function () {
  "use strict";
  var REPO = "Resurgir-Nacional-UY/resurgirnacionaluy", FLUJO = "avisar-telegram.yml", RAMA = "main";
  var API = "https://api.github.com/repos/" + REPO;
  var SITIO = "https://resurgirnacionaluy.org/";

  function token() {
    try {
      var u = JSON.parse(localStorage.getItem("sveltia-cms.user") || "null");
      return u && u.token ? u.token : "";
    } catch (e) { return ""; }
  }
  function gh(ruta, opciones) {
    opciones = opciones || {};
    var h = { Accept: "application/vnd.github+json", Authorization: "Bearer " + token() };
    if (opciones.body) h["Content-Type"] = "application/json";
    return fetch(API + ruta, { method: opciones.method || "GET", headers: h, body: opciones.body });
  }

  function el(tag, css, texto) {
    var e = document.createElement(tag);
    if (css) e.style.cssText = css;
    if (texto) e.textContent = texto;
    return e;
  }
  var BTN = "all:unset;cursor:pointer;box-sizing:border-box;text-align:center;padding:7px 11px;border-radius:6px;" +
    "background:#238636;color:#fff;font:600 12px/1.2 system-ui,sans-serif;";
  var BTN2 = BTN.replace("background:#238636", "background:#30363d");

  // ---------- caja flotante (abajo a la derecha; el indicador de espacio está a la izquierda)
  var caja = el("div", "position:fixed;right:12px;bottom:12px;z-index:9999;font:12px/1.4 system-ui,sans-serif;" +
    "color:#e9e6de;background:#161b22;border:1px solid #3a4250;border-radius:8px;box-shadow:0 2px 10px rgba(0,0,0,.35);" +
    "max-width:320px;");
  caja.hidden = true;
  var abrir = el("button", "all:unset;cursor:pointer;display:block;padding:7px 11px;", "📣 Telegram");
  abrir.type = "button";
  abrir.setAttribute("aria-expanded", "false");
  var panel = el("div", "padding:2px 12px 12px;border-top:1px solid #2a313c;display:none;");
  caja.appendChild(abrir); caja.appendChild(panel);
  abrir.addEventListener("click", function () {
    var ver = panel.style.display === "none";
    panel.style.display = ver ? "block" : "none";
    abrir.setAttribute("aria-expanded", String(ver));
    if (ver && !cargado) cargarLista();
  });

  panel.appendChild(el("p", "margin:9px 0 5px;color:#9ba4b1;", "Anunciar en el canal un libro o artículo ya publicado:"));
  var lista = el("select", "width:100%;box-sizing:border-box;padding:6px;border-radius:6px;border:1px solid #3a4250;" +
    "background:#0d1117;color:#e9e6de;font:12px system-ui,sans-serif;");
  lista.appendChild(new Option("Cargando…", ""));
  panel.appendChild(lista);
  var anunciar = el("button", BTN + "margin-top:8px;display:block;width:100%;", "Anunciar en el canal");
  anunciar.type = "button";
  panel.appendChild(anunciar);
  panel.appendChild(el("p", "margin:12px 0 5px;color:#9ba4b1;border-top:1px solid #2a313c;padding-top:10px;",
    "Comprobar que el bot funciona (no publica en el canal; te escribe por privado):"));
  var probar = el("button", BTN2 + "display:block;width:100%;", "Probar el bot");
  probar.type = "button";
  panel.appendChild(probar);
  var estado = el("p", "margin:10px 0 0;min-height:1.4em;");
  estado.setAttribute("role", "status");
  panel.appendChild(estado);

  function decir(txt, color) { estado.textContent = txt; estado.style.color = color || "#e9e6de"; }

  // ---------- lista de libros y artículos
  var cargado = false;
  function opcion(grupo, texto, valor) { grupo.appendChild(new Option(texto, valor)); }
  function cargarLista() {
    cargado = true;
    Promise.all([
      fetch(SITIO + "libros.json", { cache: "no-store" }).then(function (r) { return r.json(); }).catch(function () { return []; }),
      fetch(SITIO + "feed.xml", { cache: "no-store" }).then(function (r) { return r.text(); }).catch(function () { return ""; })
    ]).then(function (r) {
      var libros = (r[0] || []).slice().sort(function (a, b) {
        return String(b.added || "").localeCompare(String(a.added || "")) || String(b.year || "").localeCompare(String(a.year || ""));
      });
      var gl = document.createElement("optgroup"); gl.label = "📖 Libros (los más recientes primero)";
      libros.slice(0, 40).forEach(function (l) { opcion(gl, l.title + (l.author ? " — " + l.author : ""), l.slug + ".html"); });
      var ga = document.createElement("optgroup"); ga.label = "📰 Artículos (los más recientes primero)";
      try {
        var xml = new DOMParser().parseFromString(r[1], "text/xml");
        Array.prototype.slice.call(xml.getElementsByTagName("item"), 0, 40).forEach(function (it) {
          var t = it.getElementsByTagName("title")[0], l = it.getElementsByTagName("link")[0];
          var m = l && /\/([a-z0-9-]+\.html)\s*$/.exec(l.textContent);
          if (t && m) opcion(ga, t.textContent, m[1]);
        });
      } catch (e) { /* sin artículos */ }
      lista.textContent = "";
      lista.appendChild(new Option("Elige una publicación…", ""));
      if (gl.children.length) lista.appendChild(gl);
      if (ga.children.length) lista.appendChild(ga);
    });
  }

  // ---------- lanzar el flujo y seguirlo
  function lanzar(entradas, texto) {
    anunciar.disabled = probar.disabled = true;
    decir("Enviando la orden…");
    var desde = new Date(Date.now() - 20000).toISOString().replace(/\.\d+Z$/, "Z");
    gh("/actions/workflows/" + FLUJO + "/dispatches", { method: "POST", body: JSON.stringify({ ref: RAMA, inputs: entradas }) })
      .then(function (r) {
        if (r.status !== 204) throw new Error(r.status === 403 || r.status === 404 ? "sin permiso" : "HTTP " + r.status);
        decir(texto + " Esperando el resultado…");
        seguir(desde, 0);
      })
      .catch(function (e) {
        anunciar.disabled = probar.disabled = false;
        decir("No se pudo lanzar: " + e.message + ". Cierra sesión y vuelve a entrar al editor, o hazlo desde GitHub → Actions.", "#f85149");
      });
  }
  function seguir(desde, n) {
    if (n > 24) {   // ~2 minutos
      anunciar.disabled = probar.disabled = false;
      decir("Sigue en marcha. Mira el resultado en GitHub → Actions.", "#d29922");
      return;
    }
    setTimeout(function () {
      gh("/actions/workflows/" + FLUJO + "/runs?event=workflow_dispatch&per_page=1&created=%3E%3D" + encodeURIComponent(desde))
        .then(function (r) { return r.json(); })
        .then(function (d) {
          var run = d.workflow_runs && d.workflow_runs[0];
          if (!run || run.status !== "completed") return seguir(desde, n + 1);
          anunciar.disabled = probar.disabled = false;
          if (run.conclusion === "success") decir("✅ Listo. Ya está en Telegram (revisa el canal o tu chat con el bot).", "#3fb950");
          else decir("❌ Falló. Detalles en GitHub → Actions (la página no estaba online, o el bot no está bien configurado).", "#f85149");
        })
        .catch(function () { seguir(desde, n + 1); });
    }, 5000);
  }

  anunciar.addEventListener("click", function () {
    var f = lista.value;
    if (!f) { decir("Elige primero una publicación de la lista.", "#d29922"); return; }
    var nombre = lista.options[lista.selectedIndex].text;
    if (!window.confirm("Se publicará en el canal de Telegram el aviso de:\n\n" + nombre +
      "\n\nSi ya se había anunciado, el aviso saldrá repetido. ¿Continuar?")) return;
    lanzar({ pagina: f }, "Orden enviada.");
  });
  probar.addEventListener("click", function () {
    lanzar({ probar: "true" }, "Orden enviada.");
  });

  // ---------- solo se muestra a administradores con la sesión iniciada
  var comprobado = false;
  function revisar() {
    if (comprobado || !token()) return;
    comprobado = true;
    gh("").then(function (r) { return r.ok ? r.json() : null; }).then(function (d) {
      if (d && d.permissions && d.permissions.admin) caja.hidden = false;
      else if (!d) comprobado = false;   // la consulta falló (sesión caducada, etc.): se reintenta
      // con sesión pero sin permiso de administrador: el botón no se muestra
    }).catch(function () { comprobado = false; });
  }
  function iniciar() {
    document.body.appendChild(caja);
    revisar();
    setInterval(revisar, 4000);   // por si el administrador inicia sesión después de abrir el editor
  }
  if (document.body) iniciar(); else document.addEventListener("DOMContentLoaded", iniciar);
})();
