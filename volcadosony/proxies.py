# -*- coding: utf-8 -*-
r"""
Proxies de vídeo: medir un bruto con ffmpeg y crear un proxy con el mismo
formato que el que graba la cámara (MP4 XAVC, H.264 Main 1280x720 yuvj420p,
AAC 128 kbit/s), conservando la cadencia y el timecode del bruto.

Sin interfaz y sin depender de `nucleo`: recibe rutas, medidas y funciones de
retorno. El ffmpeg lo pone `imageio-ffmpeg` (o el del sistema si no está).
"""

import ctypes
import os
import re
import shutil
import signal
import subprocess
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

# ----------------------------- Configuración ------------------------------ #

ANCHO, ALTO = 1280, 720
BITRATE_50P = 6_000_000          # bit/s de vídeo de un proxy de 50p (medido)
BITRATE_AUDIO = 128_000          # bit/s AAC
GOP_S = 1                        # segundos entre fotogramas clave
PRESET_X264 = "fast"
ESPERA_S = 0.1                   # tramo de sondeo de pausa/cancelación
TIMEOUT_MEDIR_S = 20             # espera máxima de `medir`

SIN_VENTANA = getattr(subprocess, "CREATE_NO_WINDOW", 0)
PROCESS_SUSPEND_RESUME = 0x0800


class ErrorProxy(Exception):
    """Fallo al medir o al crear un proxy; el mensaje lleva el fichero."""


class ProxyCancelado(Exception):
    """Se pidió cancelar mientras se creaba el proxy."""


# -------------------------------- ffmpeg ---------------------------------- #

def ffmpeg_ruta() -> str | None:
    """Ruta del ffmpeg de `imageio-ffmpeg`, del sistema o `None`."""
    try:
        import imageio_ffmpeg
        exe = imageio_ffmpeg.get_ffmpeg_exe()
    except (ImportError, RuntimeError):
        exe = None
    if exe:
        return exe
    return shutil.which("ffmpeg")


# -------------------------------- Medidas --------------------------------- #

@dataclass
class Medidas:
    fps: float              # p. ej. 50.0, 100.0, 25.0, 29.97
    duracion: float         # segundos
    timecode: str | None    # "13:18:13:04" o None


RE_DURACION = re.compile(r"Duration: (\d+):(\d+):(\d+(?:\.\d+)?)")
RE_FPS = re.compile(r"(\d+(?:\.\d+)?) fps")
RE_TIMECODE = re.compile(r"timecode\s*:\s*(\d\d:\d\d:\d\d[:;]\d\d)")


def analizar_salida(texto: str, nombre: str) -> Medidas:
    """Medidas de la salida de `ffmpeg -i`; `ErrorProxy` si faltan datos."""
    m = RE_DURACION.search(texto)
    if not m:
        raise ErrorProxy(f"{nombre}: no se pudo medir el vídeo: no se encontró "
                         "la duración")
    duracion = int(m.group(1)) * 3600 + int(m.group(2)) * 60 + float(m.group(3))
    if duracion <= 0:
        raise ErrorProxy(f"{nombre}: no se pudo medir el vídeo: la duración "
                         "no es válida")

    fps = None
    for linea in texto.splitlines():
        if "Video:" in linea:
            mf = RE_FPS.search(linea)
            if mf:
                fps = float(mf.group(1))
            break
    if fps is None:
        raise ErrorProxy(f"{nombre}: no se pudo medir el vídeo: no se encontró "
                         "la cadencia (fps)")

    mt = RE_TIMECODE.search(texto)
    return Medidas(fps, duracion, mt.group(1) if mt else None)


def medir(ffmpeg: str, video: Path) -> Medidas:
    """Ejecuta `ffmpeg -i <video>` y lee sus medidas de stderr."""
    try:
        proceso = subprocess.run(
            [ffmpeg, "-hide_banner", "-i", str(video)],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            timeout=TIMEOUT_MEDIR_S, creationflags=SIN_VENTANA)
    except subprocess.TimeoutExpired as e:
        raise ErrorProxy(f"{video.name}: no se pudo medir el vídeo: tardó más "
                         f"de {TIMEOUT_MEDIR_S} s") from e
    except OSError as e:
        raise ErrorProxy(f"{video.name}: no se pudo medir el vídeo: {e}") from e

    return analizar_salida(proceso.stderr.decode("utf-8", "replace"), video.name)


# ------------------------------- Órdenes ---------------------------------- #

def bitrate_video(fps: float) -> int:
    """Bit/s de vídeo del proxy, proporcional a la cadencia de 50p medida."""
    return round(BITRATE_50P * fps / 50)


def tamano_estimado(m: Medidas) -> int:
    """Bytes que ocupará el proxy (vídeo más audio) según sus medidas."""
    return int((bitrate_video(m.fps) + BITRATE_AUDIO) * m.duracion / 8)


def orden(ffmpeg: str, src: Path, dst: Path, m: Medidas) -> list[str]:
    """Argumentos exactos de ffmpeg para crear el proxy de `src` en `dst`."""
    b = bitrate_video(m.fps)
    fps_gop = max(1, round(m.fps * GOP_S))
    args = [
        ffmpeg, "-hide_banner", "-v", "error", "-nostats", "-y",
        "-hwaccel", "auto", "-i", str(src),
        "-map", "0:v:0", "-map", "0:a:0?",
        "-vf", f"scale={ANCHO}:{ALTO}:flags=bicubic:out_range=full,"
               "format=yuvj420p",
        "-c:v", "libx264", "-profile:v", "main", "-preset", PRESET_X264,
        "-b:v", str(b), "-maxrate", str(b), "-bufsize", str(b),
        "-g", str(fps_gop),
        "-color_range", "pc", "-colorspace", "bt709",
        "-color_primaries", "bt709", "-color_trc", "bt709",
        "-c:a", "aac", "-b:a", str(BITRATE_AUDIO), "-ar", "48000", "-ac", "2",
    ]
    if m.timecode is not None:
        args += ["-timecode", m.timecode]
    args += ["-brand", "XAVC", "-movflags", "+faststart", "-f", "mp4",
             "-progress", "pipe:1", str(dst)]
    return args


