/*
 * Vista de VolcadoSony: pinta lo que le llega de Python y llama a `Api`.
 * Sin dependencias. Python entrega con window.recibir(eventos).
 * Los datos siempre se escriben con textContent: nunca innerHTML.
 */

"use strict";

const SPINNER = "⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏";
const SPIN_MS = 80;
// Bloques de texto de sobra: la barra los recorta al ancho de su columna.
const MB = 1e6;
const GB = 1e9;
const CONFIRMAR_MS = 4000;
const STOP_DEL = "Detener y borrar lo copiado";
const ZOOM_RETARDO_MS = 350;   // en la rejilla de clips, para no destellar al pasar


const view = {
  api: null,
  jornadas: [],
  jornadaPorIndice: new Map(),
  imagenes: new Map(),
  // Clips elegidos de cada jornada: indice -> Set de posiciones.
  seleccion: new Map(),
  // Jornada con el anexo de clips abierto (una cada vez) o null.
  abierta: null,
  ancla: null,
  zoomTimer: null,
  zoomRetardo: null,
  destino: "",
  existe: false,
  valido: false,
  nombreTocado: false,
  pidiendo: false,
  volcando: false,
  ajustarAlto: false,
  terminado: false,
  seccion: "sec-card",
  spinnerTimer: null,
  pausado: false,
  tituloVolcado: "",
  confirmarBorrarTimer: null,
  volcadoPendiente: null,
  proxiesACrear: 0,
  // Modo «trabajar desde la tarjeta» y la selección guardada al activarlo.
  enTarjeta: false,
  seleccionGuardada: null,
  // Opciones guardadas con el panel de la tuerca; se aplican al próximo volcado.
  opciones: { premiereAuto: true, premiereVersion: "2024" },
};

const $ = (selector) => document.querySelector(selector);

function crear(etiqueta, clase = null, texto = null) {
  const nodo = document.createElement(etiqueta);
  if (clase) nodo.className = clase;
  if (texto !== null) nodo.textContent = texto;
  return nodo;
}

function escribir(nodo, texto) {
  if (nodo.textContent !== texto) nodo.textContent = texto;
}

function revelar(id) {
  view.seccion = id;
  const seccion = document.getElementById(id);
  if (!seccion) return;
  const reducido = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  seccion.scrollIntoView({ block: "start", behavior: reducido ? "auto" : "smooth" });
}

/* -------------------------- Llamadas a Python -------------------------- */

async function llamar(metodo, ...args) {
  if (!view.api || typeof view.api[metodo] !== "function") return {};
  try {
    return (await view.api[metodo](...args)) ?? {};
  } catch (error) {
    avisar(`No se pudo llamar a ${metodo}: ${error}`);
    return {};
  }
}

/* --------------------------- Alto de ventana ---------------------------- */

// Desde que empieza el volcado, si el contenido no cabe, se pide a Python que
// la ventana crezca lo que falta (dentro del área útil de la pantalla). El
// cálculo del alto final va en Python: aquí outerHeight es el del control web,
// no el de la ventana con su marco.
function ajustarAltoVentana() {
  if (!view.ajustarAlto) return;
  const falta = Math.ceil(document.documentElement.scrollHeight - window.innerHeight);
  if (falta <= 0) return;
  llamar("ajustar_ventana", falta, screen.availHeight, screen.availTop ?? 0);
}

function vigilarAltoVentana() {
  const observador = new ResizeObserver(() => ajustarAltoVentana());
  observador.observe(document.body);
}

/* ------------------------------ Avisos --------------------------------- */

function avisar(texto) {
  const caja = $(`#avisos-${view.seccion.replace("sec-", "")}`) ?? $("#avisos-card");
  caja.append(crear("p", "aviso", `⚠ ${texto}`));
}

/* ------------------------------ Tarjeta -------------------------------- */

function pararSpinner() {
  if (view.spinnerTimer !== null) {
    clearInterval(view.spinnerTimer);
    view.spinnerTimer = null;
  }
}

function mostrarEstado(clase, glifo, texto, girando = false) {
  pararSpinner();
  const linea = $("#card-status");
  linea.hidden = false;
  linea.className = `status status--${clase}`;
  const simbolo = crear("span", "status__glyph", glifo);
  const opciones = $("#options-open");
  linea.replaceChildren(simbolo, crear("span", "status__text", texto));
  if (opciones) linea.append(opciones);
  if (girando) {
    let indice = 0;
    simbolo.textContent = SPINNER[indice++ % SPINNER.length];
    view.spinnerTimer = setInterval(() => {
      simbolo.textContent = SPINNER[indice++ % SPINNER.length];
    }, SPIN_MS);
  }
  revelar("sec-card");
}

function ocultarTarjetaExtra() {
  $("#card-list").hidden = true;
  $("#card-list").replaceChildren();
  $("#card-manual").hidden = true;
}

function ocultarDesdeTarjeta() {
  $("#sec-summary").hidden = true;
  $("#sec-dest").hidden = true;
  $("#sec-days").hidden = true;
  $("#sec-space").hidden = true;
  $("#sec-proxies").hidden = true;
}

function mostrarTarjetas(rutas) {
  ocultarDesdeTarjeta();
  mostrarEstado("warn", "!", "Se han detectado varias tarjetas:");
  const lista = $("#card-list");
  lista.replaceChildren();
  rutas.forEach((ruta) => {
    const usar = crear("button", "btn", "Usar");
    usar.type = "button";
    usar.addEventListener("click", () => llamar("usar_tarjeta", ruta));
    const fila = crear("div", "cards__row");
    fila.append(crear("span", "cards__path", ruta), usar);
    lista.append(fila);
  });
  lista.hidden = false;
  $("#card-manual").hidden = true;
}

function mostrarSinTarjeta(mensaje) {
  ocultarDesdeTarjeta();
  mostrarEstado("err", "✖", mensaje);
  $("#card-manual").hidden = false;
}

function pintarResumen(resumen) {
  const tabla = $("#summary");
  tabla.replaceChildren();

  const fila = (rotulo, contenido, clase = null) => {
    const tr = crear("tr", clase);
    tr.append(crear("th", null, rotulo));
    const td = crear("td", clase);
    if (contenido instanceof Node) td.append(contenido);
    else td.textContent = contenido;
    tr.append(td);
    tabla.append(tr);
  };

  fila("Tarjeta", resumen.tarjeta ?? "");
  fila("Brutos", resumen.brutos ?? "");
  fila("Proxies", resumen.proxies ?? "");
  if (resumen.huerfanos) fila("", resumen.huerfanos, "is-warn");

  const jornadas = String(resumen.jornadas ?? "0");
  const corte = jornadas.indexOf("(");
  const cantidad = corte < 0 ? jornadas : jornadas.slice(0, corte).trim();
  const fechas = corte < 0 ? "" : jornadas.slice(corte);
  const contenido = document.createDocumentFragment();
  contenido.append(document.createTextNode(cantidad));
  if (fechas) contenido.append(crear("span", "is-dim", ` ${fechas}`));
  fila("Jornadas", contenido);
}

