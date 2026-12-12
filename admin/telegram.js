/* Botón «📣 Telegram» del editor, solo para administradores.
   Permite, sin entrar a GitHub:
     · anunciar en el canal de Telegram un libro o artículo ya publicado (p. ej. algo que salió
       antes de activar el bot, o para repetir el aviso);
     · probar el bot (comprueba el token, el canal y los chats de los administradores; manda un
       mensaje de prueba por privado y NO publica nada en el canal);
     · pausar y reactivar el bot (guarda {"pausado": true|false} en telegram-pausa.json; con el bot
       en pausa los scripts no envían nada y lo que ocurra mientras tanto no se anuncia al reactivar).
     · mostrar qué publicaciones ya se anunciaron (telegram-anunciadas.json, que escribe el flujo):
       marca con ✅ las de la lista, avisa antes de repetir y enseña los últimos anuncios.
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
    if (ver) { leerPausa(); leerRegistro(); }
  });

  // ---------- interruptor: pausar / reactivar el bot
  var filaBot = el("div", "display:flex;align-items:center;gap:8px;justify-content:space-between;margin:10px 0 2px;");
  var textoBot = el("span", "font-weight:600;", "Bot: comprobando…");
  var interruptor = el("button", BTN2, "…");
  interruptor.type = "button";
  interruptor.disabled = true;
  filaBot.appendChild(textoBot); filaBot.appendChild(interruptor);
  panel.appendChild(filaBot);
  var notaBot = el("p", "margin:2px 0 6px;color:#9ba4b1;font-size:11px;", "");
  panel.appendChild(notaBot);

  panel.appendChild(el("p", "margin:9px 0 5px;color:#9ba4b1;border-top:1px solid #2a313c;padding-top:10px;", "Anunciar en el canal un libro o artículo ya publicado:"));
  var CAMPO = "width:100%;box-sizing:border-box;padding:6px;border-radius:6px;border:1px solid #3a4250;" +
    "background:#0d1117;color:#e9e6de;font:12px system-ui,sans-serif;";
  var buscador = el("input", CAMPO + "margin-bottom:6px;");
  buscador.type = "search";
  buscador.placeholder = "🔍 Buscar por título o autor…";
  buscador.setAttribute("aria-label", "Buscar una publicación por título o autor");
  buscador.autocomplete = "off";
  panel.appendChild(buscador);
  var lista = el("select", CAMPO);
  lista.setAttribute("aria-label", "Publicación para anunciar");
  lista.appendChild(new Option("Cargando…", ""));
  panel.appendChild(lista);
  var cuenta = el("p", "margin:4px 0 0;color:#9ba4b1;font-size:11px;min-height:1.3em;");
  cuenta.setAttribute("aria-live", "polite");
  panel.appendChild(cuenta);
  var aviso = el("p", "margin:6px 0 0;font-weight:600;color:#d29922;");
  aviso.setAttribute("aria-live", "polite");
  panel.appendChild(aviso);
  var anunciar = el("button", BTN + "margin-top:8px;display:block;width:100%;", "Anunciar en el canal");
  anunciar.type = "button";
  panel.appendChild(anunciar);
  var regTit = el("p", "margin:12px 0 4px;color:#9ba4b1;border-top:1px solid #2a313c;padding-top:10px;", "Últimos anuncios en el canal:");
  panel.appendChild(regTit);
  var regLista = el("ul", "margin:0;padding:0;list-style:none;font-size:11px;color:#c9d1d9;max-height:130px;overflow:auto;");
  panel.appendChild(regLista);
  panel.appendChild(el("p", "margin:12px 0 5px;color:#9ba4b1;border-top:1px solid #2a313c;padding-top:10px;",
    "Comprobar que el bot funciona (no publica en el canal; te escribe por privado):"));
  var probar = el("button", BTN2 + "display:block;width:100%;", "Probar el bot");
  probar.type = "button";
  panel.appendChild(probar);
  var estado = el("p", "margin:10px 0 0;min-height:1.4em;");
  estado.setAttribute("role", "status");
  panel.appendChild(estado);

  function decir(txt, color) { estado.textContent = txt; estado.style.color = color || "#e9e6de"; }

  // ---------- pausa del bot (archivo telegram-pausa.json en la rama principal)
  var RUTA_PAUSA = "/contents/telegram-pausa.json";
  var pausa = { pausado: false, sha: null, listo: false };
  function pintarPausa() {
    textoBot.textContent = pausa.pausado ? "Bot: ⏸ en pausa" : "Bot: ✅ activo";
    textoBot.style.color = pausa.pausado ? "#d29922" : "#3fb950";
    interruptor.textContent = pausa.pausado ? "Reactivar" : "Pausar";
    interruptor.style.background = pausa.pausado ? "#238636" : "#9e6a03";
    interruptor.disabled = !pausa.listo;
    notaBot.textContent = pausa.pausado
      ? "No envía nada (ni al canal ni por privado). Lo que pase mientras tanto no se anunciará al reactivar."
      : "Publica avisos solo, copia para WhatsApp y reenvía lo que le mandéis.";
    abrir.textContent = pausa.pausado ? "📣 Telegram ⏸" : "📣 Telegram";
    anunciar.disabled = pausa.pausado;
    if (pausa.pausado) decir("El bot está en pausa: reactívalo para anunciar algo.", "#d29922");
  }
  function leerPausa() {
    return gh(RUTA_PAUSA + "?ref=" + RAMA + "&t=" + Date.now()).then(function (r) {
      if (r.status === 404) return { pausado: false, sha: null };
      if (!r.ok) throw new Error("HTTP " + r.status);
      return r.json().then(function (d) {
        var v = {};
        try { v = JSON.parse(decodeURIComponent(escape(atob(String(d.content || "").replace(/\s/g, ""))))); } catch (e) { /* vacío */ }
        return { pausado: !!v.pausado, sha: d.sha };
      });
    }).then(function (v) {
      pausa.pausado = v.pausado; pausa.sha = v.sha; pausa.listo = true; pintarPausa();
    }).catch(function () {
      textoBot.textContent = "Bot: no se pudo comprobar"; textoBot.style.color = "#d29922";
    });
  }
  function ponerPausa(valor) {
    interruptor.disabled = true;
    decir(valor ? "Pausando el bot…" : "Reactivando el bot…");
    var cuerpo = {
      message: (valor ? "Telegram: pausar el bot" : "Telegram: reactivar el bot") + " desde el panel [skip ci]",
      content: btoa(unescape(encodeURIComponent(JSON.stringify({ pausado: valor }, null, 1) + "\n"))),
      branch: RAMA
    };
    if (pausa.sha) cuerpo.sha = pausa.sha;
    gh(RUTA_PAUSA, { method: "PUT", body: JSON.stringify(cuerpo) }).then(function (r) {
      if (!r.ok) throw new Error(r.status === 403 || r.status === 404 ? "sin permiso" : r.status === 409 || r.status === 422 ? "otro cambio a la vez; inténtalo de nuevo" : "HTTP " + r.status);
      return r.json();
    }).then(function (d) {
      pausa.pausado = valor; pausa.sha = d.content && d.content.sha;
      pintarPausa();
      decir(valor ? "⏸ Bot en pausa. En la próxima comprobación (≤5 min) ya no enviará nada." : "✅ Bot reactivado. Solo avisará de lo que se publique desde ahora.", valor ? "#d29922" : "#3fb950");
    }).catch(function (e) {
      leerPausa();
      decir("No se pudo cambiar: " + e.message + ". Cierra sesión y vuelve a entrar al editor, o hazlo desde GitHub.", "#f85149");
    });
  }
  interruptor.addEventListener("click", function () {
    if (!pausa.listo) return;
    var nuevo = !pausa.pausado;
    if (nuevo && !window.confirm("Se pausará el bot de Telegram: dejará de publicar avisos, de mandar copias para WhatsApp y de reenviar lo que le escribáis. ¿Pausar?")) return;
    ponerPausa(nuevo);
  });

  // ---------- registro de lo ya anunciado (telegram-anunciadas.json)
  var RUTA_REG = "/contents/telegram-anunciadas.json";
  var anunciadas = {}, regListo = false;
  function fechaCorta(iso) {
    try {
      return new Date(iso).toLocaleString("es-UY", { timeZone: "America/Montevideo", day: "numeric", month: "numeric",
        year: "numeric", hour: "2-digit", minute: "2-digit", hour12: false });
    } catch (e) { return iso; }
  }
  function leerRegistro() {
    return gh(RUTA_REG + "?ref=" + RAMA + "&t=" + Date.now()).then(function (r) {
      if (r.status === 404) return {};
      if (!r.ok) throw new Error("HTTP " + r.status);
      return r.json().then(function (d) {
        try { return JSON.parse(decodeURIComponent(escape(atob(String(d.content || "").replace(/\s/g, ""))))) || {}; }
        catch (e) { return {}; }
      });
    }).then(function (d) {
      anunciadas = d; regListo = true; pintarRegistro(); if (cargado) pintarLista(); mostrarAviso();
    }).catch(function () {
      regListo = false; regLista.textContent = ""; regLista.appendChild(el("li", "color:#d29922;", "No se pudo leer el registro."));
    });
  }
  function tituloDe(f) {
    var it = libros.concat(articulos).filter(function (x) { return x.valor === f; })[0];
    return (anunciadas[f] && anunciadas[f].titulo) || (it && it.texto) || f;
  }
  function pintarRegistro() {
    regLista.textContent = "";
    var claves = Object.keys(anunciadas).sort(function (a, b) {
      return String(anunciadas[b].cuando).localeCompare(String(anunciadas[a].cuando));
    });
    if (!claves.length) {
      regLista.appendChild(el("li", "color:#9ba4b1;", "Aún no hay anuncios registrados. (Los de antes de esta función no figuran.)"));
      return;
    }
    claves.slice(0, 8).forEach(function (f) {
      var li = el("li", "padding:3px 0;border-bottom:1px solid #21262d;");
      li.appendChild(el("span", "color:#3fb950;", "✅ "));
      li.appendChild(el("span", "color:#9ba4b1;", fechaCorta(anunciadas[f].cuando) + " — "));
      li.appendChild(document.createTextNode(tituloDe(f)));
      regLista.appendChild(li);
    });
  }
  function mostrarAviso() {
    var f = lista.value, a = f && anunciadas[f];
    aviso.textContent = a ? "✅ Ya anunciado el " + fechaCorta(a.cuando) + ". Si lo vuelves a anunciar, saldrá repetido." : "";
  }
  lista.addEventListener("change", mostrarAviso);

  // ---------- lista de libros y artículos, con buscador
  // Sin búsqueda se ven los 40 más recientes de cada tipo; al escribir se busca entre todos.
  var cargado = false, libros = [], articulos = [];
  var MAX = 40;
  function normal(t) {
    return String(t || "").toLowerCase().normalize("NFD").replace(/[\u0300-\u036f]/g, "");
  }
  function coincide(item, palabras) {
    return palabras.every(function (p) { return item.clave.indexOf(p) !== -1; });
  }
  function pintarLista() {
    var elegido = lista.value;
    var palabras = normal(buscador.value).split(/\s+/).filter(Boolean);
    var buscando = palabras.length > 0;
    function filtrar(arr) {
      return buscando ? arr.filter(function (it) { return coincide(it, palabras); }) : arr.slice(0, MAX);
    }
    var ls = filtrar(libros), as = filtrar(articulos);
    lista.textContent = "";
    var total = ls.length + as.length;
    lista.appendChild(new Option(buscando ? (total ? "Elige entre los resultados…" : "Nada coincide con la búsqueda") : "Elige una publicación…", ""));
    function grupo(etiqueta, arr) {
      if (!arr.length) return;
      var g = document.createElement("optgroup"); g.label = etiqueta;
      arr.forEach(function (it) { g.appendChild(new Option((anunciadas[it.valor] ? "✅ " : "") + it.texto, it.valor)); });
      lista.appendChild(g);
    }
    grupo(buscando ? "📖 Libros" : "📖 Libros (los más recientes primero)", ls);
    grupo(buscando ? "📰 Artículos" : "📰 Artículos (los más recientes primero)", as);
    // conservar lo elegido si sigue en la lista; si la búsqueda deja un solo resultado, elegirlo
    var sigue = ls.concat(as).some(function (it) { return it.valor === elegido; });
    if (sigue) lista.value = elegido;
    else if (buscando && total === 1) lista.value = (ls[0] || as[0]).valor;
    else lista.value = "";
    mostrarAviso();
    if (!cargado) cuenta.textContent = "";
    else if (buscando) cuenta.textContent = total ? total + (total === 1 ? " resultado" : " resultados") : "Sin resultados. Prueba con otra palabra.";
    else cuenta.textContent = "Mostrando las más recientes de " + (libros.length + articulos.length) + ". Escribe arriba para buscar entre todas.";
  }
  buscador.addEventListener("input", pintarLista);
  buscador.addEventListener("keydown", function (e) {
    if (e.key !== "Enter") return;
    e.preventDefault();
    if (!lista.value && lista.options.length > 1) {   // Enter: elegir el primer resultado
      for (var k = 1; k < lista.options.length; k++) { if (lista.options[k].value) { lista.selectedIndex = k; break; } }
    }
    if (lista.value) anunciar.focus();
  });
  function cargarLista() {
    cargado = true;
    Promise.all([
      fetch(SITIO + "libros.json", { cache: "no-store" }).then(function (r) { return r.json(); }).catch(function () { return []; }),
      fetch(SITIO + "feed.xml", { cache: "no-store" }).then(function (r) { return r.text(); }).catch(function () { return ""; })
    ]).then(function (r) {
      libros = (r[0] || []).slice().sort(function (a, b) {
        return String(b.added || "").localeCompare(String(a.added || "")) || String(b.year || "").localeCompare(String(a.year || ""));
      }).map(function (l) {
        var texto = l.title + (l.author ? " — " + l.author : "");
        return { texto: texto, valor: l.slug + ".html", clave: normal(texto) };
      });
      articulos = [];
      try {
        var xml = new DOMParser().parseFromString(r[1], "text/xml");
        Array.prototype.slice.call(xml.getElementsByTagName("item")).forEach(function (it) {
          var t = it.getElementsByTagName("title")[0], l = it.getElementsByTagName("link")[0];
          var m = l && /\/([a-z0-9-]+\.html)\s*$/.exec(l.textContent);
          if (!t || !m) return;
          articulos.push({ texto: t.textContent, valor: m[1], clave: normal(t.textContent + " " + m[1].replace(/-/g, " ")) });
        });
      } catch (e) { /* sin artículos */ }
      pintarLista(); pintarRegistro();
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
          if (run.conclusion === "success") { decir("✅ Listo. Ya está en Telegram (revisa el canal o tu chat con el bot).", "#3fb950"); leerRegistro(); }
          else decir("❌ Falló. Detalles en GitHub → Actions (la página no estaba online, o el bot no está bien configurado).", "#f85149");
        })
        .catch(function () { seguir(desde, n + 1); });
    }, 5000);
  }

  anunciar.addEventListener("click", function () {
    if (pausa.pausado) { decir("El bot está en pausa: reactívalo para anunciar algo.", "#d29922"); return; }
    var f = lista.value;
    if (!f) { decir("Elige primero una publicación de la lista.", "#d29922"); return; }
    var nombre = lista.options[lista.selectedIndex].text.replace(/^✅ /, "");
    if (!regListo) { decir("Espera un momento: estoy comprobando qué se anunció ya.", "#d29922"); leerRegistro(); return; }
    var a = anunciadas[f], txt;
    if (a) {
      var hace = (Date.now() - new Date(a.cuando).getTime()) / 60000;
      if (hace < 10) { decir("Esto se anunció hace menos de 10 minutos (" + fechaCorta(a.cuando) + "). No hace falta repetirlo.", "#d29922"); return; }
      txt = "⚠️ YA SE ANUNCIÓ el " + fechaCorta(a.cuando) + ":\n\n" + nombre + "\n\nSi continúas, el aviso saldrá REPETIDO en el canal. ¿Anunciar otra vez?";
    } else {
      txt = "Se publicará en el canal de Telegram el aviso de:\n\n" + nombre + "\n\n(Antes de esta función no se guardaba qué se anunció: si ya salió antes, saldrá repetido.) ¿Continuar?";
    }
    if (!window.confirm(txt)) return;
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
      if (d && d.permissions && d.permissions.admin) { caja.hidden = false; leerPausa(); }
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
