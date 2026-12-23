# -*- coding: utf-8 -*-
"""Pruebas de `volcadosony.gui`: `Api` y `Emisor` con ventana falsa, sin red ni ventana real."""

import base64
import gzip
import json
import os
import shutil
import threading
import time
import uuid
import xml.etree.ElementTree as ET
from datetime import datetime
from pathlib import Path

import pytest

from volcadosony import gui, nucleo, proxies


@pytest.fixture(autouse=True)
def sin_ffmpeg(monkeypatch):
    """Las pruebas no ejecutan ffmpeg real: sin THMBNL no hay miniatura."""
    monkeypatch.setattr(proxies, "ffmpeg_ruta", lambda: None)


# ------------------------------- Utilidades ------------------------------- #

class VentanaFalsa:
    """Ventana mínima para pruebas: guarda el JSON de cada `evaluate_js`."""

    def __init__(self):
        self._lock = threading.Lock()
        self.llamadas = []
        self.cerrada = False

    def evaluate_js(self, js):
        with self._lock:
            self.llamadas.append(js)

    def destroy(self):
        self.cerrada = True

    def eventos(self):
        with self._lock:
            llamadas = list(self.llamadas)
        eventos = []
        for js in llamadas:
            assert js.startswith("recibir(") and js.endswith(")")
            eventos.extend(json.loads(js[len("recibir("):-1]))
        return eventos


def esperar_evento(ventana, tipo, desde=0, limite=5.0):
    """Espera a que la ventana falsa reciba un evento de `tipo` a partir de `desde`."""
    fin = time.monotonic() + limite
    while time.monotonic() < fin:
        for evento in ventana.eventos()[desde:]:
            if evento.get("type") == tipo:
                return evento
        time.sleep(0.01)
    raise AssertionError(f"No llegó el evento {tipo!r}; recibidos: "
                         f"{[e.get('type') for e in ventana.eventos()]}")


def esperar_miniaturas(ventana, cantidad, limite=5.0):
    """Espera a que lleguen al menos `cantidad` eventos `miniatura`."""
    fin = time.monotonic() + limite
    while time.monotonic() < fin:
        miniaturas = [e for e in ventana.eventos()
                      if e.get("type") == "miniatura"]
        if len(miniaturas) >= cantidad:
            return miniaturas
        time.sleep(0.01)
    raise AssertionError(f"No llegaron {cantidad} miniaturas; recibidos: "
                         f"{[e.get('type') for e in ventana.eventos()]}")


def tarjeta_falsa(tmp_path):
    origen = tmp_path / "tarjeta"
    (origen / "PRIVATE" / "M4ROOT" / "CLIP").mkdir(parents=True)
    (origen / "PRIVATE" / "M4ROOT" / "SUB").mkdir(parents=True)
    return origen


def crear_bruto(origen, nombre, tamano, mtime=None):
    ruta = origen / "PRIVATE" / "M4ROOT" / "CLIP" / nombre
    ruta.write_bytes(b"\0" * tamano)
    if mtime is not None:
        os.utime(ruta, (mtime, mtime))
    return ruta


def crear_proxy(origen, nombre, tamano, carpeta="SUB"):
    ruta = origen / "PRIVATE" / "M4ROOT" / carpeta / nombre
    ruta.write_bytes(b"\0" * tamano)
    return ruta


def crear_miniatura(origen, nombre, contenido):
    carpeta = origen / "PRIVATE" / "M4ROOT" / "THMBNL"
    carpeta.mkdir(parents=True, exist_ok=True)
    ruta = carpeta / nombre
    ruta.write_bytes(contenido)
    return ruta


def ts(anio, mes, dia, hora=10):
    return datetime(anio, mes, dia, hora, 0, 0).timestamp()


def api_de_prueba(tmp_path, ruta_argumento=None):
    ventana = VentanaFalsa()
    return gui.Api(ruta_argumento, ventana), ventana


# ----------------------- Criterio 1: iniciar y escanear -------------------- #

def test_iniciar_con_tarjeta_emite_escaneando_y_tarjeta(tmp_path):
    tarjeta = tarjeta_falsa(tmp_path)
    crear_bruto(tarjeta, "C0001.MP4", 1000, mtime=ts(2024, 11, 5))
    api, ventana = api_de_prueba(tmp_path, str(tarjeta))
    try:
        api.iniciar()
        escaneando = esperar_evento(ventana, "escaneando")
        evento = esperar_evento(ventana, "tarjeta")
    finally:
        api._al_cerrar()

    assert escaneando["ruta"] == str(tarjeta)
    assert evento["ruta"] == str(tarjeta)
    assert evento["resumen"]["tarjeta"] == str(tarjeta)
    assert evento["resumen"]["brutos"] == "1 clips · 0 MB"
    assert [j["indice"] for j in evento["jornadas"]] == [1]
    assert evento["jornadas"][0]["titulo"] == "Lote 1/1"
    assert evento["vacia"] is False
    assert evento["escritorio"] == str(nucleo.escritorio(lambda _: None))


# ------------------- Criterio 2: ruta inválida y usar_tarjeta -------------- #

def test_iniciar_sin_tarjeta_y_usar_tarjeta(tmp_path):
    tarjeta = tarjeta_falsa(tmp_path)
    crear_bruto(tarjeta, "C0001.MP4", 1000, mtime=ts(2024, 11, 5))
    api, ventana = api_de_prueba(tmp_path, str(tmp_path / "no_es_tarjeta"))
    try:
        api.iniciar()
        sin_tarjeta = esperar_evento(ventana, "sin_tarjeta")
        assert "no contiene PRIVATE" in sin_tarjeta["mensaje"]

        api.usar_tarjeta(str(tarjeta))
        evento = esperar_evento(ventana, "tarjeta")
    finally:
        api._al_cerrar()

    assert evento["ruta"] == str(tarjeta)


def test_usar_tarjeta_invalida_avisa_con_el_mensaje_de_la_v1(tmp_path):
    api, ventana = api_de_prueba(tmp_path)
    try:
        api.usar_tarjeta(str(tmp_path / "otra"))
        evento = esperar_evento(ventana, "sin_tarjeta")
    finally:
        api._al_cerrar()

    assert evento["mensaje"].endswith(
        "no contiene la estructura Sony (PRIVATE\\M4ROOT\\CLIP).")


# --------------------- Criterio 3: revisar_destino ------------------------ #

def test_revisar_destino_sanea_usa_escritorio_y_marca_existe(tmp_path):
    api, _ = api_de_prueba(tmp_path)
    try:
        nombre = f"gui_{uuid.uuid4().hex}:x"
        saneado = nucleo.sanear_nombre(nombre)
        assert saneado != nombre

        escritorio = api.revisar_destino(nombre, "")
        assert escritorio["destino"] == str(
            nucleo.escritorio(lambda _: None) / saneado)
        assert escritorio["existe"] is False
        assert escritorio["valido"] is True

        (tmp_path / "copia").mkdir()
        existente = api.revisar_destino("copia", str(tmp_path))
        assert existente == {
            "destino": str(tmp_path / "copia"),
            "existe": True,
            "valido": True,
        }

        vacio = api.revisar_destino("", str(tmp_path))
        assert vacio["valido"] is False
    finally:
        api._al_cerrar()