/* ------------------------------ Jornadas -------------------------------- */

function formatearTamano(bytes) {
  return bytes < GB
    ? `${Math.round(bytes / MB)} MB`
    : `${(bytes / GB).toFixed(1)} GB`;
}

function claveMiniatura(indice, cual) {
  return `${indice}|${cual}`;
}

function crearMiniatura(jornada, cual, nombre) {
  const miniatura = crear("figure", "thumb");
  miniatura.tabIndex = 0;
  miniatura.dataset.indice = String(jornada.indice);
  miniatura.dataset.cual = cual;
  miniatura.title = nombre;
  miniatura.append(crear("span", "thumb__box", "…"));
  miniatura.addEventListener("mouseenter", () => abrirZoom(miniatura));
  miniatura.addEventListener("mouseleave", cerrarZoom);
  miniatura.addEventListener("focus", () => abrirZoom(miniatura));
  miniatura.addEventListener("blur", cerrarZoom);
  return miniatura;
}

function clipsDe(jornada) {
  return Array.isArray(jornada.clips) ? jornada.clips : [];
}

function pintarJornadas(jornadas) {
  view.jornadas = jornadas;
  view.jornadaPorIndice = new Map(jornadas.map((j) => [j.indice, j]));
  view.imagenes = new Map();
  view.seleccion = new Map(jornadas.map((j) =>
    [j.indice, new Set(clipsDe(j).map((_, posicion) => posicion))]));
  view.abierta = null;
  view.ancla = null;
  const contenedor = $("#days");
  contenedor.replaceChildren();

  for (const jornada of jornadas) {
    const check = document.createElement("input");
    check.type = "checkbox";
    check.checked = true;
    check.dataset.indice = String(jornada.indice);
    check.setAttribute("aria-label", `${jornada.titulo}, ${jornada.fecha}`);
    const caja = crear("span", "check__box");
    caja.setAttribute("aria-hidden", "true");
    const etiqueta = crear("label", "check");
    etiqueta.append(check, caja);

    const titulo = crear("span", "day__title");
    titulo.append(
      crear("b", "day__lote", jornada.titulo),
      document.createTextNode(" · "),
      crear("b", "day__date", jornada.fecha),
      document.createTextNode(` · ${jornada.detalle}`),
    );

    const nombres = [jornada.nombres.join("  ")];
    if (jornada.mas) nombres.push(`y ${jornada.mas} más...`);
    const linea = crear("span", "day__line");
    const elegidos = crear("span", "day__picked");
    elegidos.dataset.indice = String(jornada.indice);
    elegidos.hidden = true;
    linea.append(elegidos, crear("span", "day__names", nombres.join("  ")));
    if (clipsDe(jornada).length > 1) {
      const elegir = crear("button", "btn day__pick", "Elegir clips ▸");
      elegir.type = "button";
      elegir.dataset.indice = String(jornada.indice);
      elegir.setAttribute("aria-expanded", "false");
      elegir.setAttribute("aria-controls", `picker-${jornada.indice}`);
      elegir.addEventListener("click", () => alternarAnexo(jornada.indice));
      linea.append(elegir);
    }
    const cuerpo = crear("span", "day__body");
    cuerpo.append(titulo, linea);

    const miniaturas = crear("div", "day__thumbs");
    const cuales = Number(jornada.brutos) > 1
      ? ["primero", "ultimo"]
      : ["primero"];
    for (const cual of cuales) {
      const nombre = (cual === "primero" ? jornada.primero : jornada.ultimo) ?? "";
      miniaturas.append(crearMiniatura(jornada, cual, nombre));
    }

    const fila = crear("div", "day");
    fila.dataset.indice = String(jornada.indice);
    fila.append(etiqueta, cuerpo, miniaturas);
    const anexo = crear("div", "picker");
    anexo.id = `picker-${jornada.indice}`;
    anexo.hidden = true;
    contenedor.append(fila, anexo);
  }

  $("#all-days").checked = true;
  $("#all-days").indeterminate = false;
  pintarSeleccion();
}

function pintarMiniatura(evento) {
  const miniatura = document.querySelector(
    `.thumb[data-indice="${evento.indice}"][data-cual="${evento.cual}"]`);
  if (!miniatura) return;

  const nombre = typeof evento.nombre === "string" ? evento.nombre : "";
  if (nombre) {
    miniatura.title = nombre;
  }
  const clave = claveMiniatura(evento.indice, evento.cual);
  const datos = typeof evento.datos === "string" ? evento.datos : "";
  if (!datos.startsWith("data:image/jpeg;base64,")) {
    view.imagenes.delete(clave);
    miniatura.replaceChildren(crear("span", "thumb__none", "sin imagen"));
    return;
  }

  view.imagenes.set(clave, { datos, nombre: nombre || miniatura.title });
  const imagen = crear("img", "thumb__img");
  imagen.src = datos;
  imagen.alt = "";
  miniatura.replaceChildren(imagen);

  // La misma imagen sirve para su casilla en el anexo de clips.
  const jornada = view.jornadaPorIndice.get(Number(evento.indice));
  if (jornada) {
    const posicion = evento.cual === "primero" ? 0 : clipsDe(jornada).length - 1;
    if (!view.imagenes.has(claveClip(jornada.indice, posicion))) {
      pintarMiniaturaClip({ indice: jornada.indice, posicion, datos });
    }
  }
}

function claveClip(indice, posicion) {
  return `${indice}|c${posicion}`;
}

function pintarMiniaturaClip(evento) {
  const datos = typeof evento.datos === "string" ? evento.datos : "";
  const valida = datos.startsWith("data:image/jpeg;base64,");
  if (valida) view.imagenes.set(claveClip(evento.indice, evento.posicion), { datos });
  const casilla = document.querySelector(
    `#picker-${Number(evento.indice)} .clip[data-pos="${Number(evento.posicion)}"] .clip__img`);
  if (!casilla) return;
  if (!valida) {
    if (!casilla.querySelector("img")) {
      casilla.replaceChildren(crear("span", "thumb__none", "sin imagen"));
    }
    return;
  }
  const imagen = crear("img");
  imagen.src = datos;
  imagen.alt = "";
  casilla.replaceChildren(imagen);
}

function posicionarZoom(miniatura) {
  const zoom = $("#zoom");
  const margen = 8;
  const caja = miniatura.getBoundingClientRect();
  zoom.style.insetBlockStart = "0px";
  zoom.style.insetInlineStart = "0px";
  const tamano = zoom.getBoundingClientRect();

  let arriba = caja.bottom + margen;
  if (arriba + tamano.height > window.innerHeight - margen) {
    arriba = caja.top - margen - tamano.height;
  }
  arriba = Math.max(margen,
    Math.min(arriba, window.innerHeight - tamano.height - margen));
  let izquierda = caja.left;
  izquierda = Math.max(margen,
    Math.min(izquierda, window.innerWidth - tamano.width - margen));

  zoom.style.insetBlockStart = `${arriba}px`;
  zoom.style.insetInlineStart = `${izquierda}px`;
}

