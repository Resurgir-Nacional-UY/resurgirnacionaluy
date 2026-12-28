# Editor de Formación (CMS)

Permite que **usuarios autorizados** publiquen artículos en la sección
*Formación* sin tocar código ni Git. Cada artículo es un archivo Markdown en
`content/formacion/`; un workflow de GitHub Actions lo convierte en página
(`/<slug>.html`) y actualiza el listado de `formacion.html`.

**Con revisión:** al guardar en el editor se abre un *Pull Request*. El artículo
se publica recién cuando alguien con permiso lo aprueba (merge).

---

## Puesta en marcha (una sola vez)

### 1. ¿Quién puede publicar?
El repo vive en la organización **Resurgir-Nacional-UY**. Cada redactor se
agrega al equipo **`redactores`** (`github.com/orgs/Resurgir-Nacional-UY/teams/redactores`
→ *Add a member*), que ya tiene permiso **Write** sobre el repo. Cada persona
necesita cuenta de GitHub.
Para exigir aprobación de un tercero: `Settings › Branches › Add branch
protection rule` sobre `main` → *Require a pull request before merging* +
*Require approvals: 1*. **OJO:** eso rompe el `git push` a `main` del workflow
`formacion.yml` salvo que agregues GitHub Actions como excepción del ruleset.

### 2. Login — YA CONFIGURADO

**«Iniciar sesión con GitHub» (un clic).** Ya está montado:
- Worker `sveltia/sveltia-cms-auth` desplegado en Cloudflare:
  **`https://sveltia-cms-auth.avvedit.workers.dev`** (cuenta CF de avvedit@gmail.com).
  Secrets del worker: `GITHUB_CLIENT_ID`, `GITHUB_CLIENT_SECRET`,
  `ALLOWED_DOMAINS = resurgirnacionaluy.org, *.resurgirnacionaluy.org`.
  Redeploy: `cd C:\rn-sca && npx wrangler deploy` (o `wrangler secret put NOMBRE`).
- OAuth App **«Resurgir Nacional CMS»** en la organización
  (`github.com/organizations/Resurgir-Nacional-UY/settings/applications`) —
  callback `https://sveltia-cms-auth.avvedit.workers.dev/callback`, tokens sin
  expiración. Client ID `Ov23lipR5TYwmDvAFj2u`.
- `admin/config.yml` ya tiene `base_url` apuntando al worker.

La **primera vez** que cada redactor pulsa «Iniciar sesión con GitHub», GitHub
muestra una pantalla de permiso («Authorize Resurgir Nacional CMS») — hay que
pulsar **Authorize** una vez. Después es directo.

**Alternativa — token de acceso.** El botón «Iniciar sesión con un token de
acceso» sigue disponible: *fine-grained PAT* con *Contents: RW* + *Pull
requests: RW* sobre el repo.

### 3. Permisos de GitHub Actions — YA HECHO
Puestos en **Read and write** a nivel organización
(`Settings › Actions › General › Workflow permissions`) y repo.

---

## Uso

1. Ir a **`https://resurgirnacionaluy.org/admin/`**
2. *Sign in with GitHub*
3. *Artículos de Formación* → *New Artículo*
4. Completar Título, Slug, Fecha, Resumen, Cuerpo. Se pueden subir imágenes.
5. *Save*. Se crea un Pull Request.
6. **Publicar:** abrir ese PR en GitHub y hacer *merge*. En 1–2 min el artículo
   aparece en `/formacion.html` y en `/<slug>.html`.

Para despublicar: borrar el `.md` en `content/formacion/` (desde el editor o
GitHub). El workflow elimina la página y lo quita del listado.

### Publicación programada (día y hora)

Artículos de Formación y libros de Biblioteca tienen el campo opcional
**«Publicar el día y la hora»** (`publish_on: AAAA-MM-DD HH:mm`, hora de Montevideo).

