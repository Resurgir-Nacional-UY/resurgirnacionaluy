/* Vista previa del editor: muestra el artículo o el libro con el aspecto de la web.
   Usa `h` (React.createElement) que Sveltia CMS expone; el estilo está en preview.css.
   Si algo falla, el editor sigue con su vista previa genérica. */
(function () {
  "use strict";
  var CMS = window.CMS, h = window.h;
  // La hoja de estilo vive junto a este script (sirve igual desde /admin/ y /redactores/).
  var base = document.currentScript ? document.currentScript.src.replace(/[^\/]*$/, "") : "";
  if (!CMS || typeof h !== "function") return;

  var MESES = ["enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto",
    "septiembre", "octubre", "noviembre", "diciembre"];

  function dato(entry, campo) {
    try {
      var v = entry.getIn(["data", campo]);
      return v === undefined || v === null ? "" : v;
    } catch (e) {
      return entry && entry.data && entry.data[campo] != null ? entry.data[campo] : "";
    }
  }

  function fechaEs(v) {
    var m = /^(\d{4})-(\d{2})-(\d{2})/.exec(String(v && v.toISOString ? v.toISOString() : v));
    if (!m) return String(v || "");
    return parseInt(m[3], 10) + " de " + MESES[parseInt(m[2], 10) - 1] + " de " + m[1];
  }

  function aviso(entry) {
    var avisos = [];
    if (dato(entry, "draft") === true) {
      avisos.push(h("p", { key: "d", className: "pv-aviso pv-aviso--borrador" },
        "Borrador: no se publica mientras esté marcado como borrador."));
    }
    var pub = String(dato(entry, "publish_on") || "");
    if (pub) {
      avisos.push(h("p", { key: "p", className: "pv-aviso" },
        "Programado: saldrá en la web el " + fechaEs(pub) + (/\d{1,2}:\d{2}/.test(pub) ? " a las " +
          /(\d{1,2}:\d{2})/.exec(pub)[1] : "") + " (hora de Montevideo), cuando se apruebe."));
    }
    return avisos;
  }

  function Articulo(props) {
    var e = props.entry;
    var titulo = dato(e, "title") || "(sin título)";
    var autor = dato(e, "author") || "Resurgir Nacional";
    var tema = dato(e, "tema");
    var resumen = dato(e, "summary");
    var fuente = dato(e, "source_url");
    var linea = [fechaEs(dato(e, "date")), autor].filter(Boolean).join(" · ");
    return h("div", { className: "pv" },
      aviso(e),
      h("article", { className: "pv-doc" },
        h("span", { className: "pv-label" }, "Formación · Artículo"),
        h("h1", null, titulo),
        h("p", { className: "pv-lead" }, linea),
        tema ? h("p", { className: "pv-tema" }, tema) : null,
        h("div", { className: "pv-prose" }, props.widgetFor("body")),
        fuente ? h("p", { className: "pv-fuente" }, "Fuente: ", h("span", null, fuente)) : null),
      h("aside", { className: "pv-listado" },
        h("span", { className: "pv-label" }, "Así saldrá en el listado"),
        h("div", { className: "pv-card" },
          h("strong", null, titulo),
          h("span", { className: "pv-meta" }, linea),
          h("span", { className: "pv-excerpt" }, resumen || "(falta el resumen)"))));
  }

  function Libro(props) {
    var e = props.entry;
    var titulo = dato(e, "title") || "(sin título)";
    var partes = [dato(e, "author"), dato(e, "year"), dato(e, "pages") ? dato(e, "pages") + " páginas" : ""]
      .filter(Boolean).join(" · ");
    var pdf = String(dato(e, "pdf") || dato(e, "pdf_url") || "");
    return h("div", { className: "pv" },
      aviso(e),
      h("article", { className: "pv-doc" },
        h("span", { className: "pv-label" }, "Biblioteca · Libro"),
        h("h1", null, titulo),
        h("p", { className: "pv-lead" }, partes),
        dato(e, "tema") ? h("p", { className: "pv-tema" }, dato(e, "tema")) : null,
        h("div", { className: "pv-prose" },
          h("p", null, dato(e, "summary") || "(falta el resumen)")),
        h("p", { className: "pv-boton" }, pdf ? "Leer / descargar el PDF" : "(falta el PDF)"),
        pdf ? h("p", { className: "pv-fuente" }, "Archivo: ", h("span", null, pdf)) : null));
  }

  try {
    CMS.registerPreviewStyle(base + "preview.css");
    CMS.registerPreviewTemplate("formacion", Articulo);
    CMS.registerPreviewTemplate("biblioteca", Libro);
  } catch (err) {
    if (window.console) console.warn("Vista previa personalizada no disponible:", err);
  }
})();