function abrirZoom(miniatura) {
  const clave = claveMiniatura(miniatura.dataset.indice, miniatura.dataset.cual);
  const imagen = view.imagenes.get(clave);
  if (!imagen) return;
  const etiqueta = miniatura.dataset.cual === "primero"
    ? "Primer clip"
    : "Último clip";
  mostrarZoom(miniatura, imagen.datos, `${etiqueta} · ${imagen.nombre}`);
}

function mostrarZoom(ancla, datos, pie) {
  const zoom = $("#zoom");
  clearTimeout(view.zoomTimer);
  view.zoomTimer = null;
  $("#zoom-img").src = datos;
  $("#zoom-foot").textContent = pie;
  zoom.hidden = false;
  posicionarZoom(ancla);
  void zoom.offsetWidth;
  zoom.classList.add("is-open");
}

function cerrarZoom() {
  clearTimeout(view.zoomRetardo);
  view.zoomRetardo = null;
  const zoom = $("#zoom");
  if (zoom.hidden) return;
  zoom.classList.remove("is-open");
  const reducido = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  clearTimeout(view.zoomTimer);
  view.zoomTimer = setTimeout(() => {
    zoom.hidden = true;
    view.zoomTimer = null;
  }, reducido ? 0 : 120);
}

/* --------------------------- Anexo de clips ----------------------------- */

// Datos de lo elegido en una jornada: clips, proxies y bytes necesarios.
function cuentaJornada(indice) {
  const jornada = view.jornadaPorIndice.get(indice);
  const elegidos = view.seleccion.get(indice) ?? new Set();
  const cuenta = { brutos: 0, proxies: 0, necesario: 0, tarjeta: 0, total: 0 };
  if (!jornada) return cuenta;
  const clips = clipsDe(jornada);
  cuenta.total = clips.length;
  for (const posicion of elegidos) {
    const clip = clips[posicion];
    if (!clip) continue;
    cuenta.brutos += 1;
    cuenta.proxies += clip.proxy ? 1 : 0;
    cuenta.necesario += Number(clip.necesario) || 0;
    cuenta.tarjeta += (Number(clip.necesario) || 0)
      - (Number(clip.tamano) || 0);
  }
  return cuenta;
}

function textoCuenta(cuenta) {
  return `${cuenta.brutos} de ${cuenta.total} clips · ${formatearTamano(cuenta.necesario)}`;
}

function sinExtension(nombre) {
  return String(nombre).replace(/\.[^.]+$/, "");
}

function alternarAnexo(indice) {
  if (view.abierta === indice) cerrarAnexo();
  else abrirAnexo(indice);
}

function cerrarAnexo() {
  if (view.abierta === null) return;
  const indice = view.abierta;
  view.abierta = null;
  view.ancla = null;
  cerrarZoom();
  const anexo = document.getElementById(`picker-${indice}`);
  if (anexo) {
    anexo.hidden = true;
    anexo.replaceChildren();
  }
  const boton = document.querySelector(`.day__pick[data-indice="${indice}"]`);
  if (boton) {
    boton.setAttribute("aria-expanded", "false");
    boton.textContent = "Elegir clips ▸";
  }
  document.querySelector(`.day[data-indice="${indice}"]`)?.classList.remove("is-open");
}

function abrirAnexo(indice) {
  const jornada = view.jornadaPorIndice.get(indice);
  const anexo = document.getElementById(`picker-${indice}`);
  if (!jornada || !anexo || view.volcando || view.terminado) return;
  cerrarAnexo();
  view.abierta = indice;
  view.ancla = null;

  const cuenta = crear("span", "picker__count");
  const herramientas = crear("span", "picker__tools");
  for (const [texto, accion] of [["Todos", "todos"], ["Ninguno", "ninguno"],
    ["Invertir", "invertir"]]) {
    const boton = crear("button", "btn", texto);
    boton.type = "button";
    boton.addEventListener("click", () => elegirEnBloque(indice, accion));
    herramientas.append(boton);
  }
  const cerrar = crear("button", "btn", "Cerrar ▴");
  cerrar.type = "button";
  cerrar.addEventListener("click", () => {
    cerrarAnexo();
    document.querySelector(`.day__pick[data-indice="${indice}"]`)?.focus();
  });
  herramientas.append(cerrar);
  const barra = crear("div", "picker__bar");
  barra.append(cuenta, herramientas);

  const rejilla = crear("div", "picker__grid");
  rejilla.setAttribute("role", "group");
  rejilla.setAttribute("aria-label", `Clips del ${jornada.titulo}`);
  clipsDe(jornada).forEach((clip, posicion) => {
    rejilla.append(crearCasillaClip(jornada, clip, posicion));
  });

  anexo.replaceChildren(barra, rejilla, crear("p", "picker__hint",
    "Clic: marca o quita · Mayús+clic: un tramo seguido · "
      + "ratón encima: ampliar · Esc: cerrar"));
  anexo.hidden = false;

  const boton = document.querySelector(`.day__pick[data-indice="${indice}"]`);
  boton?.setAttribute("aria-expanded", "true");
  if (boton) boton.textContent = "Elegir clips ▾";
  document.querySelector(`.day[data-indice="${indice}"]`)?.classList.add("is-open");

  pintarSeleccion();
  llamar("miniaturas_jornada", indice);
  const reducido = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  anexo.scrollIntoView({ block: "nearest", behavior: reducido ? "auto" : "smooth" });
}

function crearCasillaClip(jornada, clip, posicion) {
  const casilla = crear("button", "clip");
  casilla.type = "button";
  casilla.dataset.pos = String(posicion);
  casilla.setAttribute("role", "checkbox");
  const pie = `${clip.nombre} · ${clip.hora} · ${formatearTamano(Number(clip.tamano) || 0)}`
    + (clip.proxy ? " · con proxy" : "");
  casilla.setAttribute("aria-label", pie);

  const imagen = crear("span", "clip__img");
  const guardada = view.imagenes.get(claveClip(jornada.indice, posicion));
  if (guardada) {
    const img = crear("img");
    img.src = guardada.datos;
    img.alt = "";
    imagen.append(img);
  } else {
    imagen.append(crear("span", "clip__wait", "…"));
  }
  const marca = crear("span", "clip__mark");
  marca.setAttribute("aria-hidden", "true");
  const rotulo = crear("span", "clip__cap");
  rotulo.append(
    crear("b", null, sinExtension(clip.nombre)),
    document.createTextNode(` ${String(clip.hora).slice(0, 5)}`),
    crear("span", "clip__size", formatearTamano(Number(clip.tamano) || 0)),
  );
  casilla.append(imagen, marca, rotulo);

  casilla.addEventListener("click", (evento) =>
    pulsarClip(jornada.indice, posicion, evento.shiftKey));
  const ampliar = () => {
    clearTimeout(view.zoomRetardo);
    view.zoomRetardo = setTimeout(() => {
      const datos = view.imagenes.get(claveClip(jornada.indice, posicion))?.datos;
      if (datos) mostrarZoom(casilla, datos, pie);
    }, ZOOM_RETARDO_MS);
  };
  casilla.addEventListener("mouseenter", ampliar);
  casilla.addEventListener("mouseleave", cerrarZoom);
  casilla.addEventListener("focus", ampliar);
  casilla.addEventListener("blur", cerrarZoom);
  return casilla;
}