- Vacío: se publica apenas se aprueba el PR, como siempre.
- Con un momento futuro: el contenido se aprueba y queda **fuera del sitio**, como un
  borrador (sin página, ni listados, ni feed, ni sitemap), hasta ese momento.
- El workflow `.github/workflows/programadas.yml` corre **cada hora** (minuto 07),
  regenera Formación y Biblioteca y publica lo que ya toca. Sale en la primera
  revisión posterior a la hora elegida: conviene elegir horas en punto, y suele
  salir entre 5 y 30 minutos después (GitHub puede retrasar los workflows
  programados). También se puede lanzar a mano desde Actions →
  *Publicaciones programadas* → *Run workflow*.
- Si el valor solo trae el día (`AAAA-MM-DD`), cuenta desde las 00:00.
- Para cancelar o cambiar el momento: editar el contenido y cambiar o vaciar el campo.
- La lógica está en `scripts/programar.py` (hora de Uruguay, UTC-3 fijo).
- GitHub desactiva los workflows programados de un repo sin actividad durante 60 días;
  con commits regulares no pasa. Si algún día dejan de correr, reactivarlo en Actions.

---

### Revisión automática y publicación del administrador

Cada Pull Request que toca artículos, libros o sus archivos pasa por una revisión
(`scripts/validar_contenido.py`, workflow *Validar contenido*) que deja el resultado
como comentario en el propio Pull Request:

- título, fecha real (AAAA-MM-DD), autor, tema y resumen;
- **slug** válido (minúsculas sin tildes, números y guiones), igual al nombre del
  archivo, que no esté reservado, no choque con otra página y **no esté repetido**;
- en los libros: que el **PDF exista de verdad en el repositorio** (la subida del editor
  a veces se corta), que sea un PDF, año de 4 cifras y páginas numéricas;
- imágenes y archivos de `/media/` que usa el texto: que existan;
- «Publicar el día y la hora» bien escrito.

Los **errores** bloquean la publicación automática; los **avisos** (resumen corto,
imagen externa…) no. Para repasar todo el contenido a mano:
`python scripts/validar_contenido.py` (o `--changed origin/main`).

**Quién se publica solo.** Si el Pull Request lo abrió un **administrador** del
repositorio, está en estado **«Listo»** en el editor y la revisión sale bien, el workflow
*Fusionar publicaciones del administrador* lo publica solo (en menos de un minuto).
Los Pull Requests de los **articulistas** nunca se publican solos: los aprueba una
persona. Si la revisión falla, el administrador lo ve en el comentario del Pull Request.
Ojo: el botón «Publicar» del editor publica al instante y se salta esta revisión; para que
revise antes, pasa la entrada a «Listo» y espera ese minuto.

### Ficha de libro automática desde un PDF

Al subir un PDF nuevo a `media/biblioteca/` que todavía no tiene ficha (por ejemplo
arrastrándolo en GitHub), el workflow *Biblioteca · ficha automática* crea la ficha como
**borrador**: páginas, título/autor (metadatos del PDF o nombre del archivo) y un resumen
provisional que empieza con `[REVISAR]`. El tema y el año quedan vacíos. Se abre la
ficha en el editor, se completan y se desmarca «Borrador». La revisión automática no deja
publicar mientras siga el `[REVISAR]`. A mano: `python scripts/libro_desde_pdf.py media/biblioteca/x.pdf`.

### Vista previa y programadas

- Al editar un artículo o un libro, el panel «Vista previa» se ve como saldrá en la web
  (`admin/preview.js` y `admin/preview.css`), con avisos de borrador o de publicación programada.
- En la lista de artículos y de libros hay dos filtros: **«Con día y hora programados»** y
  **«Borradores»** (menú de filtros de la lista).
- La fecha de un artículo nuevo sale con la de hoy.

### Espacio disponible y PDF por enlace

