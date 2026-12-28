// rn-archivos: lectura pública del bucket R2 "rn-archivos".
// Solo GET/HEAD, sin listado de carpetas; admite Range (visores de PDF) y
// validación con ETag. Los nombres son estables, así que se cachea largo salvo
// las miniaturas, que pueden regenerarse con el mismo nombre.
const TIPOS = {
  pdf: "application/pdf", jpg: "image/jpeg", jpeg: "image/jpeg", png: "image/png",
  webp: "image/webp", avif: "image/avif", mp4: "video/mp4", json: "application/json",
};

export default {
  async fetch(request, env) {
    if (request.method !== "GET" && request.method !== "HEAD") {
      return new Response("Método no permitido", { status: 405, headers: { Allow: "GET, HEAD" } });
    }
    const url = new URL(request.url);
    let key;
    try { key = decodeURIComponent(url.pathname.slice(1)); } catch { key = ""; }
    if (!key || key.endsWith("/") || key.includes("..")) {
      return new Response("No encontrado", { status: 404 });
    }

    const obj = request.method === "HEAD"
      ? await env.ARCHIVOS.head(key)
      : await env.ARCHIVOS.get(key, { range: request.headers, onlyIf: request.headers });
    if (!obj) return new Response("No encontrado", { status: 404 });

    const h = new Headers();
    obj.writeHttpMetadata(h);
    const ext = key.split(".").pop().toLowerCase();
    if (!h.get("Content-Type") && TIPOS[ext]) h.set("Content-Type", TIPOS[ext]);
    h.set("ETag", obj.httpEtag);
    h.set("Accept-Ranges", "bytes");
    h.set("Access-Control-Allow-Origin", "*");
    h.set("X-Content-Type-Options", "nosniff");
    h.set("Cache-Control", key.startsWith("og/")
      ? "public, max-age=86400"
      : "public, max-age=604800, stale-while-revalidate=86400");
    if (ext === "pdf") {
      // filename solo admite ASCII; el nombre con tildes va en filename* (RFC 5987).
      const nombre = key.split("/").pop();
      const ascii = nombre.normalize("NFD").replace(/[\u0300-\u036f]/g, "").replace(/[^\x20-\x7e]|["\\]/g, "_");
      const utf8 = encodeURIComponent(nombre).replace(/['()*]/g, (c) => "%" + c.charCodeAt(0).toString(16).toUpperCase());
      h.set("Content-Disposition", `inline; filename="${ascii}"; filename*=UTF-8''${utf8}`);
    }

    if (request.method === "HEAD") {
      h.set("Content-Length", String(obj.size));
      return new Response(null, { headers: h });
    }
    if (!("body" in obj) || obj.body === undefined) {
      return new Response(null, { status: 304, headers: h }); // onlyIf no se cumplió
    }
    let status = 200;
    if (request.headers.has("Range") && obj.range) {
      const off = obj.range.offset ?? (obj.size - obj.range.suffix);
      const len = obj.range.length ?? (obj.size - off);
      h.set("Content-Range", `bytes ${off}-${off + len - 1}/${obj.size}`);
      h.set("Content-Length", String(len));
      status = 206;
    }
    return new Response(obj.body, { status, headers: h });
  },
};