// Clic: marca o quita un clip. Con Mayúsculas, todo el tramo desde el último
// clip pulsado toma el nuevo estado del clip pulsado.
function pulsarClip(indice, posicion, tramo) {
  if (view.volcando || view.terminado) return;
  const elegidos = view.seleccion.get(indice);
  if (!elegidos) return;
  limitarAJornada(indice);
  const marcar = !elegidos.has(posicion);
  let desde = posicion;
  let hasta = posicion;
  if (tramo && view.ancla !== null) {
    desde = Math.min(view.ancla, posicion);
    hasta = Math.max(view.ancla, posicion);
  }
  for (let p = desde; p <= hasta; p += 1) {
    if (marcar) elegidos.add(p);
    else elegidos.delete(p);
  }
  view.ancla = posicion;
  pintarSeleccion();
}

function elegirEnBloque(indice, accion) {
  const jornada = view.jornadaPorIndice.get(indice);
  const elegidos = view.seleccion.get(indice);
  if (!jornada || !elegidos || view.volcando || view.terminado) return;
  if (accion !== "ninguno") limitarAJornada(indice);
  const todas = clipsDe(jornada).map((_, posicion) => posicion);
  const nuevas = accion === "todos"
    ? todas
    : accion === "ninguno"
      ? []
      : todas.filter((posicion) => !elegidos.has(posicion));
  view.seleccion.set(indice, new Set(nuevas));
  view.ancla = null;
  pintarSeleccion();
}

function elegirJornada(indice, entera) {
  const jornada = view.jornadaPorIndice.get(indice);
  if (!jornada) return;
  view.seleccion.set(indice,
    new Set(entera ? clipsDe(jornada).map((_, posicion) => posicion) : []));
}

function pintarAnexo() {
  if (view.abierta === null) return;
  const anexo = document.getElementById(`picker-${view.abierta}`);
  if (!anexo) return;
  const elegidos = view.seleccion.get(view.abierta) ?? new Set();
  for (const casilla of anexo.querySelectorAll(".clip")) {
    const marcada = elegidos.has(Number(casilla.dataset.pos));
    casilla.classList.toggle("is-on", marcada);
    casilla.setAttribute("aria-checked", marcada ? "true" : "false");
  }
  const cuenta = anexo.querySelector(".picker__count");
  if (cuenta) escribir(cuenta, textoCuenta(cuentaJornada(view.abierta)));
}

/* ------------------------------ Selección ------------------------------- */

// Jornadas con al menos un clip elegido.
function indicesMarcados() {
  return view.jornadas
    .map((jornada) => jornada.indice)
    .filter((indice) => (view.seleccion.get(indice)?.size ?? 0) > 0);
}

// Para Python: solo las jornadas elegidas a medias, {"indice": [posiciones]}.
function clipsElegidos() {
  const eleccion = {};
  for (const jornada of view.jornadas) {
    const elegidos = view.seleccion.get(jornada.indice) ?? new Set();
    if (elegidos.size > 0 && elegidos.size < clipsDe(jornada).length) {
      eleccion[String(jornada.indice)] = [...elegidos].sort((a, b) => a - b);
    }
  }
  return eleccion;
}

function resumenSeleccion() {
  const total = { brutos: 0, proxies: 0, necesario: 0, tarjeta: 0 };
  for (const indice of indicesMarcados()) {
    const cuenta = cuentaJornada(indice);
    total.brutos += cuenta.brutos;
    total.proxies += cuenta.proxies;
    total.necesario += cuenta.necesario;
    total.tarjeta += cuenta.tarjeta;
  }
  return total;
}

function limitarAJornada(indice) {
  if (!view.enTarjeta) return;
  for (const jornada of view.jornadas) {
    if (jornada.indice !== indice) view.seleccion.set(jornada.indice, new Set());
  }
}

function copiarSeleccion() {
  return new Map([...view.seleccion].map(([indice, set]) =>
    [indice, new Set(set)]));
}

function restaurarSeleccion(copia) {
  if (!copia) return;
  view.seleccion = new Map([...copia].map(([indice, set]) =>
    [indice, new Set(set)]));
}

// Casilla de cada jornada: [x] entera, [-] a medias, [ ] nada; y el aviso
// «n de m clips» cuando está a medias.
function pintarJornadasMarcadas() {
  for (const jornada of view.jornadas) {
    const cuenta = cuentaJornada(jornada.indice);
    const check = document.querySelector(`#days input[data-indice="${jornada.indice}"]`);
    if (check) {
      check.checked = cuenta.total > 0 && cuenta.brutos === cuenta.total;
      check.indeterminate = cuenta.brutos > 0 && cuenta.brutos < cuenta.total;
    }
    const aviso = document.querySelector(`.day__picked[data-indice="${jornada.indice}"]`);
    if (aviso) {
      const parcial = cuenta.brutos > 0 && cuenta.brutos < cuenta.total;
      aviso.hidden = !parcial;
      escribir(aviso, parcial ? `${cuenta.brutos}/${cuenta.total} clips` : "");
    }
  }
}

function puedeVolcar() {
  if (view.volcando || view.terminado) return false;
  if (view.enTarjeta) return indicesMarcados().length === 1;
  return view.valido && indicesMarcados().length > 0;
}

function pintarTarjeta() {
  const marcadas = indicesMarcados();
  const jornada = marcadas.length ? view.jornadaPorIndice.get(marcadas[0]) : null;
  const proxies = $("#card-proxies");
  const proyecto = $("#card-project");
  if (!jornada) {
    escribir(proxies, "Elige una jornada de rodaje");
    proxies.className = "row__value is-warn";
    escribir(proyecto, "—");
    proyecto.className = "row__value is-dim";
    return;
  }
  const info = jornada.en_tarjeta ?? {};
  escribir(proxies, info.proxies ?? "—");
  proxies.className = "row__value";
  if (view.opciones.premiereAuto !== true) {
    escribir(proyecto, "No se genera al terminar (opción en la tuerca)");
    proyecto.className = "row__value is-dim";
  } else {
    escribir(proyecto, info.proyecto ?? "—");
    proyecto.className = "row__value";
  }
}