# -------------------------- Criterio 4: volcar ---------------------------- #

def test_volcar_solo_la_jornada_marcada_copia_sus_clips(tmp_path):
    tarjeta = tarjeta_falsa(tmp_path)
    crear_bruto(tarjeta, "C0001.MP4", 60, mtime=ts(2024, 11, 5))
    crear_bruto(tarjeta, "C0002.MP4", 70, mtime=ts(2024, 11, 6))
    api, ventana = api_de_prueba(tmp_path, str(tarjeta))
    base = tmp_path / "base"
    try:
        api.iniciar()
        esperar_evento(ventana, "tarjeta")
        api.volcar("MiCopia", str(base), [2])
        fin = esperar_evento(ventana, "fin")
    finally:
        api._al_cerrar()

    destino = base / "MiCopia"
    assert fin["ok"] is True
    assert fin["errores"] == []
    assert fin["filas"]
    assert (destino / "C0002.MP4").is_file()
    assert not (destino / "C0001.MP4").exists()
    assert fin["registro"].startswith("Registro guardado en ")
    assert list(destino.glob("volcado_*.txt"))


def test_volcar_solo_los_clips_elegidos_de_una_jornada(tmp_path):
    tarjeta = tarjeta_falsa(tmp_path)
    for n in (1, 2, 3):
        crear_bruto(tarjeta, f"C000{n}.MP4", 10 * n, mtime=ts(2024, 11, 5, 9 + n))
    crear_bruto(tarjeta, "C0004.MP4", 40, mtime=ts(2024, 11, 6))
    api, ventana = api_de_prueba(tmp_path, str(tarjeta))
    base = tmp_path / "base"
    try:
        api.iniciar()
        evento = esperar_evento(ventana, "tarjeta")
        clips = evento["jornadas"][0]["clips"]
        assert [(c["nombre"], c["hora"], c["necesario"]) for c in clips] == [
            ("C0001.MP4", "10:00:00", 10),
            ("C0002.MP4", "11:00:00", 20),
            ("C0003.MP4", "12:00:00", 30),
        ]
        # Jornada 1 solo con su primer y tercer clip; jornada 2 entera.
        eleccion = {"1": [0, 2]}
        respuesta = api.preparar("Parcial", str(base), [1, 2], eleccion)
        assert respuesta["ok"] is True
        api.volcar("Parcial", str(base), [1, 2], eleccion)
        fin = esperar_evento(ventana, "fin")
    finally:
        api._al_cerrar()

    destino = base / "Parcial"
    assert fin["ok"] is True
    assert sorted(p.name for p in destino.glob("*.MP4")) == [
        "C0001.MP4", "C0003.MP4", "C0004.MP4"]


def test_volcar_rechaza_una_eleccion_sin_clips(tmp_path):
    api, ventana = api_con_dos_brutos(tmp_path)
    try:
        api.volcar("Nada", str(tmp_path / "base"), [1], {"1": []})
        error = esperar_evento(ventana, "error")
    finally:
        api._al_cerrar()

    assert error["texto"] == "No hay ningún clip seleccionado para volcar."
    assert not (tmp_path / "base").exists()


def test_miniaturas_jornada_emite_una_por_clip_y_solo_una_vez(tmp_path):
    tarjeta = tarjeta_falsa(tmp_path)
    for n in (1, 2, 3):
        crear_bruto(tarjeta, f"C000{n}.MP4", 10, mtime=ts(2024, 11, 5))
        crear_miniatura(tarjeta, f"C000{n}T01.JPG", f"img{n}".encode())
    api, ventana = api_de_prueba(tmp_path, str(tarjeta))
    try:
        api.iniciar()
        esperar_evento(ventana, "tarjeta")
        assert api.miniaturas_jornada(1) is True
        assert api.miniaturas_jornada(1) is True  # repetida: no vuelve a sacarlas
        fin = time.monotonic() + 5
        while time.monotonic() < fin:
            de_clips = [e for e in ventana.eventos()
                        if e.get("type") == "miniatura_clip"]
            if len(de_clips) >= 3:
                break
            time.sleep(0.01)
        time.sleep(0.3)
        de_clips = [e for e in ventana.eventos()
                    if e.get("type") == "miniatura_clip"]
        assert api.miniaturas_jornada(9) is False
        error = esperar_evento(ventana, "error")
    finally:
        api._al_cerrar()

    prefijo = "data:image/jpeg;base64,"
    assert [(e["indice"], e["posicion"]) for e in de_clips] == [(1, 0), (1, 1), (1, 2)]
    assert [base64.b64decode(e["datos"][len(prefijo):]) for e in de_clips] == [
        b"img1", b"img2", b"img3"]
    assert "lote 9" in error["texto"]


def test_ruta_icono_apunta_al_ico_del_repositorio():
    icono = gui.ruta_icono()
    assert icono.name == "VolcadoSony.ico"
    assert icono.is_file()


# ------------------- Criterio 8: pausar, reanudar y detener --------------- #

class CopiaLenta:
    """Copia real que, tras el primer fichero, espera a que la prueba la suelte."""

    def __init__(self, monkeypatch):
        self._real = nucleo.copiar_archivo
        self.copiado_uno = threading.Event()
        self.continuar = threading.Event()
        monkeypatch.setattr(nucleo, "copiar_archivo", self)

    def __call__(self, src, dst, avisar, al_bloque, cancelar, pausa):
        estado = self._real(src, dst, avisar, al_bloque, cancelar, pausa)
        if estado == "copiado" and not self.copiado_uno.is_set():
            self.copiado_uno.set()
            self.continuar.wait(5)
        return estado


def api_con_dos_brutos(tmp_path):
    tarjeta = tarjeta_falsa(tmp_path)
    crear_bruto(tarjeta, "C0001.MP4", 60, mtime=ts(2024, 11, 5))
    crear_bruto(tarjeta, "C0002.MP4", 70, mtime=ts(2024, 11, 5))
    api, ventana = api_de_prueba(tmp_path, str(tarjeta))
    api.iniciar()
    esperar_evento(ventana, "tarjeta")
    return api, ventana


def test_detener_conservar_emite_detenido_y_deja_lo_copiado(tmp_path, monkeypatch):
    api, ventana = api_con_dos_brutos(tmp_path)
    base = tmp_path / "base"
    copia = CopiaLenta(monkeypatch)
    try:
        api.volcar("Copia", str(base), [1])
        assert copia.copiado_uno.wait(2)
        api.pausar()
        api.detener("conservar")
        copia.continuar.set()
        detenido = esperar_evento(ventana, "detenido")
    finally:
        copia.continuar.set()
        api._al_cerrar()

    destino = base / "Copia"
    assert detenido["modo"] == "conservar"
    assert detenido["copiados"] == 1
    assert detenido["errores"] == []
    assert detenido["registro"].startswith("Registro guardado en ")
    assert (destino / "C0001.MP4").is_file()
    assert not (destino / "C0002.MP4").exists()
    assert list(destino.glob("volcado_*.txt"))