- Abajo a la izquierda del editor hay un indicador **«Quedan · Archivos: X GB · Web: X MB»** (verde,
  ámbar desde el 80 % y rojo desde el 92 %). Al pulsarlo muestra por separado Cloudflare R2 (PDF de
  la Biblioteca, imágenes subidas y miniaturas de las lecturas; 10 GB gratis, compartidos con los demás espacios de esa
  cuenta de Cloudflare) y GitHub Pages (las páginas; 1 GB). Los PDF y las imágenes de artículos,
  calendarios, lecturas, tienda e iniciativas pasan solos a Cloudflare. Un archivo no puede pasar de 60 MB. Se guarda 15 minutos (botón
  «Actualizar»). Código: `admin/espacio.js`; el total de Cloudflare lo da `/_uso` en
  `workers/rn-archivos`.
- En un libro, debajo de «Archivo PDF» hay un campo **«…o pega aquí el enlace al PDF»**: se
  pega el enlace `https://…` directamente, sin pasar por «Explorar» ni por la nube. Si hay archivo
  subido y enlace, manda el archivo. El enlace no gasta espacio.

### Aviso automático en Telegram

`scripts/avisar_telegram.py` + workflow *Avisar en Telegram*: al publicarse una página nueva
de artículo o libro (a mano, aprobando un PR o por programación), el bot la anuncia en el
canal. Está **dormido** hasta que existan estos secretos en *Settings → Environments →
publicar* (o como secretos del repositorio):

| Secreto | Qué es |
|---|---|
| `TELEGRAM_BOT_TOKEN` | Token que entrega @BotFather al crear el bot |
| `TELEGRAM_CHAT_ID` | El canal (`@nombre` o `-100…`) donde el bot es administrador |
| `TELEGRAM_ADMIN_CHAT_ID` | (opcional) chat(s) privado(s) con el bot, para recibir los fallos; varios, separados por salto de línea o coma |

La etiqueta `avisado` marca hasta dónde se avisó; la primera vez solo se crea, sin anunciar
lo ya publicado. WhatsApp no permite publicar automáticamente en canales: ese aviso sigue a mano.

**Probar la conexión** (no publica nada en el canal): Actions → *Avisar en Telegram de lo
publicado* → *Run workflow* → marcar «probar». Comprueba el bot, que sea administrador del
canal con permiso de publicar, y manda un mensaje de prueba a los chats de administrador.

**Pausar y reactivar el bot**: en el mismo cuadro «📣 Telegram» del editor hay un interruptor «Pausar / Reactivar». Guarda `{"pausado": true}` en `telegram-pausa.json`. Con el bot en pausa no envía nada (ni al canal, ni copias para WhatsApp, ni avisos de fallo, ni reenvíos) y lo que ocurra mientras tanto se da por visto: al reactivar solo avisa de lo que se publique desde ese momento. El cambio rige desde la próxima pasada (≤5 min). A mano: editar ese archivo en GitHub.

**Botón «📣 Telegram» en el editor** (`admin/telegram.js`, abajo a la derecha, solo lo ven los
administradores con la sesión iniciada): permite **anunciar en el canal un libro o artículo ya
publicado** (lista con los más recientes) y **probar el bot**, sin entrar a GitHub. Por debajo
lanza ese mismo workflow con la sesión del administrador. Los secretos del bot nunca llegan al
navegador. Si el aviso ya se había enviado, saldrá repetido (te pide confirmación).

**Pasar al canal lo que se publica en WhatsApp** (`scripts/reenviar_al_canal.py`): el bot no puede leer WhatsApp, pero un administrador puede copiar o compartir el texto, la imagen o el video al **chat privado del bot** y, en la siguiente pasada (cada ~5 minutos), el bot lo publica en el canal y responde «✅ Publicado en el canal». Solo hace caso a los chats de `TELEGRAM_ADMIN_CHAT_ID`. Convierte el formato de WhatsApp (*negrita*, _cursiva_, ~tachado~) al de Telegram y ordena el texto; las imágenes y videos se copian con el texto como pie (o debajo si es muy largo) y los álbumes salen juntos. Ignora lo anterior a la primera ejecución y lo que tenga más de 3 horas. Cada mensaje que le mandes al bot sale en el canal: no le escribas nada que no quieras publicar.