function aplicarModoTarjeta() {
  $("#dest-disk").hidden = view.enTarjeta;
  $("#dest-card").hidden = !view.enTarjeta;
  const labelTodas = $("#all-days").closest("label");
  if (labelTodas) labelTodas.hidden = view.enTarjeta;
  $("#btn-dump").textContent = view.enTarjeta ? "Preparar tarjeta" : "Volcar";
}

function reiniciarModoTarjeta() {
  view.enTarjeta = false;
  view.seleccionGuardada = null;
  $("#work-card").checked = false;
  aplicarModoTarjeta();
}

function pintarSeleccion() {
  ocultarProxies();
  pintarJornadasMarcadas();
  pintarAnexo();
  pintarTarjeta();
  const total = resumenSeleccion();
  escribir(
    $("#selection"),
    view.enTarjeta
      ? `En la tarjeta: ${total.brutos} brutos · ${total.proxies} proxies a copiar · `
        + formatearTamano(total.tarjeta)
      : `Seleccionado: ${total.brutos} brutos + ${total.proxies} proxies · `
        + formatearTamano(total.necesario),
  );
  const marcadas = indicesMarcados().length;
  const todas = view.jornadas.length > 0 && view.jornadas.every((jornada) => {
    const cuenta = cuentaJornada(jornada.indice);
    return cuenta.brutos === cuenta.total;
  });
  $("#all-days").checked = todas;
  $("#all-days").indeterminate = marcadas > 0 && !todas;
  $("#btn-dump").disabled = !puedeVolcar();
}

/* ------------------------------- Destino -------------------------------- */

// Mismo formato que la v1: "AAAA.MM.DD - ", con la fecha local.
function nombrePorDefecto(fecha = new Date()) {
  const dos = (numero) => String(numero).padStart(2, "0");
  return `${fecha.getFullYear()}.${dos(fecha.getMonth() + 1)}.${dos(fecha.getDate())} - `;
}

async function revisarDestino() {
  const respuesta = await llamar(
    "revisar_destino", $("#dest-name").value, $("#dest-path").value);
  view.destino = respuesta.destino ?? "";
  view.existe = Boolean(respuesta.existe);
  view.valido = Boolean(respuesta.valido);
  pintarDestino();
  pintarSeleccion();
}

function pintarDestino() {
  const nota = $("#dest-note");
  const invalido = view.nombreTocado && !view.valido;
  $("#dest-name").setAttribute("aria-invalid", invalido ? "true" : "false");
  if (!view.valido) {
    nota.hidden = true;
    escribir(nota, "");
    return;
  }
  nota.hidden = false;
  if (view.existe) {
    nota.className = "note note--warn";
    escribir(nota, `La carpeta ${view.destino} ya existe: se añadirá contenido `
      + "(lo idéntico se omite).");
  } else {
    nota.className = "note";
    escribir(nota, `Destino: ${view.destino}`);
  }
}

/* -------------------------------- Proxies ------------------------------- */

function ocultarProxies() {
  const seccion = $("#sec-proxies");
  if (seccion) seccion.hidden = true;
}

function mostrarProxies(nombres, puedeCrear, enTarjeta) {
  const texto = nombres.length === 1
    ? "1 clip no tiene proxy:"
    : `${nombres.length} clips no tienen proxy:`;
  $("#proxies-text").textContent = puedeCrear
    ? texto
    : `${texto} No se encontró ffmpeg para crearlos.`;
  $("#proxies-list").replaceChildren(
    ...nombres.map((nombre) => crear("li", null, nombre)));
  $("#proxies-create").textContent = enTarjeta
    ? "Crear proxies y preparar"
    : "Crear proxies y volcar";
  $("#proxies-skip").textContent = enTarjeta
    ? "Preparar sin crearlos"
    : "Volcar sin crearlos";
  $("#proxies-create").hidden = !puedeCrear;
  $("#sec-proxies").hidden = false;
  revelar("sec-proxies");
}

/* ------------------------------- Volcado -------------------------------- */

function formatearGB(bytes) {
  return (bytes / GB).toFixed(1);
}

function formatearReloj(segundos) {
  if (segundos === null || segundos === undefined) return "—";
  const total = Math.max(0, Math.floor(segundos));
  const horas = Math.floor(total / 3600);
  const minutos = String(Math.floor((total % 3600) / 60)).padStart(2, "0");
  const resto = String(total % 60).padStart(2, "0");
  return `${horas}:${minutos}:${resto}`;
}

function pintarTituloVolcado() {
  const nodo = crear("span", null, view.tituloVolcado);
  if (view.pausado) nodo.append(crear("span", "rule__paused", " · EN PAUSA"));
  $("#progress-rule").replaceChildren(nodo);
}

function cancelarConfirmarBorrar() {
  clearTimeout(view.confirmarBorrarTimer);
  view.confirmarBorrarTimer = null;
  const boton = $("#btn-stop-del");
  boton.textContent = STOP_DEL;
  boton.dataset.confirmando = "no";
}

function actualizarPausa(pausado) {
  const cambio = view.pausado !== pausado;
  view.pausado = pausado;
  $("#sec-progress").classList.toggle("is-paused", pausado);
  escribir($("#btn-pause"), pausado ? "Reanudar" : "Pausar");
  $("#btn-stop-keep").hidden = !pausado;
  $("#btn-stop-del").hidden = !pausado;
  if (!pausado) cancelarConfirmarBorrar();
  if (cambio) pintarTituloVolcado();
}

function ocultarControles() {
  $("#dump-controls").hidden = true;
  actualizarPausa(false);
}

function confirmarBorrar() {
  const boton = $("#btn-stop-del");
  if (boton.dataset.confirmando === "si") {
    cancelarConfirmarBorrar();
    llamar("detener", "borrar");
    return;
  }
  boton.dataset.confirmando = "si";
  boton.textContent = "Pulsa otra vez para borrar";
  clearTimeout(view.confirmarBorrarTimer);
  view.confirmarBorrarTimer = setTimeout(cancelarConfirmarBorrar, CONFIRMAR_MS);
}

function pintarBarra(prefijo, etiqueta, hecho, total, velocidad, segundos, eta,
  completa, tipo = null) {
  const fraccion = total > 0 ? Math.min(1, hecho / total) : 0;
  Barras.pintar(prefijo, fraccion, tipo);

  const rotulo = $("#pr-" + prefijo + "-label");
  escribir(rotulo, etiqueta);
  rotulo.title = etiqueta;
  escribir($("#pr-" + prefijo + "-pct"), `${Math.round(fraccion * 100)}%`);
  escribir($("#pr-" + prefijo + "-bytes"),
    `${formatearGB(hecho)}/${formatearGB(total)} GB`);
  escribir($("#pr-" + prefijo + "-time"), formatearReloj(segundos));
  $("#pr-" + prefijo + "-speed").hidden = !completa;
  $("#pr-" + prefijo + "-sep").hidden = !completa;
  $("#pr-" + prefijo + "-eta").hidden = !completa;
  if (completa) {
    escribir($("#pr-" + prefijo + "-speed"),
      velocidad > 0 ? `${Math.round(velocidad / MB)} MB/s` : "—");
    escribir($("#pr-" + prefijo + "-eta"),
      eta === null || eta === undefined ? "—" : `ETA ${formatearReloj(eta)}`);
  }
}