def test_detener_borrar_emite_detenido_y_no_deja_lo_copiado(tmp_path, monkeypatch):
    api, ventana = api_con_dos_brutos(tmp_path)
    base = tmp_path / "base"
    copia = CopiaLenta(monkeypatch)
    try:
        api.volcar("Copia", str(base), [1])
        assert copia.copiado_uno.wait(2)
        api.pausar()
        api.detener("borrar")
        copia.continuar.set()
        detenido = esperar_evento(ventana, "detenido")
    finally:
        copia.continuar.set()
        api._al_cerrar()

    destino = base / "Copia"
    assert detenido["modo"] == "borrar"
    assert detenido["borrados"] == 1
    assert detenido["errores"] == []
    assert detenido["destino"] == str(destino)
    assert not destino.exists()
    assert not list(base.rglob("*.part"))


def test_detener_sin_volcado_y_modo_invalido_dan_error(tmp_path):
    api, ventana = api_de_prueba(tmp_path)
    try:
        api.detener("conservar")
        error_sin_volcado = esperar_evento(ventana, "error")

        desde = len(ventana.eventos())
        api.detener("otro")
        error_modo = esperar_evento(ventana, "error", desde=desde)
    finally:
        api._al_cerrar()

    assert "volcado" in error_sin_volcado["texto"].lower()
    assert "modo" in error_modo["texto"].lower()


# --------------------- Criterio 5: agrupación del emisor ------------------ #

def test_emisor_deja_el_ultimo_progreso_y_conserva_el_orden():
    ventana = VentanaFalsa()
    emisor = gui.Emisor(ventana)
    try:
        emisor.emitir({"type": "aviso", "texto": "uno"})
        emisor.emitir({"type": "progreso", "total_hecho": 1})
        emisor.emitir({"type": "progreso", "total_hecho": 2})
        emisor.emitir({"type": "progreso", "total_hecho": 3})
        emisor.emitir({"type": "fin", "ok": True})
        emisor.vaciar()
    finally:
        emisor.parar()

    assert ventana.eventos() == [
        {"type": "aviso", "texto": "uno"},
        {"type": "progreso", "total_hecho": 3},
        {"type": "fin", "ok": True},
    ]


# ----------------------- Criterio 6: miniaturas ---------------------------- #

def test_iniciar_emite_miniaturas_del_primero_y_el_ultimo(tmp_path):
    tarjeta = tarjeta_falsa(tmp_path)
    crear_bruto(tarjeta, "C0001.MP4", 10, mtime=ts(2024, 11, 5))
    crear_bruto(tarjeta, "C0002.MP4", 10, mtime=ts(2024, 11, 5))
    crear_bruto(tarjeta, "C0003.MP4", 10, mtime=ts(2024, 11, 6))
    primero = crear_miniatura(tarjeta, "C0001T01.JPG", b"primero")
    ultimo = crear_miniatura(tarjeta, "C0002T01.JPG", b"ultimo")
    unico = crear_miniatura(tarjeta, "C0003T01.JPG", b"unico")

    api, ventana = api_de_prueba(tmp_path, str(tarjeta))
    try:
        api.iniciar()
        esperar_evento(ventana, "tarjeta")
        esperar_miniaturas(ventana, 3)
        time.sleep(0.3)
        miniaturas = [e for e in ventana.eventos()
                      if e.get("type") == "miniatura"]
    finally:
        api._al_cerrar()

    assert [(m["indice"], m["cual"], m["nombre"]) for m in miniaturas] == [
        (1, "primero", "C0001.MP4"),
        (1, "ultimo", "C0002.MP4"),
        (2, "primero", "C0003.MP4"),
    ]
    prefijo = "data:image/jpeg;base64,"
    assert all(m["datos"].startswith(prefijo) for m in miniaturas)
    assert [base64.b64decode(m["datos"][len(prefijo):]) for m in miniaturas] == [
        primero.read_bytes(), ultimo.read_bytes(), unico.read_bytes()]


# --------------------- Resto de la interfaz pública ----------------------- #

def test_preparar_comprueba_el_espacio_de_las_jornadas_marcadas(tmp_path, monkeypatch):
    tarjeta = tarjeta_falsa(tmp_path)
    crear_bruto(tarjeta, "C0001.MP4", 60, mtime=ts(2024, 11, 5))
    crear_bruto(tarjeta, "C0002.MP4", 70, mtime=ts(2024, 11, 6))
    api, ventana = api_de_prueba(tmp_path, str(tarjeta))
    try:
        api.iniciar()
        esperar_evento(ventana, "tarjeta")

        monkeypatch.setattr(nucleo, "comprobar_espacio", lambda base, necesario: 1)
        sin_espacio = api.preparar("copia", str(tmp_path), [1, 2])
        assert sin_espacio["ok"] is False
        assert sin_espacio["mensaje"].startswith("Espacio insuficiente: se necesitan ")

        monkeypatch.setattr(nucleo, "comprobar_espacio", lambda base, necesario: 10**12)
        assert api.preparar("copia", str(tmp_path), [2])["ok"] is True
    finally:
        api._al_cerrar()


def test_preparar_avisa_si_no_puede_comprobar_el_espacio(tmp_path, monkeypatch):
    tarjeta = tarjeta_falsa(tmp_path)
    crear_bruto(tarjeta, "C0001.MP4", 60, mtime=ts(2024, 11, 5))
    api, ventana = api_de_prueba(tmp_path, str(tarjeta))
    try:
        api.iniciar()
        esperar_evento(ventana, "tarjeta")

        def falla(base, necesario):
            raise OSError("unidad no disponible")

        monkeypatch.setattr(nucleo, "comprobar_espacio", falla)
        assert api.preparar("copia", str(tmp_path), [1])["ok"] is True
        aviso = esperar_evento(ventana, "aviso")
    finally:
        api._al_cerrar()

    assert "No se pudo comprobar el espacio libre" in aviso["texto"]
    assert "unidad no disponible" in aviso["texto"]


def test_examinar_devuelve_la_carpeta_elegida_o_vacio(tmp_path):
    api, _ = api_de_prueba(tmp_path)
    try:
        api._ventana.create_file_dialog = lambda clase, directory=None: (str(tmp_path),)
        assert api.examinar("") == str(tmp_path)

        api._ventana.create_file_dialog = lambda clase, directory=None: None
        assert api.examinar(str(tmp_path)) == ""
    finally:
        api._al_cerrar()


def test_volcar_una_sola_vez_por_sesion(tmp_path):
    tarjeta = tarjeta_falsa(tmp_path)
    crear_bruto(tarjeta, "C0001.MP4", 60, mtime=ts(2024, 11, 5))
    api, ventana = api_de_prueba(tmp_path, str(tarjeta))
    base = tmp_path / "base"
    try:
        api.iniciar()
        esperar_evento(ventana, "tarjeta")
        api.volcar("Copia", str(base), [1])
        esperar_evento(ventana, "fin")
        desde = len(ventana.eventos())
        api.volcar("Otra", str(base), [1])
        error = esperar_evento(ventana, "error", desde=desde)
        assert "sesión" in error["texto"]
        assert [e for e in ventana.eventos()[desde:] if e["type"] == "fin"] == []
    finally:
        api._al_cerrar()

    assert (base / "Copia" / "C0001.MP4").is_file()
    assert not (base / "Otra").exists()


