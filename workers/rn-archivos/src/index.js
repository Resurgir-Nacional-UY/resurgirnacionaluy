// rn-archivos: lectura pública del bucket R2 "rn-archivos".
// Solo GET/HEAD, sin listado de carpetas; admite Range (visores de PDF) y
// validación con ETag. Los nombres son estables, así que se cachea largo salvo
// las miniaturas, que pueden regenerarse con el mismo nombre.
const TIPOS = {
  pdf: "application/pdf", jpg: "image/jpeg", jpeg: "image/jpeg", png: "image/png",
  webp: "image/webp", avif: "image/avif", gif: "image/gif", mp4: "video/mp4", json: "application/json",
};

// /_uso: cuánto ocupa el bucket (lo muestra el editor, admin/espacio.js). Solo totales,
// nunca nombres. Se guarda en el propio bucket y se recalcula como mucho cada 5 minutos,
// para que nadie pueda gastar el cupo de operaciones pidiéndolo sin parar.
const USO = "_uso.json", USO_MS = 5 * 60 * 1000;

async function uso(env) {
  const previo = await env.ARCHIVOS.get(USO);
  if (previo && Date.now() - previo.uploaded.getTime() < USO_MS) return previo.text();
  const d = { total: 0, archivos: 0, pdf: 0, pdfs: 0, miniaturas: 0, imagenes: 0, calculado: new Date().toISOString() };
  let cursor;
  do {
    const r = await env.ARCHIVOS.list({ cursor });
    for (const o of r.objects) {
      if (o.key === USO) continue;
      d.total += o.size; d.archivos++;
      if (o.key.startsWith("biblioteca/")) { d.pdf += o.size; d.pdfs++; }
      else if (o.key.startsWith("og/")) d.miniaturas += o.size;
      else if (o.key.startsWith("media/")) d.imagenes += o.size;
    }
    cursor = r.truncated ? r.cursor : undefined;
  } while (cursor);
  const texto = JSON.stringify(d);
  await env.ARCHIVOS.put(USO, texto, { httpMetadata: { contentType: "application/json" } });
  return texto;
}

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

    if (key === "_uso") {
      return new Response(await uso(env), { headers: {
        "Content-Type": "application/json", "Cache-Control": "no-store",
        "Access-Control-Allow-Origin": "*", "X-Content-Type-Options": "nosniff",
      } });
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
