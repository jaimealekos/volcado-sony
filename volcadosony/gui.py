# -*- coding: utf-8 -*-
r"""
Ventana de VolcadoSony: expone `Api` a la vista, lanza búsqueda, escaneo y
volcado en hilos, y entrega los eventos a la vista desde un único `Emisor`.

Sin lógica de negocio: tarjetas, clips, jornadas, espacio y copia los decide
`nucleo`. Aquí solo vive lo que necesita la ventana: el hilo de entrega, los
hilos de trabajo, el diálogo nativo de carpeta y la cancelación al cerrar.
"""

import base64
import dataclasses
import itertools
import json
import logging
import os
import subprocess
import sys
import threading
from datetime import date
from pathlib import Path

import webview

from . import nucleo, proxies
from . import premiere as prproj

log = logging.getLogger(__name__)

INTERVALO_UI_MS = 100          # cadencia máxima de entrega de eventos a la vista
ESPERA_CIERRE_S = 5.0          # espera máxima al hilo de volcado al cerrar
VENTANA_OCULTA_ENV = "VOLCADO_VENTANA_OCULTA"
TITULO = "VolcadoSony"
ANCHO = 1000
ALTO = 820
TAMANO_MINIMO = (820, 600)
FONDO = "#0C0C10"              # --bg de la vista: sin destello blanco al abrir
VISTA = "index.html"
ICONO = "VolcadoSony.ico"
APP_ID = "VolcadoSony.VolcadoSony.2"


# ------------------------------- Utilería --------------------------------- #

def ruta_vista() -> Path:
    """`ui/index.html`: dentro del exe en `sys._MEIPASS`, junto al módulo si no."""
    congelado = getattr(sys, "_MEIPASS", None)
    if congelado:
        return Path(congelado) / "volcadosony" / "ui" / VISTA
    return Path(__file__).resolve().parent / "ui" / VISTA


def ruta_icono() -> Path:
    """`recursos/VolcadoSony.ico`: en `sys._MEIPASS` dentro del exe, en la raíz
    del repositorio si no."""
    congelado = getattr(sys, "_MEIPASS", None)
    base = Path(congelado) if congelado else Path(__file__).resolve().parent.parent
    return base / "recursos" / ICONO


def abrir_con_sistema(ruta: Path) -> None:
    """Abre `ruta` con el programa asociado del sistema (Premiere en Windows
    y macOS)."""
    if os.name == "nt":
        os.startfile(str(ruta))
    else:
        subprocess.Popen(["open", str(ruta)])


def _identidad_windows() -> None:
    """Identidad propia en la barra de tareas: con ella Windows muestra el icono
    de la ventana y no agrupa VolcadoSony con otros programas de Python."""
    if os.name != "nt":
        return
    try:
        import ctypes
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(APP_ID)
    except (OSError, AttributeError) as e:
        log.warning("No se pudo fijar la identidad de la barra de tareas: %s", e)


class _VentanaDiferida:
    """Ventana real todavía sin crear: `js_api` obliga a tener `Api` antes."""

    def __init__(self) -> None:
        self.real = None

    def evaluate_js(self, js: str) -> object:
        return self.real.evaluate_js(js) if self.real is not None else None

    def create_file_dialog(self, *args: object, **kwargs: object) -> object:
        if self.real is None:
            return None
        return self.real.create_file_dialog(*args, **kwargs)

    def destroy(self) -> None:
        if self.real is not None:
            self.real.destroy()

    def crecer(self, falta: int, alto_maximo: int, cima: int) -> None:
        """Suma `falta` px al alto sin pasar de `alto_maximo` y, si la ventana
        se saldría por abajo, la sube (sin pasar de `cima`)."""
        if self.real is None:
            return
        alto = min(self.real.height + falta, alto_maximo)
        if alto <= self.real.height:
            return
        arriba = max(cima, min(self.real.y, cima + alto_maximo - alto))
        self.real.resize(self.real.width, alto)
        self.real.move(self.real.x, arriba)


# ------------------------- Entrega de eventos a la vista ------------------ #