def test_reiniciar_permite_otro_volcado_tras_el_primero(tmp_path):
    tarjeta = tarjeta_falsa(tmp_path)
    crear_bruto(tarjeta, "C0001.MP4", 60, mtime=ts(2024, 11, 5))
    api, ventana = api_de_prueba(tmp_path, str(tarjeta))
    base = tmp_path / "base"
    try:
        api.iniciar()
        esperar_evento(ventana, "tarjeta")
        api.volcar("Copia", str(base), [1])
        esperar_evento(ventana, "fin")
        assert api.reiniciar() is True
        desde = len(ventana.eventos())
        api.iniciar()
        esperar_evento(ventana, "tarjeta", desde=desde)
        api.volcar("Otra", str(base), [1])
        esperar_evento(ventana, "fin", desde=desde)
    finally:
        api._al_cerrar()

    assert (base / "Copia" / "C0001.MP4").is_file()
    assert (base / "Otra" / "C0001.MP4").is_file()


def test_reiniciar_con_volcado_en_curso_da_error(tmp_path, monkeypatch):
    tarjeta = tarjeta_falsa(tmp_path)
    crear_bruto(tarjeta, "C0001.MP4", 60, mtime=ts(2024, 11, 5))
    api, ventana = api_de_prueba(tmp_path, str(tarjeta))
    libre = threading.Event()
    monkeypatch.setattr(api, "_copiar", lambda *a: libre.wait(5))
    try:
        api.iniciar()
        esperar_evento(ventana, "tarjeta")
        api.volcar("Copia", str(tmp_path / "base"), [1])
        desde = len(ventana.eventos())
        assert api.reiniciar() is False
        error = esperar_evento(ventana, "error", desde=desde)
        assert "en curso" in error["texto"]
    finally:
        libre.set()
        api._al_cerrar()


def test_volcar_rechaza_nombre_vacio_y_seleccion_vacia(tmp_path):
    tarjeta = tarjeta_falsa(tmp_path)
    crear_bruto(tarjeta, "C0001.MP4", 60, mtime=ts(2024, 11, 5))
    api, ventana = api_de_prueba(tmp_path, str(tarjeta))
    try:
        api.iniciar()
        esperar_evento(ventana, "tarjeta")

        api.volcar("   ", str(tmp_path / "base"), [1])
        error_nombre = esperar_evento(ventana, "error")

        desde = len(ventana.eventos())
        api.volcar("Copia", str(tmp_path / "base"), [])
        error_seleccion = esperar_evento(ventana, "error", desde=desde)
    finally:
        api._al_cerrar()

    assert "nombre" in error_nombre["texto"].lower()
    assert "seleccionado" in error_seleccion["texto"].lower()


def test_progreso_incluye_velocidad_y_eta(tmp_path):
    api, ventana = api_de_prueba(tmp_path)
    progreso = nucleo.Progreso(
        fichero="C0001.MP4", tipo="bruto",
        fichero_hecho=500, fichero_total=1000,
        lote="LOTE 1/1 · 05/11", lote_hecho=500, lote_total=1000,
        total_hecho=500, total_total=1000,
        visibles_hechos=0, visibles_total=1, segundos=2.0)
    try:
        api._progreso(progreso)
        evento = esperar_evento(ventana, "progreso")
    finally:
        api._al_cerrar()

    assert evento["fichero"] == "C0001.MP4"
    assert evento["velocidad"] == 250.0
    assert evento["eta"] == 2.0


def test_al_cerrar_cancela_el_volcado_y_emite_cancelado(tmp_path, monkeypatch):
    tarjeta = tarjeta_falsa(tmp_path)
    crear_bruto(tarjeta, "C0001.MP4", 60, mtime=ts(2024, 11, 5))
    api, ventana = api_de_prueba(tmp_path, str(tarjeta))
    entrado = threading.Event()

    def volcar_bloqueado(seleccion, destino, avisar, al_progresar, al_error,
                         cancelar, pausa, medidas=None):
        entrado.set()
        cancelar.wait(5)
        raise nucleo.Cancelado("cancelado en la prueba")

    try:
        api.iniciar()
        esperar_evento(ventana, "tarjeta")
        monkeypatch.setattr(nucleo, "volcar", volcar_bloqueado)
        api.volcar("Copia", str(tmp_path / "base"), [1])
        assert entrado.wait(2)

        desde = len(ventana.eventos())
        api._al_cerrar()
        api._emisor.vaciar()
        cancelado = esperar_evento(ventana, "cancelado", desde=desde, limite=1)
    finally:
        api._al_cerrar()

    assert cancelado["type"] == "cancelado"
    assert not api._hilo_volcado.is_alive()


# ------------------------- Alto de ventana al volcar ----------------------- #

class VentanaAjustable(VentanaFalsa):
    def __init__(self):
        super().__init__()
        self.crecidas = []

    def crecer(self, falta, alto_maximo, cima):
        self.crecidas.append((falta, alto_maximo, cima))


class VentanaReal:
    """Imita lo que usa `_VentanaDiferida.crecer` de una ventana pywebview."""

    def __init__(self, alto, y):
        self.width, self.height, self.x, self.y = 1000, alto, 100, y

    def resize(self, ancho, alto):
        self.width, self.height = ancho, alto

    def move(self, x, y):
        self.x, self.y = x, y


def test_ajustar_ventana_pasa_la_peticion_a_la_ventana():
    ventana = VentanaAjustable()
    api = gui.Api(None, ventana)
    api.ajustar_ventana(254.0, 1392, 0)
    assert ventana.crecidas == [(254, 1392, 0)]


def test_ajustar_ventana_rechaza_valores_no_validos():
    ventana = VentanaAjustable()
    api = gui.Api(None, ventana)
    api.ajustar_ventana(0, 1392, 0)
    api.ajustar_ventana(100, 200, 0)
    assert ventana.crecidas == []


def test_crecer_suma_lo_que_falta_si_cabe_en_pantalla():
    diferida = gui._VentanaDiferida()
    diferida.real = VentanaReal(alto=820, y=50)
    diferida.crecer(256, 1392, 0)
    assert (diferida.real.height, diferida.real.y) == (1076, 50)


def test_crecer_no_pasa_de_la_pantalla_y_sube_la_ventana():
    diferida = gui._VentanaDiferida()
    diferida.real = VentanaReal(alto=820, y=400)
    diferida.crecer(900, 1392, 0)
    assert (diferida.real.height, diferida.real.y) == (1392, 0)


def test_crecer_sube_lo_justo_para_no_salirse_por_abajo():
    diferida = gui._VentanaDiferida()
    diferida.real = VentanaReal(alto=820, y=500)
    diferida.crecer(256, 1392, 0)
    assert (diferida.real.height, diferida.real.y) == (1076, 316)


# ------------------------- Criterio 12: proxies ---------------------------- #