function pintarProgreso(progreso) {
  if ($("#sec-progress").hidden) {
    $("#sec-progress").hidden = false;
    revelar("sec-progress");
  }
  pintarBarra("file", progreso.fichero,
    progreso.fichero_hecho, progreso.fichero_total, 0,
    progreso.segundos, null, false, progreso.tipo);
  $("#pr-file-note").hidden = progreso.creando !== true;
  pintarBarra("lote", progreso.lote,
    progreso.lote_hecho, progreso.lote_total, 0,
    progreso.segundos, null, false);
  pintarBarra("total", `TOTAL ${progreso.visibles_hechos}/${progreso.visibles_total}`,
    progreso.total_hecho, progreso.total_total, progreso.velocidad,
    progreso.segundos, progreso.eta, true);
  if (typeof progreso.pausado === "boolean") actualizarPausa(progreso.pausado);
}

function anadirError(texto) {
  const caja = $("#errors");
  caja.hidden = false;
  caja.append(crear("p", null, `✖ ${texto}`));
}

function bloquear(activo) {
  for (const selector of ["#dest-name", "#dest-path", "#dest-browse",
    "#work-card", "#all-days", "#days input", "#days button", "#options-open"]) {
    for (const nodo of document.querySelectorAll(selector)) nodo.disabled = activo;
  }
  $("#btn-dump").disabled = activo || !puedeVolcar();
}

// Datos de la tira de película: peso de lo elegido y miniaturas de cada
// jornada; si se eligieron clips sueltos, las del primero y último elegidos.
function jornadasPelicula(indices) {
  return indices.map((indice) => {
    const elegidos = [...(view.seleccion.get(indice) ?? [])].sort((a, b) => a - b);
    const imagen = (cual, posicion) =>
      view.imagenes.get(claveClip(indice, posicion))?.datos
        ?? view.imagenes.get(claveMiniatura(indice, cual))?.datos ?? null;
    return {
      peso: cuentaJornada(indice).necesario,
      primero: imagen("primero", elegidos[0]),
      ultimo: imagen("ultimo", elegidos[elegidos.length - 1]),
    };
  });
}

function empezarVolcado(nombre, ruta, indices, clips, crearProxies, enTarjeta) {
  cerrarAnexo();
  view.volcando = true;
  view.ajustarAlto = true;
  ocultarProxies();
  $("#sec-space").hidden = true;
  $("#sec-progress").hidden = false;
  const total = resumenSeleccion();
  const aCrear = crearProxies ? view.proxiesACrear : 0;
  view.tituloVolcado = enTarjeta
    ? `Preparando la tarjeta: ${total.proxies} proxies`
      + (aCrear > 0 ? ` + ${aCrear} a crear` : "")
      + ` · ${formatearTamano(total.tarjeta)}`
    : `Volcando ${total.brutos} brutos + ${total.proxies} proxies`
      + (aCrear > 0 ? ` + ${aCrear} a crear` : "")
      + ` · ${formatearTamano(total.necesario)}`;
  view.pausado = false;
  $("#dump-controls").hidden = false;
  actualizarPausa(false);
  pintarTituloVolcado();
  Barras.montar(jornadasPelicula(indices));
  for (const prefijo of ["file", "lote", "total"]) {
    pintarBarra(prefijo, "—", 0, 0, 0, 0, null, prefijo === "total");
  }
  $("#errors").hidden = true;
  $("#errors").replaceChildren();
  bloquear(true);
  pintarSeleccion();
  revelar("sec-progress");
  ajustarAltoVentana();
  llamar("volcar", nombre, ruta, indices, clips, crearProxies === true,
    view.opciones.premiereAuto === true, enTarjeta === true);
}

function mostrarErrorEspacio(respuesta) {
  const mensaje = typeof respuesta.mensaje === "string" && respuesta.mensaje
    ? respuesta.mensaje
    : "No se pudo comprobar el espacio libre: revisa el destino e "
      + "inténtalo de nuevo.";
  $("#space-text").textContent = `✖ ${mensaje}`;
  $("#sec-space").hidden = false;
  revelar("sec-space");
}

async function pedirVolcado() {
  if (view.pidiendo || !puedeVolcar()) return;
  view.pidiendo = true;
  $("#btn-dump").disabled = true;
  let panel = null;
  const enTarjeta = view.enTarjeta === true;
  try {
    const nombre = $("#dest-name").value;
    const ruta = $("#dest-path").value;
    const indices = indicesMarcados();
    const clips = clipsElegidos();
    const respuesta = await llamar(
      "preparar", nombre, ruta, indices, clips, false, enTarjeta);
    if (respuesta.ok !== true) {
      mostrarErrorEspacio(respuesta);
      return;
    }
    const sinProxy = Array.isArray(respuesta.sin_proxy) ? respuesta.sin_proxy : [];
    if (sinProxy.length > 0) {
      view.volcadoPendiente = { nombre, ruta, indices, clips, enTarjeta };
      panel = { sinProxy, puedeCrear: respuesta.puede_crear === true, enTarjeta };
      return;
    }
    empezarVolcado(nombre, ruta, indices, clips, false, enTarjeta);
  } finally {
    view.pidiendo = false;
    pintarSeleccion();
    if (panel) {
      mostrarProxies(panel.sinProxy, panel.puedeCrear, panel.enTarjeta);
    }
  }
}

/* ------------------------------ Resultado ------------------------------- */

function pintarResultado(evento) {
  const caja = $("#result");
  caja.className = `result ${evento.ok ? "result--ok" : "result--err"}`;
  caja.replaceChildren();

  const titulo = evento.en_tarjeta
    ? (evento.ok ? "✔ TARJETA PREPARADA" : "TARJETA PREPARADA CON ERRORES")
    : (evento.ok ? "✔ VOLCADO COMPLETADO" : "VOLCADO TERMINADO CON ERRORES");
  caja.append(crear("p", "result__title", titulo));

  if (evento.errores.length) {
    const lista = crear("div", "result__errors");
    for (const error of evento.errores) lista.append(crear("p", null, `✖ ${error}`));
    caja.append(lista);
  }

  const tabla = crear("table", "result__table");
  for (const [rotulo, valor] of evento.filas) {
    const tr = crear("tr");
    tr.append(crear("th", null, rotulo), crear("td", null, valor));
    tabla.append(tr);
  }
  caja.append(tabla);

  const falloRegistro = String(evento.registro).startsWith("No se pudo");
  caja.append(crear("p", falloRegistro ? "result__log result__log--err" : "result__log",
    evento.registro));

  caja.append(accionesFinales(evento.premiere === true));

  if (evento.premiere_auto && typeof evento.premiere_auto === "object") {
    pintarLogPremiere(evento.premiere_auto);
  }

  $("#sec-result").hidden = false;
  revelar("sec-result");
}