class Emisor:
    """Entrega lo pendiente desde un solo hilo, como mucho cada `intervalo`.

    De varios `progreso` seguidos solo queda el último, en el lugar del primero:
    nunca adelanta a lo que le precedía.
    """

    def __init__(self, ventana: object,
                 intervalo: float = INTERVALO_UI_MS / 1000) -> None:
        self._ventana = ventana
        self._intervalo = intervalo
        self._lock = threading.Lock()
        self._pendientes: dict[object, dict] = {}
        self._serie = itertools.count()
        self._parar = threading.Event()
        self._hilo: threading.Thread | None = None

    def emitir(self, evento: dict) -> None:
        """Encola `evento`; se puede llamar desde cualquier hilo y no bloquea."""
        clave = "progreso" if evento.get("type") == "progreso" else next(self._serie)
        with self._lock:
            self._pendientes[clave] = evento

    def arrancar(self) -> None:
        if self._hilo is None:
            self._hilo = threading.Thread(target=self._run, daemon=True)
            self._hilo.start()

    def parar(self) -> None:
        self._parar.set()
        if self._hilo is not None and self._hilo is not threading.current_thread():
            self._hilo.join(1.0)

    def vaciar(self) -> None:
        """Entrega ahora lo pendiente, en una sola llamada a la vista."""
        with self._lock:
            lote = list(self._pendientes.values())
            self._pendientes = {}
        if lote:
            self._ventana.evaluate_js(
                "recibir(" + json.dumps(lote, ensure_ascii=False) + ")")

    def _run(self) -> None:
        while not self._parar.wait(self._intervalo):
            try:
                self.vaciar()
            except Exception:
                log.exception("No se pudieron entregar los eventos a la vista")


# ----------------------------------- Api ---------------------------------- #