def tarjeta_con_un_proxy(tmp_path):
    tarjeta = tarjeta_falsa(tmp_path)
    crear_bruto(tarjeta, "C0001.MP4", 10, mtime=ts(2024, 11, 5))
    crear_proxy(tarjeta, "C0001S03.MP4", 5)
    crear_bruto(tarjeta, "C0002.MP4", 20, mtime=ts(2024, 11, 5))
    return tarjeta


def test_preparar_sin_crear_informa_de_los_brutos_sin_proxy(tmp_path, monkeypatch):
    api, ventana = api_de_prueba(tmp_path, str(tarjeta_con_un_proxy(tmp_path)))
    try:
        api.iniciar()
        esperar_evento(ventana, "tarjeta")

        monkeypatch.setattr(proxies, "ffmpeg_ruta", lambda: "ffmpeg")
        respuesta = api.preparar("copia", str(tmp_path), [1], None, False)
        assert respuesta["ok"] is True
        assert respuesta["sin_proxy"] == ["C0002.MP4"]
        assert respuesta["puede_crear"] is True

        monkeypatch.setattr(proxies, "ffmpeg_ruta", lambda: None)
        sin_ffmpeg = api.preparar("copia", str(tmp_path), [1], None, False)
        assert sin_ffmpeg["puede_crear"] is False
    finally:
        api._al_cerrar()


def test_preparar_con_crear_mide_y_suma_la_estimacion(tmp_path, monkeypatch):
    api, ventana = api_de_prueba(tmp_path, str(tarjeta_con_un_proxy(tmp_path)))
    try:
        api.iniciar()
        esperar_evento(ventana, "tarjeta")

        medidas = proxies.Medidas(100.0, 2.0, None)
        vistas = {}

        def medir_falso(seleccion, avisar):
            vistas["nombres"] = [c.ruta.name for c in seleccion]
            return {seleccion[1].ruta: medidas}

        capturado = {}

        def espacio_falso(base, necesario):
            capturado["necesario"] = necesario
            return 10**12

        monkeypatch.setattr(nucleo, "medir_sin_proxy", medir_falso)
        monkeypatch.setattr(nucleo, "comprobar_espacio", espacio_falso)

        respuesta = api.preparar("copia", str(tmp_path), [1], None, True)

        assert respuesta == {"ok": True, "a_crear": 1}
        assert vistas["nombres"] == ["C0001.MP4", "C0002.MP4"]
        esperado = 10 + 20 + 5 + proxies.tamano_estimado(medidas)
        assert capturado["necesario"] == esperado
    finally:
        api._al_cerrar()


# --------------------- Criterio 13: medidas al volcar ---------------------- #

def test_volcar_pasa_las_medidas_solo_si_se_crean_los_proxies(tmp_path, monkeypatch):
    tarjeta = tarjeta_con_un_proxy(tmp_path)
    recibido = {}

    def volcar_falso(seleccion, destino, avisar, al_progresar, al_error,
                     cancelar, pausa, medidas=None):
        recibido["medidas"] = medidas
        return [], [], 0.0

    monkeypatch.setattr(nucleo, "volcar", volcar_falso)
    medidas = {Path("C0002.MP4"): proxies.Medidas(100.0, 1.0, None)}

    api, ventana = api_de_prueba(tmp_path, str(tarjeta))
    try:
        api.iniciar()
        esperar_evento(ventana, "tarjeta")
        api._medidas = medidas
        api.volcar("Con", str(tmp_path / "base"), [1], None, True)
        esperar_evento(ventana, "fin")
        assert recibido["medidas"] is medidas
    finally:
        api._al_cerrar()

    api, ventana = api_de_prueba(tmp_path, str(tarjeta))
    try:
        api.iniciar()
        esperar_evento(ventana, "tarjeta")
        api._medidas = medidas
        api.volcar("Sin", str(tmp_path / "base"), [1], None, False)
        esperar_evento(ventana, "fin")
        assert recibido["medidas"] is None
    finally:
        api._al_cerrar()


# ------------------------- Criterio 10: Premiere --------------------------- #

class ProyectoFalso:
    """Doble de `proyecto_de_volcado`: apunta lo que recibe."""

    def __init__(self, ruta):
        self.ruta = ruta
        self.llamadas = []

    def __call__(self, destino, brutos, avisar):
        self.llamadas.append((destino, list(brutos)))
        return self.ruta


def plantilla_de_prueba(tmp_path):
    plantilla = tmp_path / "plantilla.prproj"
    plantilla.write_bytes(b"prproj")
    return plantilla


def test_fin_lleva_premiere_true_si_hay_plantilla_y_brutos(tmp_path, monkeypatch):
    monkeypatch.setattr(gui.prproj, "PLANTILLA", plantilla_de_prueba(tmp_path))
    proyecto = ProyectoFalso(tmp_path / "Copia.prproj")
    monkeypatch.setattr(gui.prproj, "proyecto_de_volcado", proyecto)
    tarjeta = tarjeta_falsa(tmp_path)
    crear_bruto(tarjeta, "C0001.MP4", 10, mtime=ts(2024, 11, 5))
    api, ventana = api_de_prueba(tmp_path, str(tarjeta))
    try:
        api.iniciar()
        tarjeta_evento = esperar_evento(ventana, "tarjeta")
        api.volcar("Copia", str(tmp_path / "base"), [1])
        fin = esperar_evento(ventana, "fin")
    finally:
        api._al_cerrar()

    assert "premiere" not in tarjeta_evento
    assert fin["premiere"] is True
    assert fin["premiere_auto"] is None
    assert proyecto.llamadas == []


def test_volcar_con_premiere_auto_crea_el_proyecto_sin_abrirlo(tmp_path, monkeypatch):
    monkeypatch.setattr(gui.prproj, "PLANTILLA", plantilla_de_prueba(tmp_path))
    creado = tmp_path / "base" / "Copia" / "Copia.prproj"
    proyecto = ProyectoFalso(creado)
    monkeypatch.setattr(gui.prproj, "proyecto_de_volcado", proyecto)
    abiertos = []
    monkeypatch.setattr(gui, "abrir_con_sistema", abiertos.append)
    tarjeta = tarjeta_falsa(tmp_path)
    crear_bruto(tarjeta, "C0001.MP4", 10, mtime=ts(2024, 11, 5))
    api, ventana = api_de_prueba(tmp_path, str(tarjeta))
    try:
        api.iniciar()
        esperar_evento(ventana, "tarjeta")
        api.volcar("Copia", str(tmp_path / "base"), [1], None, False, True)
        fin = esperar_evento(ventana, "fin")
        assert abiertos == []
        segunda = api.premiere_abrir()
    finally:
        api._al_cerrar()

    assert fin["ok"] is True
    assert fin["premiere"] is False
    assert fin["premiere_auto"] == {
        "ok": True, "texto": f"Proyecto de Premiere creado: {creado}"}
    assert [p.name for p in proyecto.llamadas[0][1]] == ["C0001.MP4"]
    assert len(proyecto.llamadas) == 1
    assert abiertos == [creado]
    assert segunda["ok"] is True