# ------------------------------ Suspensión -------------------------------- #

def _nt_proceso(pid: int, funcion: str) -> None:
    kernel32 = ctypes.windll.kernel32
    kernel32.OpenProcess.restype = ctypes.c_void_p
    handle = kernel32.OpenProcess(PROCESS_SUSPEND_RESUME, False, pid)
    if not handle:
        raise ctypes.WinError()
    try:
        estado = getattr(ctypes.windll.ntdll, funcion)(ctypes.c_void_p(handle))
        if estado != 0:
            raise OSError(estado, f"{funcion} falló")
    finally:
        kernel32.CloseHandle(ctypes.c_void_p(handle))


def suspender(proceso: subprocess.Popen) -> None:
    """Suspende el proceso (Windows: NtSuspendProcess; otros: SIGSTOP)."""
    try:
        if os.name == "nt":
            _nt_proceso(proceso.pid, "NtSuspendProcess")
        else:
            os.kill(proceso.pid, signal.SIGSTOP)
    except (OSError, AttributeError) as e:
        raise ErrorProxy(f"No se pudo suspender el proceso {proceso.pid}: "
                         f"{e}") from e


def reanudar(proceso: subprocess.Popen) -> None:
    """Reanuda el proceso (Windows: NtResumeProcess; otros: SIGCONT)."""
    try:
        if os.name == "nt":
            _nt_proceso(proceso.pid, "NtResumeProcess")
        else:
            os.kill(proceso.pid, signal.SIGCONT)
    except (OSError, AttributeError) as e:
        raise ErrorProxy(f"No se pudo reanudar el proceso {proceso.pid}: "
                         f"{e}") from e


# -------------------------------- Creación -------------------------------- #

def _leer_stdout(proceso: subprocess.Popen, duracion: float,
                 al_avance: Callable[[float], None],
                 fallos: list[BaseException]) -> None:
    try:
        for linea in proceso.stdout:
            for clave in ("out_time_us=", "out_time_ms="):
                if clave in linea:
                    valor = linea.split(clave, 1)[1].strip()
                    try:
                        micros = int(valor)
                    except ValueError:
                        break
                    al_avance(min(1.0, micros / 1e6 / duracion))
                    break
    except Exception as e:  # el hilo no puede morir en silencio
        fallos.append(e)


def _leer_stderr(proceso: subprocess.Popen, trozos: list[str]) -> None:
    for linea in proceso.stderr:
        trozos.append(linea)


def crear_proxy(ffmpeg: str, src: Path, dst: Path, m: Medidas,
                al_avance: Callable[[float], None],
                cancelar: threading.Event, pausa: threading.Event,
                al_pausa: Callable[[bool, float], None]) -> str:
    """Crea el proxy en `dst`; devuelve "creado" u "omitido"."""
    if dst.exists() and dst.stat().st_size > 0:
        al_avance(1.0)
        return "omitido"

    parcial = dst.with_name(dst.name + ".part")
    try:
        try:
            proceso = subprocess.Popen(
                orden(ffmpeg, src, parcial, m),
                stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                text=True, encoding="utf-8", errors="replace",
                creationflags=SIN_VENTANA)
        except OSError as e:
            raise ErrorProxy(f"{src.name}: no se pudo crear el proxy: "
                             f"{e}") from e

        errores: list[str] = []
        fallos: list[Exception] = []
        hilo_out = threading.Thread(
            target=_leer_stdout, args=(proceso, m.duracion, al_avance, fallos),
            daemon=True)
        hilo_err = threading.Thread(
            target=_leer_stderr, args=(proceso, errores), daemon=True)
        hilo_out.start()
        hilo_err.start()

        suspendido = False
        desde_pausa = 0.0
        try:
            while proceso.poll() is None:
                if fallos:
                    proceso.kill()
                    proceso.wait()
                    raise ErrorProxy(f"{src.name}: no se pudo crear el proxy: "
                                     f"{fallos[0]}")
                if cancelar.is_set():
                    proceso.kill()
                    proceso.wait()
                    raise ProxyCancelado(
                        f"{src.name}: creación del proxy cancelada")
                if pausa.is_set() and not suspendido:
                    suspender(proceso)
                    suspendido = True
                    desde_pausa = time.monotonic()
                    al_pausa(True, 0.0)
                elif not pausa.is_set() and suspendido:
                    reanudar(proceso)
                    suspendido = False
                    al_pausa(False, time.monotonic() - desde_pausa)
                time.sleep(ESPERA_S)
        finally:
            if proceso.poll() is None:
                proceso.kill()
                proceso.wait()
            hilo_out.join(1.0)
            hilo_err.join(1.0)

        if fallos:
            raise ErrorProxy(f"{src.name}: no se pudo crear el proxy: "
                             f"{fallos[0]}")
        if proceso.returncode != 0:
            motivo = "".join(errores).strip()[:300]
            if not motivo:
                motivo = f"ffmpeg terminó con código {proceso.returncode}"
            raise ErrorProxy(f"{src.name}: no se pudo crear el proxy: {motivo}")

        os.replace(parcial, dst)
        try:
            shutil.copystat(src, dst)
        except OSError:
            pass
        al_avance(1.0)
        return "creado"
    finally:
        if parcial.exists():
            parcial.unlink()