// Pinta el resultado de `premiere_abrir` bajo la línea del registro,
// sustituyendo la anterior si se pulsa otra vez.
function pintarLogPremiere(respuesta) {
  const caja = $("#result");
  let linea = caja.querySelector("p.result__log[data-premiere]");
  if (!linea) {
    linea = crear("p", "result__log");
    linea.dataset.premiere = "si";
    const registro = caja.querySelector("p.result__log:not([data-premiere])");
    if (registro) registro.after(linea);
    else caja.append(linea);
  }
  linea.classList.toggle("result__log--err", respuesta.ok !== true);
  escribir(linea, typeof respuesta.texto === "string" ? respuesta.texto : "");
}

// Botón que crea el proyecto de Premiere y lo abre en un solo clic.
function botonPremiere() {
  const boton = crear("button", "btn btn--primary",
    "Crear proyecto de Premiere y abrirlo");
  boton.type = "button";
  boton.addEventListener("click", async () => {
    boton.disabled = true;
    const respuesta = await llamar("premiere_abrir");
    pintarLogPremiere(respuesta);
    const texto = typeof respuesta.texto === "string" ? respuesta.texto : "";
    const creado = respuesta.ok === true
      || texto.startsWith("Proyecto de Premiere creado");
    boton.textContent = creado
      ? "Abrir proyecto de Premiere"
      : "Crear proyecto de Premiere y abrirlo";
    boton.disabled = false;
  });
  return boton;
}

// Botones del final, tanto si el volcado terminó como si se detuvo.
function accionesFinales(premiere = false) {
  const acciones = crear("div", "result__actions");
  if (premiere) acciones.append(botonPremiere());
  const salir = crear("button", premiere ? "btn" : "btn btn--primary", "Salir");
  salir.type = "button";
  salir.addEventListener("click", () => llamar("salir"));
  const reiniciar = crear("button", "btn", "Reiniciar");
  reiniciar.type = "button";
  reiniciar.addEventListener("click", reiniciarSesion);
  acciones.append(salir, reiniciar);
  return acciones;
}

// Vuelve al principio: Python deja la sesión limpia y la página se recarga,
// con lo que busca la tarjeta otra vez como al abrir.
async function reiniciarSesion() {
  if (await llamar("reiniciar") === true) location.reload();
}

function terminar(evento) {
  view.volcando = false;
  view.terminado = true;
  ocultarControles();
  pintarResultado(evento);
}

function terminarDetenido(evento) {
  view.volcando = false;
  view.terminado = true;
  ocultarControles();
  for (const error of evento.errores ?? []) anadirError(error);

  const prefijo = evento.en_tarjeta ? "Preparación detenida." : "Volcado detenido.";
  const linea = evento.modo === "conservar"
    ? `${prefijo} Se conservan ${evento.copiados} ficheros copiados. `
      + `${evento.registro}`
    : `${prefijo} Se borraron `
      + `${evento.borrados} ficheros copiados en esta sesión.`;

  const caja = $("#result");
  caja.className = "result result--detenido";
  caja.replaceChildren(crear("p", "result__log", linea));

  caja.append(accionesFinales());

  $("#sec-result").hidden = false;
  revelar("sec-result");
}

/* ---------------------------- Eventos de Python ------------------------- */

function recibir(eventos) {
  for (const evento of eventos) aplicar(evento);
}
window.recibir = recibir;

function aplicar(evento) {
  switch (evento.type) {
    case "buscando":
      ocultarTarjetaExtra();
      ocultarDesdeTarjeta();
      mostrarEstado("spin", "", "Buscando tarjeta SD de Sony...", true);
      break;

    case "tarjetas":
      mostrarTarjetas(evento.rutas);
      break;

    case "sin_tarjeta":
      mostrarSinTarjeta(evento.mensaje);
      break;

    case "escaneando":
      ocultarTarjetaExtra();
      ocultarDesdeTarjeta();
      mostrarEstado("spin", "", "Escaneando la tarjeta...", true);
      break;

    case "tarjeta": {
      ocultarTarjetaExtra();
      reiniciarModoTarjeta();
      if (evento.vacia) {
        ocultarDesdeTarjeta();
        mostrarEstado("warn", "!",
          "La tarjeta no contiene ningún bruto en PRIVATE\\M4ROOT\\CLIP");
        break;
      }
      mostrarEstado("ok", "✔", `Tarjeta SD detectada en ${evento.ruta}`);
      pintarResumen(evento.resumen);
      pintarJornadas(evento.jornadas);
      $("#sec-summary").hidden = false;
      $("#sec-dest").hidden = false;
      $("#sec-days").hidden = false;
      const nombre = $("#dest-name");
      nombre.value = nombrePorDefecto();
      nombre.setSelectionRange(nombre.value.length, nombre.value.length);
      $("#dest-path").value = "";
      $("#dest-path").placeholder = evento.escritorio || "Escritorio";
      view.nombreTocado = false;
      revisarDestino();
      revelar("sec-summary");
      break;
    }

    case "miniatura":
      pintarMiniatura(evento);
      break;

    case "miniatura_clip":
      pintarMiniaturaClip(evento);
      break;

    case "aviso":
      avisar(evento.texto);
      break;

    case "progreso":
      pintarProgreso(evento);
      break;

    case "error":
      anadirError(evento.texto);
      break;

    case "fin":
      terminar(evento);
      break;

    case "detenido":
      terminarDetenido(evento);
      break;

    case "cancelado":
      view.volcando = false;
      ocultarControles();
      avisar("Volcado cancelado.");
      break;
  }
}

/* ------------------------------- Opciones -------------------------------- */

function pintarOpciones() {
  $("#opt-premiere-auto").checked = view.opciones.premiereAuto === true;
  $("#opt-premiere-version").value = view.opciones.premiereVersion;
  actualizarOpciones();
}

function actualizarOpciones() {
  const activo = $("#opt-premiere-auto").checked;
  $("#opt-premiere-version").disabled = !activo;
  $("#options-version-row").classList.toggle("is-off", !activo);
}

function abrirOpciones() {
  const modal = $("#options-modal");
  if (!modal.hidden) return;
  pintarOpciones();
  modal.hidden = false;
  document.querySelector(".app").inert = true;
  $("#options-open").setAttribute("aria-expanded", "true");
  $("#opt-premiere-auto").focus();
}