def test_volcar_con_premiere_auto_si_falla_lo_dice_en_el_resultado(tmp_path, monkeypatch):
    monkeypatch.setattr(gui.prproj, "PLANTILLA", plantilla_de_prueba(tmp_path))

    def proyecto_roto(*args):
        raise gui.prproj.ErrorPremiere("plantilla rota")

    monkeypatch.setattr(gui.prproj, "proyecto_de_volcado", proyecto_roto)
    tarjeta = tarjeta_falsa(tmp_path)
    crear_bruto(tarjeta, "C0001.MP4", 10, mtime=ts(2024, 11, 5))
    api, ventana = api_de_prueba(tmp_path, str(tarjeta))
    try:
        api.iniciar()
        esperar_evento(ventana, "tarjeta")
        api.volcar("Copia", str(tmp_path / "base"), [1], None, False, True)
        fin = esperar_evento(ventana, "fin")
    finally:
        api._al_cerrar()

    assert fin["ok"] is True
    assert fin["premiere"] is False
    assert fin["premiere_auto"] == {
        "ok": False,
        "texto": "No se pudo crear el proyecto de Premiere: plantilla rota",
    }


def test_volcar_con_premiere_auto_sin_plantilla_avisa_sin_ofrecer_boton(
        tmp_path, monkeypatch):
    plantilla = tmp_path / "no-existe.prproj"
    monkeypatch.setattr(gui.prproj, "PLANTILLA", plantilla)
    proyecto = ProyectoFalso(tmp_path / "Copia.prproj")
    monkeypatch.setattr(gui.prproj, "proyecto_de_volcado", proyecto)
    tarjeta = tarjeta_falsa(tmp_path)
    crear_bruto(tarjeta, "C0001.MP4", 10, mtime=ts(2024, 11, 5))
    api, ventana = api_de_prueba(tmp_path, str(tarjeta))
    try:
        api.iniciar()
        esperar_evento(ventana, "tarjeta")
        api.volcar("Copia", str(tmp_path / "base"), [1], None, False, True)
        fin = esperar_evento(ventana, "fin")
    finally:
        api._al_cerrar()

    assert fin["premiere"] is False
    assert fin["premiere_auto"] == {
        "ok": False,
        "texto": "No se generó el proyecto de Premiere: no existe la "
                 f"plantilla {plantilla}.",
    }
    assert proyecto.llamadas == []


def test_fin_lleva_premiere_false_sin_plantilla(tmp_path, monkeypatch):
    monkeypatch.setattr(gui.prproj, "PLANTILLA",
                        tmp_path / "no-existe.prproj")
    proyecto = ProyectoFalso(tmp_path / "Copia.prproj")
    monkeypatch.setattr(gui.prproj, "proyecto_de_volcado", proyecto)
    tarjeta = tarjeta_falsa(tmp_path)
    crear_bruto(tarjeta, "C0001.MP4", 10, mtime=ts(2024, 11, 5))
    api, ventana = api_de_prueba(tmp_path, str(tarjeta))
    try:
        api.iniciar()
        esperar_evento(ventana, "tarjeta")
        api.volcar("Copia", str(tmp_path / "base"), [1])
        fin = esperar_evento(ventana, "fin")
    finally:
        api._al_cerrar()

    assert fin["premiere"] is False
    assert proyecto.llamadas == []


def test_premiere_abrir_crea_con_los_brutos_y_abre_el_proyecto(tmp_path, monkeypatch):
    tarjeta = tarjeta_falsa(tmp_path)
    for n, tamano in ((1, 10), (2, 20), (3, 30)):
        crear_bruto(tarjeta, f"C000{n}.MP4", tamano, mtime=ts(2024, 11, 5))
    base = tmp_path / "base"
    destino = base / "Copia"
    destino.mkdir(parents=True)
    (destino / "C0001.MP4").write_bytes(b"\0" * 10)   # omitido
    (destino / "C0002.MP4").write_bytes(b"\0" * 999)  # reemplazado

    monkeypatch.setattr(gui.prproj, "PLANTILLA", plantilla_de_prueba(tmp_path))
    creado = destino / "Copia.prproj"
    proyecto = ProyectoFalso(creado)
    monkeypatch.setattr(gui.prproj, "proyecto_de_volcado", proyecto)
    abiertos = []
    monkeypatch.setattr(gui, "abrir_con_sistema", abiertos.append)

    api, ventana = api_de_prueba(tmp_path, str(tarjeta))
    try:
        api.iniciar()
        esperar_evento(ventana, "tarjeta")
        api.volcar("Copia", str(base), [1])
        esperar_evento(ventana, "fin")
        primera = api.premiere_abrir()
        segunda = api.premiere_abrir()
    finally:
        api._al_cerrar()

    assert len(proyecto.llamadas) == 1
    destino_recibido, brutos = proyecto.llamadas[0]
    assert destino_recibido == destino
    assert [p.name for p in brutos] == [
        "C0001.MP4", "C0002.MP4", "C0003.MP4"]
    assert abiertos == [creado, creado]
    esperado = {"ok": True,
                "texto": f"Proyecto de Premiere creado y abierto: {creado}"}
    assert primera == esperado
    assert segunda == esperado


def test_premiere_abrir_si_falla_la_creacion_no_abre(tmp_path, monkeypatch):
    monkeypatch.setattr(gui.prproj, "PLANTILLA", plantilla_de_prueba(tmp_path))

    def proyecto_roto(*args):
        raise gui.prproj.ErrorPremiere("plantilla rota")

    monkeypatch.setattr(gui.prproj, "proyecto_de_volcado", proyecto_roto)
    abiertos = []
    monkeypatch.setattr(gui, "abrir_con_sistema", abiertos.append)
    tarjeta = tarjeta_falsa(tmp_path)
    crear_bruto(tarjeta, "C0001.MP4", 10, mtime=ts(2024, 11, 5))
    api, ventana = api_de_prueba(tmp_path, str(tarjeta))
    try:
        api.iniciar()
        esperar_evento(ventana, "tarjeta")
        api.volcar("Copia", str(tmp_path / "base"), [1])
        esperar_evento(ventana, "fin")
        respuesta = api.premiere_abrir()
    finally:
        api._al_cerrar()

    assert respuesta == {
        "ok": False,
        "texto": "No se pudo crear el proyecto de Premiere: plantilla rota",
    }
    assert abiertos == []


def test_premiere_abrir_si_no_se_puede_abrir_da_ok_false(tmp_path, monkeypatch):
    monkeypatch.setattr(gui.prproj, "PLANTILLA", plantilla_de_prueba(tmp_path))
    creado = tmp_path / "base" / "Copia" / "Copia.prproj"
    proyecto = ProyectoFalso(creado)
    monkeypatch.setattr(gui.prproj, "proyecto_de_volcado", proyecto)

    def abrir_roto(ruta):
        raise OSError("no hay programa asociado")

    monkeypatch.setattr(gui, "abrir_con_sistema", abrir_roto)
    tarjeta = tarjeta_falsa(tmp_path)
    crear_bruto(tarjeta, "C0001.MP4", 10, mtime=ts(2024, 11, 5))
    api, ventana = api_de_prueba(tmp_path, str(tarjeta))
    try:
        api.iniciar()
        esperar_evento(ventana, "tarjeta")
        api.volcar("Copia", str(tmp_path / "base"), [1])
        esperar_evento(ventana, "fin")
        primera = api.premiere_abrir()
        segunda = api.premiere_abrir()
    finally:
        api._al_cerrar()

    esperado = {
        "ok": False,
        "texto": f"Proyecto de Premiere creado en {creado}, pero no se pudo "
                 "abrir: no hay programa asociado. Ábrelo a mano.",
    }
    assert primera == esperado
    assert segunda == esperado
    assert len(proyecto.llamadas) == 1