class Api:
    """Métodos que llama la vista. Ninguno bloquea más de un instante."""

    def __init__(self, ruta_argumento: str | None, ventana: object) -> None:
        self._ruta_argumento = ruta_argumento
        self._ventana = ventana
        self._emisor = Emisor(ventana)
        self._emisor.arrancar()

        self._jornadas: list[nucleo.Jornada] = []
        self._escaneo = 0  # sube con cada escaneo; las miniaturas de uno viejo se descartan
        self._miniaturas_pedidas: set[tuple[int, int]] = set()  # (escaneo, jornada)
        self._cancelar = threading.Event()
        self._pausa = threading.Event()
        self._modo_detener: str | None = None
        self._medidas: dict[Path, proxies.Medidas] = {}
        self._lock_volcado = threading.Lock()
        self._hilo_volcado: threading.Thread | None = None
        self._volcado_iniciado = False
        self._premiere_destino: Path | None = None
        self._premiere_brutos: list[Path] = []
        self._premiere_proyecto: Path | None = None
        self._premiere_tarjeta: date | None = None

    # ----------------------------- Eventos --------------------------------- #

    def _avisar(self, texto: str) -> None:
        self._emisor.emitir({"type": "aviso", "texto": texto})

    def _sin_tarjeta(self, mensaje: str) -> None:
        self._emisor.emitir({"type": "sin_tarjeta", "mensaje": mensaje})

    def _escanear_tarjeta(self, origen: Path) -> None:
        self._escaneo += 1
        escaneo = self._escaneo
        try:
            self._emisor.emitir({"type": "escaneando", "ruta": str(origen)})
            clips, huerfanos = nucleo.escanear(origen, self._avisar)
            jornadas = nucleo.agrupar_jornadas(clips)
            self._jornadas = jornadas
            self._emisor.emitir({
                "type": "tarjeta",
                "ruta": str(origen),
                "resumen": nucleo.resumen_tarjeta(clips, huerfanos, origen),
                "jornadas": [nucleo.describir_jornada(j, len(jornadas))
                             for j in jornadas],
                "escritorio": str(nucleo.escritorio(self._avisar)),
                "vacia": not clips,
            })
        except Exception as e:
            log.exception("Falló el escaneo de %s", origen)
            self._sin_tarjeta(f"No se pudo escanear la tarjeta {origen}: {e}")
            return
        try:
            for jornada in jornadas:
                if escaneo != self._escaneo:
                    return
                self._emitir_miniaturas(jornada)
        except Exception as e:
            log.exception("Fallaron las miniaturas de %s", origen)
            self._avisar(f"No se pudieron sacar las miniaturas de {origen}: {e}")

    def _emitir_miniaturas(self, jornada: nucleo.Jornada) -> None:
        """Emite la miniatura del primer clip y, si hay más, del último."""
        parejas = [("primero", jornada.clips[0])]
        if len(jornada.clips) > 1:
            parejas.append(("ultimo", jornada.clips[-1]))
        for cual, clip in parejas:
            datos = nucleo.miniatura(clip, self._avisar)
            datos_url = None
            if datos:
                datos_url = ("data:image/jpeg;base64,"
                             + base64.b64encode(datos).decode("ascii"))
            self._emisor.emitir({
                "type": "miniatura",
                "indice": jornada.indice,
                "cual": cual,
                "nombre": clip.ruta.name,
                "datos": datos_url,
            })

    def _emitir_miniaturas_clips(self, jornada: nucleo.Jornada,
                                 escaneo: int) -> None:
        """Emite la miniatura de cada clip de la jornada, en orden."""
        try:
            for posicion, clip in enumerate(jornada.clips):
                if escaneo != self._escaneo:
                    return
                datos = nucleo.miniatura(clip, self._avisar)
                self._emisor.emitir({
                    "type": "miniatura_clip",
                    "indice": jornada.indice,
                    "posicion": posicion,
                    "datos": ("data:image/jpeg;base64,"
                              + base64.b64encode(datos).decode("ascii")
                              if datos else None),
                })
        except Exception as e:
            log.exception("Fallaron las miniaturas de la jornada %s",
                          jornada.indice)
            self._avisar(f"No se pudieron sacar las miniaturas del lote "
                         f"{jornada.indice}: {e}")

    def _detectar(self) -> None:
        try:
            tarjetas = nucleo.detectar_tarjetas(self._avisar)
            if not tarjetas:
                self._sin_tarjeta(
                    r"No se ha encontrado ninguna unidad con PRIVATE\M4ROOT\CLIP")
            elif len(tarjetas) == 1:
                self._escanear_tarjeta(tarjetas[0])
            else:
                self._emisor.emitir(
                    {"type": "tarjetas", "rutas": [str(t) for t in tarjetas]})
        except Exception as e:
            log.exception("Falló la búsqueda de tarjetas")
            self._sin_tarjeta(f"No se pudo buscar la tarjeta SD: {e}")

    def _buscar(self) -> None:
        try:
            if self._ruta_argumento:
                origen = Path(self._ruta_argumento)
                if nucleo.es_tarjeta(origen):
                    self._escanear_tarjeta(origen)
                else:
                    self._sin_tarjeta(
                        f"La ruta {origen} no contiene PRIVATE\\M4ROOT\\CLIP")
                return
            self._detectar()
        except Exception as e:
            log.exception("Falló la búsqueda inicial de la tarjeta")
            self._sin_tarjeta(f"No se pudo buscar la tarjeta SD: {e}")

    # ------------------------- Métodos de la vista ------------------------- #

    def iniciar(self) -> None:
        """Busca la tarjeta al abrir: la del argumento o la que haya conectada."""
        self._emisor.emitir({"type": "buscando"})
        threading.Thread(target=self._buscar, daemon=True).start()

    def usar_tarjeta(self, texto: str) -> None:
        origen = nucleo.ruta_unidad(texto)
        if nucleo.es_tarjeta(origen):
            threading.Thread(target=self._escanear_tarjeta, args=(origen,),
                             daemon=True).start()
        else:
            self._sin_tarjeta(
                f"{origen} no contiene la estructura Sony "
                r"(PRIVATE\M4ROOT\CLIP).")

    def buscar_de_nuevo(self) -> None:
        self._emisor.emitir({"type": "buscando"})
        threading.Thread(target=self._detectar, daemon=True).start()

    def miniaturas_jornada(self, indice: int) -> bool:
        """Saca en un hilo la miniatura de cada clip de la jornada `indice`
        (para elegir clips sueltos). Una vez por jornada y escaneo."""
        indice = int(indice)
        jornada = next((j for j in self._jornadas if j.indice == indice), None)
        if jornada is None:
            self._error(f"No existe el lote {indice} en la tarjeta escaneada.")
            return False
        with self._lock_volcado:
            if (self._escaneo, indice) in self._miniaturas_pedidas:
                return True
            self._miniaturas_pedidas.add((self._escaneo, indice))
        threading.Thread(target=self._emitir_miniaturas_clips,
                         args=(jornada, self._escaneo), daemon=True).start()
        return True

    def examinar(self, ruta_actual: str) -> str:
        inicial = ruta_actual.strip() if ruta_actual else ""
        inicial = inicial or str(nucleo.escritorio(self._avisar))
        try:
            elegidas = self._ventana.create_file_dialog(
                webview.FOLDER_DIALOG, directory=inicial)
        except Exception as e:
            self._avisar(f"No se pudo abrir el selector de carpetas: {e}")
            return ""
        return str(elegidas[0]) if elegidas else ""

    def revisar_destino(self, nombre: str, ruta: str) -> dict:
        saneado = nucleo.sanear_nombre(nombre)
        base = Path(ruta) if ruta and ruta.strip() else nucleo.escritorio(self._avisar)
        destino = base / saneado
        return {
            "destino": str(destino),
            "existe": destino.exists(),
            "valido": bool(saneado),
        }

    def preparar(self, nombre: str, ruta: str, indices: list[int],
                 clips: dict | None = None, crear_proxies: bool = False,
                 en_tarjeta: bool = False) -> dict:
        """Comprueba el espacio de lo elegido antes de volcar.

        Sin `crear_proxies` solo informa de los brutos sin proxy; con él los
        mide y suma su estimación al espacio necesario. Con `en_tarjeta`, el
        espacio se comprueba en la tarjeta y solo se cuentan los proxies."""
        seleccion = self._seleccion(indices, clips)
        if en_tarjeta and not seleccion:
            return {
                "ok": False,
                "mensaje": "No hay ningún clip seleccionado para preparar.",
            }
        if en_tarjeta:
            base = seleccion[0].ruta.parent
        else:
            base = (Path(ruta) if ruta and ruta.strip()
                    else nucleo.escritorio(self._avisar))
        if crear_proxies:
            pendientes = (nucleo.sin_proxy_en_tarjeta(seleccion)
                          if en_tarjeta else seleccion)
            self._medidas = nucleo.medir_sin_proxy(pendientes, self._avisar)
            necesario = (nucleo.espacio_en_tarjeta(seleccion, self._medidas)
                         if en_tarjeta
                         else nucleo.espacio_necesario(seleccion, self._medidas))
            extra: dict = {"a_crear": len(self._medidas)}
        elif en_tarjeta:
            necesario = nucleo.espacio_en_tarjeta(seleccion)
            extra = {
                "sin_proxy": [c.ruta.name for c in
                              nucleo.sin_proxy_en_tarjeta(seleccion)],
                "puede_crear": proxies.ffmpeg_ruta() is not None,
            }
        else:
            necesario = nucleo.espacio_necesario(seleccion)
            extra = {
                "sin_proxy": [c.ruta.name for c in nucleo.sin_proxy(seleccion)],
                "puede_crear": proxies.ffmpeg_ruta() is not None,
            }
        try:
            libre = nucleo.comprobar_espacio(base, necesario)
        except OSError as e:
            self._avisar(
                f"No se pudo comprobar el espacio libre en "
                f"{base.resolve().anchor}: se continúa sin comprobarlo ({e})")
            return {"ok": True, **extra}
        if not nucleo.hay_espacio(libre, necesario):
            return {
                "ok": False,
                "mensaje": (
                    f"Espacio insuficiente: se necesitan {nucleo.gb(necesario)} "
                    f"y solo hay {nucleo.gb(libre)} libres en "
                    f"{base.resolve().anchor}"),
                **extra,
            }
        return {"ok": True, **extra}

    def volcar(self, nombre: str, ruta: str, indices: list[int],
               clips: dict | None = None, crear_proxies: bool = False,
               premiere_auto: bool = False, en_tarjeta: bool = False) -> None:
        """Copia lo elegido en un hilo; una sola vez por sesión.

        `indices`: jornadas marcadas. `clips`: para las jornadas elegidas clip
        a clip, {"indice": [posiciones dentro de la jornada]}. `crear_proxies`
        añade la creación de los proxies medidos en `preparar`. Con
        `premiere_auto`, al terminar se crea el proyecto de Premiere en el
        destino, sin abrirlo ni ofrecer el botón manual. Con `en_tarjeta`,
        `nombre` y `ruta` se ignoran y solo se preparan los proxies en la
        tarjeta."""
        if en_tarjeta:
            if len({int(i) for i in indices}) > 1:
                self._error(
                    "Para trabajar desde la tarjeta elige una sola jornada.")
                return
        else:
            saneado = nucleo.sanear_nombre(nombre)
            if not saneado:
                self._error("El nombre de la carpeta Destino no puede estar vacío.")
                return
        seleccion = self._seleccion(indices, clips)
        if not seleccion:
            self._error("No hay ningún clip seleccionado para volcar.")
            return
        with self._lock_volcado:
            if self._volcado_iniciado:
                self._error("El volcado ya se ha realizado en esta sesión.")
                return
            self._volcado_iniciado = True
        if en_tarjeta:
            destino = seleccion[0].ruta.parent
        else:
            base = (Path(ruta) if ruta and ruta.strip()
                    else nucleo.escritorio(self._avisar))
            destino = base / saneado
        self._cancelar.clear()
        self._pausa.clear()
        self._modo_detener = None
        medidas = self._medidas if crear_proxies else None
        self._hilo_volcado = threading.Thread(
            target=self._copiar, args=(seleccion, destino, medidas,
                                       premiere_auto, en_tarjeta),
            daemon=True)
        self._hilo_volcado.start()

    def reiniciar(self) -> bool:
        """Deja la sesión como recién abierta para otro volcado.

        Solo con el volcado ya terminado o detenido. La vista recarga la página
        después, y su `iniciar` vuelve a buscar la tarjeta."""
        with self._lock_volcado:
            if self._hilo_volcado is not None and self._hilo_volcado.is_alive():
                self._error("No se puede reiniciar con un volcado en curso.")
                return False
            self._volcado_iniciado = False
            self._hilo_volcado = None
        self._cancelar.clear()
        self._pausa.clear()
        self._modo_detener = None
        self._jornadas = []
        self._medidas = {}
        self._premiere_destino = None
        self._premiere_brutos = []
        self._premiere_proyecto = None
        self._premiere_tarjeta = None
        self._escaneo += 1
        return True

    def premiere_abrir(self) -> dict:
        """Crea el proyecto de Premiere del último volcado y lo abre.

        Bloquea lo que tarde en crearse el fichero (menos de un segundo). Si
        una llamada anterior ya lo creó, solo vuelve a abrirlo."""
        if self._premiere_destino is None:
            return {
                "ok": False,
                "texto": "No hay ningún volcado terminado para crear el "
                         "proyecto de Premiere.",
            }
        creado = self._crear_premiere()
        if not creado["ok"]:
            return creado
        ruta = self._premiere_proyecto
        try:
            abrir_con_sistema(ruta)
        except OSError as e:
            return {
                "ok": False,
                "texto": f"Proyecto de Premiere creado en {ruta}, pero no se "
                         f"pudo abrir: {e}. Ábrelo a mano.",
            }
        return {
            "ok": True,
            "texto": f"Proyecto de Premiere creado y abierto: {ruta}",
        }

    def _generar_premiere(self) -> dict:
        """Crea el proyecto al terminar el volcado, sin abrirlo.

        La opción automática está marcada por defecto en la vista: devuelve
        `{"ok", "texto"}` para que el resultado diga si se creó o por qué no."""
        if not self._premiere_brutos:
            return {
                "ok": False,
                "texto": "No se generó el proyecto de Premiere: no se copió "
                         "ningún bruto.",
            }
        if not prproj.PLANTILLA.is_file():
            return {
                "ok": False,
                "texto": "No se generó el proyecto de Premiere: no existe la "
                         f"plantilla {prproj.PLANTILLA}.",
            }
        return self._crear_premiere()

    def _crear_premiere(self) -> dict:
        """Crea una sola vez el proyecto del último volcado; no lo abre."""
        if self._premiere_proyecto is not None:
            return {
                "ok": True,
                "texto": ("Proyecto de Premiere creado: "
                          f"{self._premiere_proyecto}"),
            }
        try:
            if self._premiere_tarjeta is not None:
                self._premiere_proyecto = prproj.proyecto_de_volcado(
                    self._premiere_destino, self._premiere_brutos, self._avisar,
                    carpeta_xml="",
                    carpeta_proxies=nucleo.CARPETA_PROXIES_TARJETA,
                    nombre=nucleo.nombre_proyecto_tarjeta(self._premiere_tarjeta))
            else:
                self._premiere_proyecto = prproj.proyecto_de_volcado(
                    self._premiere_destino, self._premiere_brutos, self._avisar)
        except Exception as e:
            log.exception("No se pudo crear el proyecto de Premiere en %s",
                          self._premiere_destino)
            return {
                "ok": False,
                "texto": f"No se pudo crear el proyecto de Premiere: {e}",
            }
        return {
            "ok": True,
            "texto": f"Proyecto de Premiere creado: {self._premiere_proyecto}",
        }

    def pausar(self) -> None:
        """Pone en pausa el volcado en curso."""
        if not self._volcado_activo():
            self._error("No hay ningún volcado en curso para pausar.")
            return
        self._pausa.set()

    def reanudar(self) -> None:
        """Quita la pausa del volcado en curso."""
        if not self._volcado_activo():
            self._error("No hay ningún volcado en curso que reanudar.")
            return
        self._pausa.clear()

    def detener(self, modo: str) -> None:
        """Detiene el volcado: `modo` es "conservar" o "borrar"."""
        if modo not in ("conservar", "borrar"):
            self._error(f"Modo de detención no válido: {modo!r}. "
                        "Usa «conservar» o «borrar».")
            return
        if not self._volcado_activo():
            self._error("No hay ningún volcado en curso que detener.")
            return
        self._modo_detener = modo
        self._cancelar.set()
        self._pausa.clear()

    def _volcado_activo(self) -> bool:
        return (self._hilo_volcado is not None
                and self._hilo_volcado.is_alive())

    def salir(self) -> None:
        self._ventana.destroy()

    def ajustar_ventana(self, falta: int, alto_maximo: int, cima: int) -> None:
        """Hace crecer la ventana `falta` px para que el contenido quepa sin
        scroll, dentro del área útil de la pantalla (`cima`, `alto_maximo`,
        medidos por la vista). Solo la agranda."""
        falta, alto_maximo, cima = int(falta), int(alto_maximo), int(cima)
        if falta <= 0 or alto_maximo < TAMANO_MINIMO[1]:
            self._error(f"Ajuste de ventana no válido: falta {falta} px, "
                        f"alto máximo {alto_maximo} px.")
            return
        self._ventana.crecer(falta, alto_maximo, cima)

    # ----------------------------- Volcado --------------------------------- #

    def _seleccion(self, indices: list[int],
                   clips: dict | None = None) -> list[nucleo.Clip]:
        """Clips de las jornadas marcadas. `clips` ({"indice": [posiciones]})
        limita una jornada a los clips elegidos uno a uno; sin entrada, entera."""
        marcadas = {int(i) for i in indices}
        elegidos = {int(k): {int(p) for p in v} for k, v in (clips or {}).items()}
        seleccion = []
        for j in self._jornadas:
            if j.indice not in marcadas:
                continue
            if j.indice in elegidos:
                seleccion.extend(c for p, c in enumerate(j.clips)
                                 if p in elegidos[j.indice])
            else:
                seleccion.extend(j.clips)
        return seleccion

    def _progreso(self, progreso: nucleo.Progreso) -> None:
        velocidad = (progreso.total_hecho / progreso.segundos
                     if progreso.segundos > 0 else 0.0)
        datos = dataclasses.asdict(progreso)
        datos.update({
            "type": "progreso",
            "velocidad": velocidad,
            "eta": ((progreso.total_total - progreso.total_hecho) / velocidad
                    if velocidad > 0 else None),
        })
        self._emisor.emitir(datos)

    def _error(self, texto: str) -> None:
        self._emisor.emitir({"type": "error", "texto": texto})

    def _copiar(self, seleccion: list[nucleo.Clip], destino: Path,
                medidas: dict[Path, proxies.Medidas] | None = None,
                premiere_auto: bool = False, en_tarjeta: bool = False) -> None:
        try:
            try:
                if en_tarjeta:
                    resultados, errores, segundos = nucleo.volcar(
                        seleccion, destino, self._avisar, self._progreso,
                        self._error, self._cancelar, self._pausa, medidas,
                        en_tarjeta=True)
                else:
                    resultados, errores, segundos = nucleo.volcar(
                        seleccion, destino, self._avisar, self._progreso,
                        self._error, self._cancelar, self._pausa, medidas)
            except nucleo.Cancelado as e:
                self._detener_volcado(e, destino, en_tarjeta)
                return

            self._modo_detener = None
            self._pausa.clear()
            resumen = nucleo.resumen_final(
                resultados, errores, segundos, destino,
                brutos_en_tarjeta=len(seleccion) if en_tarjeta else None)
            self._premiere_destino = destino
            self._premiere_tarjeta = seleccion[0].fecha if en_tarjeta else None
            if en_tarjeta:
                self._premiere_brutos = [c.ruta for c in seleccion]
            else:
                self._premiere_brutos = [
                    r[1] for r in resultados
                    if r[2] == "bruto"
                    and r[3] in ("copiado", "omitido", "reemplazado")]
            disponible = (bool(self._premiere_brutos)
                          and prproj.PLANTILLA.is_file())
            auto = self._generar_premiere() if premiere_auto else None
            registro = (f"Brutos sin tocar en {destino}" if en_tarjeta
                        else self._guardar_registro(
                            resultados, errores, segundos, destino))
            self._emisor.emitir({
                "type": "fin",
                "ok": resumen["ok"],
                "filas": resumen["filas"],
                "errores": errores,
                "registro": registro,
                "premiere": disponible and not premiere_auto,
                "premiere_auto": auto,
                "en_tarjeta": en_tarjeta,
            })
        except Exception as e:
            log.exception("Falló el volcado en %s", destino)
            texto = f"No se pudo volcar en {destino}: {e}"
            self._error(texto)
            self._emisor.emitir({"type": "fin", "ok": False, "filas": [],
                                 "errores": [texto], "registro": texto,
                                 "premiere": False, "en_tarjeta": en_tarjeta})

    def _detener_volcado(self, e: nucleo.Cancelado, destino: Path,
                         en_tarjeta: bool = False) -> None:
        """Convierte la cancelación en `cancelado` o `detenido` según el modo."""
        modo = self._modo_detener
        self._modo_detener = None
        self._pausa.clear()
        if modo is None:
            self._emisor.emitir({"type": "cancelado"})
            return
        if modo == "conservar":
            copiados = sum(1 for r in e.resultados
                           if r[3] in ("copiado", "reemplazado", "creado"))
            registro = (f"Brutos sin tocar en {destino}" if en_tarjeta
                        else self._guardar_registro(
                            e.resultados, e.errores, e.segundos, destino))
            self._emisor.emitir({
                "type": "detenido",
                "modo": "conservar",
                "copiados": copiados,
                "registro": registro,
                "errores": list(e.errores),
                "en_tarjeta": en_tarjeta,
            })
            return
        borrados, errores = nucleo.borrar_copiados(
            e.resultados, destino, self._avisar)
        self._emisor.emitir({
            "type": "detenido",
            "modo": "borrar",
            "borrados": borrados,
            "errores": list(e.errores) + errores,
            "destino": str(destino),
            "en_tarjeta": en_tarjeta,
        })

    def _guardar_registro(self, resultados: list, errores: list[str],
                          segundos: float, destino: Path) -> str:
        try:
            log_volcado = nucleo.guardar_registro(
                resultados, errores, segundos, destino)
        except OSError as e:
            texto = f"No se pudo guardar el registro en {destino}: {e}."
            if not errores:
                texto += " Los ficheros sí se copiaron."
            return texto
        return f"Registro guardado en {log_volcado}"

    # ------------------------------ Cierre --------------------------------- #

    def _al_cerrar(self) -> None:
        """Al cerrar la ventana: cancela el volcado, lo espera y para el emisor."""
        self._pausa.clear()
        self._cancelar.set()
        if (self._hilo_volcado is not None
                and self._hilo_volcado is not threading.current_thread()):
            self._hilo_volcado.join(ESPERA_CIERRE_S)
        self._emisor.parar()


# ---------------------------------- run ----------------------------------- #

def run(ruta_argumento: str | None) -> int:
    """Abre la ventana, arranca pywebview y devuelve 0 al cerrarla."""
    ventana = _VentanaDiferida()
    api = Api(ruta_argumento, ventana)
    opciones = {"hidden": True} if os.environ.get(VENTANA_OCULTA_ENV) else {}
    real = webview.create_window(
        TITULO,
        url=str(ruta_vista()),
        js_api=api,
        width=ANCHO,
        height=ALTO,
        min_size=TAMANO_MINIMO,
        background_color=FONDO,
        **opciones,
    )
    ventana.real = real
    real.events.closing += api._al_cerrar
    _identidad_windows()
    icono = ruta_icono()
    webview.start(icon=str(icono) if icono.is_file() else None)
    return 0