**Formato de los avisos** (modelo corto, sin repetir lo que ya muestra la tarjeta del enlace):
libros → título y autor; artículos → título y autor; videos → título; directo en vivo → solo
«Estamos en vivo ahora»; directo programado → día y hora de YouTube (y aviso si la cambian).

**Otros avisos automáticos** (`scripts/avisar_periodico.py`, workflow *Avisar en Telegram ·
lectura del día, videos y directos*; corre tras cada comprobación de YouTube, ~cada 20 min):
- 🔴 **Directo**: cuando `live-status.json` pasa a «en vivo». El interruptor manual del panel
  (Páginas → Transmisión en vivo) también avisa: al publicarse se ejecuta la comprobación de
  YouTube y, justo después, este aviso. Una vez por directo (si luego la API ve el mismo
  directo, no se repite).
- 📅 **Directo programado**: una vez por cada directo que el canal deja programado, con día y
  hora de Uruguay.
- 🎬 **Video nuevo** del canal: solo horizontales; no Shorts ni grabaciones de directos.
- 🙏 **Lecturas de la Santa Misa**: SOLO domingos y días de precepto en Uruguay (6 de enero,
  8 y 25 de diciembre, según la Conferencia Episcopal Uruguaya), desde las 07:00 de Uruguay, si
  existe `content/lecturas/AAAA-MM-DD.yml` sin `draft`. Las fechas están en `DIAS_DE_PRECEPTO`
  de `scripts/avisar_periodico.py`.
- 🗓 **Calendario del mes**: el último día de cada mes, desde las 09:00 de Uruguay, se publica
  en el canal la imagen del calendario del mes siguiente, y la pestaña Calendario de la web lo
  muestra desde ese mismo día (antes no aparece). Basta con dejar cargado cada mes en *Fe ·
  Calendario del mes* (`content/calendario/AAAA-MM.yml`, sin `draft`), aunque sea con meses de
  adelanto. Si se sube tarde, aún sale hasta el día 3.
Lo ya avisado se guarda en `telegram-estado.json`. Prueba sin enviar: *Run workflow* con
«simulacion» marcada.

**Comprobación de YouTube cada 5 minutos (cron-job.org).** El cron de GitHub se retrasa horas, así
que el ritmo lo marca un servicio gratuito que lanza el workflow *YouTube · chequear si esta en
vivo* con `workflow_dispatch`. Cada comprobación cuesta ~4 unidades de cuota de YouTube (la
búsqueda de 100 unidades solo corre una vez por hora). Configuración en cron-job.org:
- URL: `https://api.github.com/repos/Resurgir-Nacional-UY/resurgirnacionaluy/actions/workflows/youtube-live.yml/dispatches`
- Método `POST`, cuerpo `{"ref":"main"}`, cada 5 minutos; respuesta correcta: HTTP 204.
- Cabeceras: `Authorization: Bearer <token>`, `Accept: application/vnd.github+json`,
  `X-GitHub-Api-Version: 2022-11-28`, `Content-Type: application/json`.
- El token es un *fine-grained personal access token* de GitHub, solo para este repositorio y con
  el único permiso *Actions: Read and write*. Caduca (máximo 1 año): hay que renovarlo y cambiarlo
  en cron-job.org. Nunca se guarda en el repositorio.

**Aviso privado de contenido pendiente de revisión** (`scripts/avisar_revision.py`, workflow
*Avisar a los administradores…*): cuando un articulista deja un artículo o libro «En revisión»
(o «Listo») en el editor, el bot escribe por privado a los chats de `TELEGRAM_ADMIN_CHAT_ID`,
una vez por Pull Request (etiqueta `avisado-admins`). No avisa de borradores ni de lo que
sube un administrador, y nunca escribe en el canal.