def test_premiere_abrir_sin_volcado_y_tras_reiniciar_da_ok_false(tmp_path, monkeypatch):
    mensaje = ("No hay ningún volcado terminado para crear el proyecto "
               "de Premiere.")
    api, ventana = api_de_prueba(tmp_path)
    try:
        assert api.premiere_abrir() == {"ok": False, "texto": mensaje}

        monkeypatch.setattr(gui.prproj, "PLANTILLA",
                            plantilla_de_prueba(tmp_path))
        proyecto = ProyectoFalso(tmp_path / "Copia.prproj")
        monkeypatch.setattr(gui.prproj, "proyecto_de_volcado", proyecto)
        tarjeta = tarjeta_falsa(tmp_path)
        crear_bruto(tarjeta, "C0001.MP4", 10, mtime=ts(2024, 11, 5))
        api.usar_tarjeta(str(tarjeta))
        esperar_evento(ventana, "tarjeta")
        api.volcar("Copia", str(tmp_path / "base"), [1])
        esperar_evento(ventana, "fin")
        assert api.reiniciar() is True
        respuesta = api.premiere_abrir()
    finally:
        api._al_cerrar()

    assert respuesta == {"ok": False, "texto": mensaje}
    assert proyecto.llamadas == []


def test_abrir_con_sistema_usa_startfile_en_windows_y_open_en_mac(tmp_path, monkeypatch):
    ruta = tmp_path / "Proyecto.prproj"
    startfile = []
    monkeypatch.setattr(gui.os, "startfile", startfile.append, raising=False)
    monkeypatch.setattr(gui.os, "name", "nt")
    gui.abrir_con_sistema(ruta)
    assert startfile == [str(ruta)]

    popen = []
    monkeypatch.setattr(gui.os, "name", "posix")
    monkeypatch.setattr(gui.subprocess, "Popen", popen.append)
    gui.abrir_con_sistema(ruta)
    assert popen == [["open", str(ruta)]]


# --------------------- Trabajar desde la tarjeta -------------------------- #

def test_volcar_en_tarjeta_rechaza_dos_jornadas(tmp_path):
    tarjeta = tarjeta_falsa(tmp_path)
    crear_bruto(tarjeta, "C0001.MP4", 60, mtime=ts(2024, 11, 5))
    crear_bruto(tarjeta, "C0002.MP4", 70, mtime=ts(2024, 11, 6))
    api, ventana = api_de_prueba(tmp_path, str(tarjeta))
    try:
        api.iniciar()
        esperar_evento(ventana, "tarjeta")
        antes = sorted(str(p) for p in tarjeta.rglob("*"))
        api.volcar("", "", [1, 2], en_tarjeta=True)
        error = esperar_evento(ventana, "error")
        time.sleep(0.2)
    finally:
        api._al_cerrar()

    assert error["texto"] == "Para trabajar desde la tarjeta elige una sola jornada."
    assert [e for e in ventana.eventos() if e["type"] == "fin"] == []
    assert sorted(str(p) for p in tarjeta.rglob("*")) == antes


def test_volcar_en_tarjeta_con_nombre_vacio_termina_en_fin(tmp_path):
    tarjeta = tarjeta_falsa(tmp_path)
    crear_bruto(tarjeta, "C0001.MP4", 60, mtime=ts(2024, 11, 5))
    crear_proxy(tarjeta, "C0001S03.MP4", 20)
    clip_dir = tarjeta / "PRIVATE" / "M4ROOT" / "CLIP"
    api, ventana = api_de_prueba(tmp_path, str(tarjeta))
    try:
        api.iniciar()
        esperar_evento(ventana, "tarjeta")
        api.volcar("", "", [1], en_tarjeta=True)
        fin = esperar_evento(ventana, "fin")
    finally:
        api._al_cerrar()

    assert fin["ok"] is True
    assert fin["en_tarjeta"] is True
    assert fin["registro"] == f"Brutos sin tocar en {clip_dir}"
    assert not list(tarjeta.rglob("volcado_*.txt"))
    assert (clip_dir / "Proxys" / "C0001_Proxy.MP4").is_file()
    filas = dict(fin["filas"])
    assert filas["Brutos"] == "1 clips · se quedan en la tarjeta"
    assert filas["Proxies"] == (
        f"1 → carpeta {nucleo.CARPETA_PROXIES_TARJETA}{os.sep}")


def test_preparar_en_tarjeta_usa_la_carpeta_de_brutos_y_sin_proxy_en_tarjeta(
        tmp_path, monkeypatch):
    tarjeta = tarjeta_falsa(tmp_path)
    crear_bruto(tarjeta, "C0001.MP4", 10, mtime=ts(2024, 11, 5))
    crear_proxy(tarjeta, "C0001S03.MP4", 5)
    crear_bruto(tarjeta, "C0002.MP4", 20, mtime=ts(2024, 11, 5))
    crear_bruto(tarjeta, "C0003.MP4", 30, mtime=ts(2024, 11, 5))
    clip_dir = tarjeta / "PRIVATE" / "M4ROOT" / "CLIP"
    (clip_dir / "Proxys").mkdir()
    (clip_dir / "Proxys" / "C0003_Proxy.MP4").write_bytes(b"\0" * 30)
    api, ventana = api_de_prueba(tmp_path, str(tarjeta))
    try:
        api.iniciar()
        esperar_evento(ventana, "tarjeta")
        monkeypatch.setattr(proxies, "ffmpeg_ruta", lambda: "ffmpeg")
        capturado = {}

        def espacio_falso(base, necesario):
            capturado["base"] = base
            capturado["necesario"] = necesario
            return 10**12

        monkeypatch.setattr(nucleo, "comprobar_espacio", espacio_falso)

        respuesta = api.preparar("ignorado", str(tmp_path / "otra"), [1],
                                 None, False, True)
        assert respuesta == {
            "ok": True, "sin_proxy": ["C0002.MP4"], "puede_crear": True}
        assert capturado["base"] == clip_dir
        assert capturado["necesario"] == 5

        medidas = proxies.Medidas(100.0, 2.0, None)
        vistas = {}

        def medir_falso(seleccion, avisar):
            vistas["nombres"] = [c.ruta.name for c in seleccion]
            return {seleccion[0].ruta: medidas}

        monkeypatch.setattr(nucleo, "medir_sin_proxy", medir_falso)
        respuesta2 = api.preparar("ignorado", str(tmp_path / "otra"), [1],
                                  None, True, True)
        assert respuesta2 == {"ok": True, "a_crear": 1}
        assert vistas["nombres"] == ["C0002.MP4"]
        assert capturado["necesario"] == 5 + proxies.tamano_estimado(medidas)

        vacia = api.preparar("x", str(tmp_path), [], None, False, True)
        assert vacia["ok"] is False and vacia["mensaje"]
    finally:
        api._al_cerrar()