function cerrarOpciones() {
  const modal = $("#options-modal");
  if (modal.hidden) return;
  modal.hidden = true;
  document.querySelector(".app").inert = false;
  $("#options-open").setAttribute("aria-expanded", "false");
  $("#options-open").focus();
}

function guardarOpciones() {
  view.opciones.premiereAuto = $("#opt-premiere-auto").checked;
  view.opciones.premiereVersion = $("#opt-premiere-version").value;
  cerrarOpciones();
  pintarTarjeta();
}

function contenerFocoModal(evento) {
  const modal = $("#options-modal");
  if (modal.hidden || evento.key !== "Tab") return;
  const enfocables = [...modal.querySelectorAll("button, input, select")]
    .filter((nodo) => !nodo.disabled);
  if (enfocables.length === 0) return;
  const primero = enfocables[0];
  const ultimo = enfocables[enfocables.length - 1];
  if (evento.shiftKey && document.activeElement === primero) {
    evento.preventDefault();
    ultimo.focus();
  } else if (!evento.shiftKey && document.activeElement === ultimo) {
    evento.preventDefault();
    primero.focus();
  }
}

/* ------------------------------- Controles ------------------------------ */

function conectarControles() {
  $("#options-open").addEventListener("click", abrirOpciones);
  $("#options-save").addEventListener("click", guardarOpciones);
  $("#options-discard").addEventListener("click", cerrarOpciones);
  $("#opt-premiere-auto").addEventListener("change", actualizarOpciones);

  $("#card-use").addEventListener("click", () => {
    const texto = $("#card-input").value;
    if (texto.trim()) llamar("usar_tarjeta", texto);
  });
  $("#card-input").addEventListener("keydown", (evento) => {
    if (evento.key === "Enter") $("#card-use").click();
  });
  $("#card-search").addEventListener("click", () => llamar("buscar_de_nuevo"));

  $("#dest-name").addEventListener("input", () => {
    view.nombreTocado = true;
    revisarDestino();
  });
  $("#dest-name").addEventListener("blur", () => {
    view.nombreTocado = true;
    revisarDestino();
  });
  $("#dest-path").addEventListener("input", revisarDestino);
  for (const selector of ["#dest-name", "#dest-path"]) {
    $(selector).addEventListener("keydown", (evento) => {
      if (evento.key === "Enter" && !$("#btn-dump").disabled) {
        evento.preventDefault();
        $("#btn-dump").click();
      }
    });
  }
  $("#dest-browse").addEventListener("click", async () => {
    const ruta = await llamar("examinar", $("#dest-path").value);
    if (typeof ruta === "string" && ruta) {
      $("#dest-path").value = ruta;
      revisarDestino();
    }
  });

  $("#work-card").addEventListener("change", (evento) => {
    if (view.pidiendo || view.volcando || view.terminado) {
      evento.target.checked = !evento.target.checked;
      return;
    }
    $("#sec-space").hidden = true;
    if (evento.target.checked) {
      view.seleccionGuardada = copiarSeleccion();
      if (indicesMarcados().length > 1) {
        for (const jornada of view.jornadas) {
          view.seleccion.set(jornada.indice, new Set());
        }
        view.ancla = null;
      }
    } else {
      restaurarSeleccion(view.seleccionGuardada);
      view.seleccionGuardada = null;
      view.ancla = null;
    }
    view.enTarjeta = evento.target.checked;
    aplicarModoTarjeta();
    pintarSeleccion();
  });
  $("#all-days").addEventListener("change", (evento) => {
    if (view.enTarjeta) return;
    for (const jornada of view.jornadas) {
      elegirJornada(jornada.indice, evento.target.checked);
    }
    pintarSeleccion();
  });
  // Casilla de una jornada: entera o nada (a medias, un clic la completa).
  $("#days").addEventListener("change", (evento) => {
    const check = evento.target;
    if (!(check instanceof HTMLInputElement) || !check.dataset.indice) return;
    const indice = Number(check.dataset.indice);
    elegirJornada(indice, check.checked);
    if (check.checked) limitarAJornada(indice);
    pintarSeleccion();
  });
  document.addEventListener("keydown", (evento) => {
    contenerFocoModal(evento);
    if (evento.key === "Escape" && !$("#options-modal").hidden) {
      evento.preventDefault();
      cerrarOpciones();
      return;
    }
    if (evento.key !== "Escape" || view.abierta === null) return;
    const indice = view.abierta;
    cerrarAnexo();
    document.querySelector(`.day__pick[data-indice="${indice}"]`)?.focus();
  });

  $("#btn-dump").addEventListener("click", pedirVolcado);
  $("#btn-pause").addEventListener("click", () => {
    llamar(view.pausado ? "reanudar" : "pausar");
  });
  $("#btn-stop-keep").addEventListener("click", () => llamar("detener", "conservar"));
  $("#btn-stop-del").addEventListener("click", confirmarBorrar);
  $("#space-continue").addEventListener("click", () => {
    if (!puedeVolcar()) return;
    empezarVolcado($("#dest-name").value, $("#dest-path").value, indicesMarcados(),
      clipsElegidos(), false, view.enTarjeta);
  });
  $("#space-cancel").addEventListener("click", () => {
    $("#sec-space").hidden = true;
  });

  $("#proxies-create").addEventListener("click", async () => {
    const pendiente = view.volcadoPendiente;
    if (!pendiente || view.pidiendo) return;
    view.pidiendo = true;
    $("#btn-dump").disabled = true;
    $("#proxies-create").disabled = true;
    $("#proxies-skip").disabled = true;
    try {
      const { nombre, ruta, indices, clips, enTarjeta } = pendiente;
      const respuesta = await llamar(
        "preparar", nombre, ruta, indices, clips, true, enTarjeta === true);
      ocultarProxies();
      if (respuesta.ok !== true) {
        mostrarErrorEspacio(respuesta);
        return;
      }
      view.proxiesACrear = Number(respuesta.a_crear) || 0;
      empezarVolcado(nombre, ruta, indices, clips, true, enTarjeta === true);
    } finally {
      view.pidiendo = false;
      $("#proxies-create").disabled = false;
      $("#proxies-skip").disabled = false;
      pintarSeleccion();
    }
  });
  $("#proxies-skip").addEventListener("click", () => {
    const pendiente = view.volcadoPendiente;
    if (!pendiente) return;
    ocultarProxies();
    empezarVolcado(pendiente.nombre, pendiente.ruta, pendiente.indices,
      pendiente.clips, false, pendiente.enTarjeta === true);
  });
}

function conectarApi() {
  if (view.api || !window.pywebview || !window.pywebview.api) return;
  view.api = window.pywebview.api;
  llamar("iniciar");
}

document.addEventListener("DOMContentLoaded", () => {
  conectarControles();
  vigilarAltoVentana();
  conectarApi();
});
window.addEventListener("pywebviewready", conectarApi);