## Sin el editor (a mano)

Crear `content/formacion/mi-slug.md`:

```markdown
---
title: "Título del artículo"
slug: "mi-slug"
date: 2026-09-15
author: "Resurgir Nacional"
summary: "Una o dos frases para el listado."
source_url: "https://x.com/ResurgirUy/status/..."   # opcional
draft: false
---

Cuerpo en **Markdown**.
```

Al hacer push a `main`, el workflow lo publica.

---

## Piezas

| Archivo | Qué es |
|---|---|
| `admin/` | Editor web (Sveltia CMS) |
| `content/formacion/*.md` | Artículos (fuente) |
| `media/formacion/` | Imágenes subidas (artículos) |
| `scripts/render_articles.py` | Genera las páginas de artículos y el listado |
| `.github/workflows/formacion.yml` | Corre el script al cambiar el contenido |
| `<slug>.html` (raíz) | Páginas de artículo generadas — no editar a mano |
| `content/pages/*.yml` | Textos e imágenes editables de las páginas fijas (fuente) |
| `media/pages/` | Imágenes/videos subidos para las páginas fijas |
| `tools/render_pages.py` | Aplica `content/pages/*.yml` sobre `tools/src/*.html` |
| `tools/build.py` | Arma el sitio completo (llama a `render_pages.py` y a `render_articles.py`) |

## Editar textos e imágenes de la portada, Visión, Fe y Formación

Desde `/admin/` hay una sección **"Páginas"** (además de "Artículos de
Formación") con un formulario por página:

- **Portada, menú y pie** (un solo formulario, "Portada, menú y pie"): el
  texto del inicio (etiqueta, párrafo principal, los dos botones) y su video
  de fondo; las 6 etiquetas del menú (se usan en el menú de arriba Y en el
  pie — cambiarlas acá las actualiza en las 5 páginas del sitio a la vez); la
  sección "Visión" de la portada (título, introducción y los 12 valores
  resumidos); la sección "Colaborar" (título, los 3 recuadros de cuota, la
  nota sobre el destino del dinero, y los links de PayPal/Ko-fi); la sección
  "Sumarse" (título, los 2 párrafos y su video de fondo); y el **correo de
  contacto**, que se usa en toda la web — cambiarlo ahí lo actualiza en la
  Portada, en Formación y en el pie de las 5 páginas al mismo tiempo.
- **Visión**: el video de fondo y **todo el texto del documento** — los
  títulos de cada sección, los párrafos, la frase destacada, los doce
  principios (título y texto de cada uno), los recuadros de la cuota y las
  siete actividades. Los principios, recuadros y actividades son una
  cantidad fija (no se pueden agregar ni quitar desde el editor, para no
  romper la numeración ni el diseño) — solo se edita su texto.
- **Fe**: las dos imágenes de fondo y **todo el texto** — bajada, oraciones
  (línea por línea) e invocaciones.
- **Formación**: la bajada de la página, el título/ID/miniatura del video de
  presentación, la introducción a la lista de artículos, la tarjeta del
  último artículo compartido en X (link, título y cita — se actualiza a mano
  cada vez que se comparte uno nuevo, X no permite traerlo automático), y el
  texto de la invitación a colaborar.

Se edita ahí, sin tocar código — funciona igual que un artículo: al guardar
se crea un Pull Request, y se publica cuando alguien con permiso lo aprueba
(merge).

**Qué queda fuera (a propósito):** los títulos grandes de cada página
(`<h1>`), las fechas históricas de Fe, el lema del movimiento ("La Patria o
la tumba") y el nombre de la marca en el encabezado, las palabras que rotan
en el título de la portada (tienen lógica de animación propia), y la
estructura del menú/enlaces. Son elementos de identidad o de diseño, no
contenido — si hace falta cambiarlos, se pide acá.