def test_detener_borrar_en_tarjeta_borra_solo_proxies_copiados(
        tmp_path, monkeypatch):
    tarjeta = tarjeta_falsa(tmp_path)
    clip_dir = tarjeta / "PRIVATE" / "M4ROOT" / "CLIP"
    b1 = crear_bruto(tarjeta, "C0001.MP4", 60, mtime=ts(2024, 11, 5))
    b2 = crear_bruto(tarjeta, "C0002.MP4", 70, mtime=ts(2024, 11, 5))
    crear_proxy(tarjeta, "C0001S03.MP4", 20)
    crear_proxy(tarjeta, "C0002S03.MP4", 30)
    api, ventana = api_de_prueba(tmp_path, str(tarjeta))
    copia = CopiaLenta(monkeypatch)
    try:
        api.iniciar()
        esperar_evento(ventana, "tarjeta")
        api.volcar("", "", [1], en_tarjeta=True)
        assert copia.copiado_uno.wait(2)
        api.pausar()
        api.detener("borrar")
        copia.continuar.set()
        detenido = esperar_evento(ventana, "detenido")
    finally:
        copia.continuar.set()
        api._al_cerrar()

    assert detenido["modo"] == "borrar"
    assert detenido["en_tarjeta"] is True
    assert detenido["borrados"] == 1
    assert b1.is_file() and b2.is_file()
    assert not (clip_dir / "Proxys").exists()


def test_detener_conservar_en_tarjeta_no_escribe_registro(tmp_path, monkeypatch):
    tarjeta = tarjeta_falsa(tmp_path)
    clip_dir = tarjeta / "PRIVATE" / "M4ROOT" / "CLIP"
    crear_bruto(tarjeta, "C0001.MP4", 60, mtime=ts(2024, 11, 5))
    crear_bruto(tarjeta, "C0002.MP4", 70, mtime=ts(2024, 11, 5))
    crear_proxy(tarjeta, "C0001S03.MP4", 20)
    crear_proxy(tarjeta, "C0002S03.MP4", 30)
    api, ventana = api_de_prueba(tmp_path, str(tarjeta))
    copia = CopiaLenta(monkeypatch)
    try:
        api.iniciar()
        esperar_evento(ventana, "tarjeta")
        api.volcar("", "", [1], en_tarjeta=True)
        assert copia.copiado_uno.wait(2)
        api.pausar()
        api.detener("conservar")
        copia.continuar.set()
        detenido = esperar_evento(ventana, "detenido")
    finally:
        copia.continuar.set()
        api._al_cerrar()

    assert detenido["modo"] == "conservar"
    assert detenido["en_tarjeta"] is True
    assert detenido["registro"] == f"Brutos sin tocar en {clip_dir}"
    assert detenido["copiados"] == 1
    assert not list(tarjeta.rglob("volcado_*.txt"))
    assert (clip_dir / "Proxys" / "C0001_Proxy.MP4").is_file()


def test_volcar_en_tarjeta_con_premiere_auto_crea_el_proyecto_en_clip(
        tmp_path, monkeypatch):
    datos = Path(__file__).parent / "datos" / "premiere"
    monkeypatch.setattr(gui.prproj, "PLANTILLA", datos / "plantilla.prproj")
    tarjeta = tarjeta_falsa(tmp_path)
    clip_dir = tarjeta / "PRIVATE" / "M4ROOT" / "CLIP"
    bruto = crear_bruto(tarjeta, "C4525.MP4", 10, mtime=ts(2024, 11, 5))
    shutil.copy(datos / "C4525M01.XML", clip_dir / "C4525M01.XML")
    crear_proxy(tarjeta, "C4525S03.MP4", 5)
    api, ventana = api_de_prueba(tmp_path, str(tarjeta))
    try:
        api.iniciar()
        esperar_evento(ventana, "tarjeta")
        fecha = api._jornadas[0].fecha
        api.volcar("", "", [1], None, False, True, True)
        fin = esperar_evento(ventana, "fin")
    finally:
        api._al_cerrar()

    salida = clip_dir / f"{nucleo.nombre_proyecto_tarjeta(fecha)}.prproj"
    assert fin["ok"] is True
    assert fin["premiere_auto"]["ok"] is True
    assert salida.is_file()
    raiz = ET.fromstring(gzip.decompress(salida.read_bytes()))
    rutas = {m.findtext("FilePath") for m in raiz.iter("Media")
             if m.findtext("FilePath")}
    assert str(bruto).replace("/", "\\") in rutas
    proxy = clip_dir / "Proxys" / "C4525_Proxy.MP4"
    assert str(proxy).replace("/", "\\") in rutas


class ProyectoFalsoTarjeta:
    """Doble de `proyecto_de_volcado` que admite las opciones de tarjeta."""

    def __init__(self, ruta):
        self.ruta = ruta
        self.llamadas = []

    def __call__(self, destino, brutos, avisar, **opciones):
        self.llamadas.append((destino, list(brutos), opciones))
        return self.ruta


def test_premiere_manual_en_tarjeta_pasa_opciones_y_brutos_completos(
        tmp_path, monkeypatch):
    monkeypatch.setattr(gui.prproj, "PLANTILLA", plantilla_de_prueba(tmp_path))
    tarjeta = tarjeta_falsa(tmp_path)
    clip_dir = tarjeta / "PRIVATE" / "M4ROOT" / "CLIP"
    crear_bruto(tarjeta, "C0001.MP4", 60, mtime=ts(2024, 11, 5))
    crear_bruto(tarjeta, "C0002.MP4", 70, mtime=ts(2024, 11, 5))
    crear_proxy(tarjeta, "C0001S03.MP4", 20)
    creado = clip_dir / "2024.11.05.prproj"
    proyecto = ProyectoFalsoTarjeta(creado)
    monkeypatch.setattr(gui.prproj, "proyecto_de_volcado", proyecto)
    abiertos = []
    monkeypatch.setattr(gui, "abrir_con_sistema", abiertos.append)
    api, ventana = api_de_prueba(tmp_path, str(tarjeta))
    try:
        api.iniciar()
        esperar_evento(ventana, "tarjeta")
        api.volcar("", "", [1], en_tarjeta=True)
        fin = esperar_evento(ventana, "fin")
        assert proyecto.llamadas == []
        respuesta = api.premiere_abrir()
    finally:
        api._al_cerrar()

    assert fin["premiere"] is True
    assert fin["premiere_auto"] is None
    assert fin["en_tarjeta"] is True
    assert respuesta["ok"] is True
    assert abiertos == [creado]
    assert len(proyecto.llamadas) == 1
    destino, brutos, opciones = proyecto.llamadas[0]
    assert destino == clip_dir
    assert brutos == [clip_dir / "C0001.MP4", clip_dir / "C0002.MP4"]
    assert opciones == {
        "carpeta_xml": "",
        "carpeta_proxies": nucleo.CARPETA_PROXIES_TARJETA,
        "nombre": "2024.11.05",
    }
