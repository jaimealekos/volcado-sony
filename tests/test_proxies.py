# -*- coding: utf-8 -*-
"""Pruebas de `volcadosony.proxies`: sin ffmpeg real, con un script Python falso."""

import sys
import threading
import time
from pathlib import Path

import pytest

from volcadosony import proxies


# ------------------------------- Utilidades ------------------------------- #

SALIDA_100P = """
Input #0, mov,mp4,m4a,3gp,3g2,mj2, from 'C0002.MP4':
  Metadata:
    major_brand     : XAVC
  Duration: 00:00:14.88, start: 0.000000, bitrate: 200000 kb/s
  Stream #0:0[0x1](und): Video: h264 (High) (avc1 / 0x31637661), yuv420p(tv, bt709), 3840x2160, 100 fps, 100 tbr, 100 tbn
  Stream #0:1[0x2](und): Audio: pcm_s16be, 48000 Hz, stereo
  Stream #0:2[0x3](und): Data: none (rtmd / 0x646d7472)
    timecode : 13:18:13:04
"""


def script_falso(tmp_path, cuerpo):
    ruta = tmp_path / "ffmpeg_falso.py"
    ruta.write_text(cuerpo, encoding="utf-8")
    return ruta


def ejecutable_falso(script, parcial):
    return [sys.executable, str(script), str(parcial)]


# --------------------- Criterio 1: analizar salida real -------------------- #

def test_analizar_salida_de_un_bruto_100p():
    m = proxies.analizar_salida(SALIDA_100P, "C0002.MP4")

    assert m == proxies.Medidas(100.0, 14.88, "13:18:13:04")


# --------------------- Criterio 2: datos que faltan ------------------------ #

def test_analizar_salida_sin_timecode_da_none():
    texto = SALIDA_100P.replace("    timecode : 13:18:13:04\n", "")
    m = proxies.analizar_salida(texto, "C0002.MP4")

    assert m.timecode is None


def test_analizar_salida_sin_duracion_es_error():
    texto = SALIDA_100P.replace("Duration: 00:00:14.88", "Duration: N/A")
    with pytest.raises(proxies.ErrorProxy) as info:
        proxies.analizar_salida(texto, "C0002.MP4")

    assert "C0002.MP4" in str(info.value)


def test_analizar_salida_sin_fps_es_error():
    texto = SALIDA_100P.replace("100 fps", "fps")
    with pytest.raises(proxies.ErrorProxy) as info:
        proxies.analizar_salida(texto, "C0002.MP4")

    assert "C0002.MP4" in str(info.value)


def test_analizar_salida_con_duracion_cero_es_error():
    texto = SALIDA_100P.replace("Duration: 00:00:14.88",
                                "Duration: 00:00:00.00")
    with pytest.raises(proxies.ErrorProxy) as info:
        proxies.analizar_salida(texto, "C0002.MP4")

    assert "C0002.MP4" in str(info.value)


# ----------------------- Criterio 3: bitrate de vídeo ---------------------- #

def test_bitrate_video_escala_con_la_cadencia():
    assert proxies.bitrate_video(50) == 6_000_000
    assert proxies.bitrate_video(100) == 12_000_000
    assert proxies.bitrate_video(25) == 3_000_000


# -------------------------- Criterio 4: orden ----------------------------- #

def test_orden_lleva_timecode_gop_y_marca():
    dst = Path("C0002_Proxy.MP4")
    m = proxies.Medidas(100.0, 1.0, "13:18:13:04")

    args = proxies.orden("ffmpeg", Path("C0002.MP4"), dst, m)

    assert args[-1] == str(dst)
    assert args[args.index("-timecode") + 1] == "13:18:13:04"
    assert args[args.index("-g") + 1] == "100"
    assert args[args.index("-brand") + 1] == "XAVC"
    assert "yuvj420p" in " ".join(args)


def test_orden_sin_timecode_no_lo_incluye_y_gop_a_25():
    m = proxies.Medidas(25.0, 1.0, None)

    args = proxies.orden("ffmpeg", Path("C0001.MP4"), Path("salida.MP4"), m)

    assert "-timecode" not in args
    assert args[args.index("-g") + 1] == "25"


# ----------------------- Criterio 5: proxy creado ------------------------- #

def test_crear_proxy_avanza_y_deja_el_destino(tmp_path, monkeypatch):
    src = tmp_path / "C0002.MP4"
    src.write_bytes(b"bruto")
    dst = tmp_path / "Proxies" / "C0002_Proxy.MP4"
    dst.parent.mkdir()
    parcial = dst.with_name(dst.name + ".part")

    script = script_falso(
        tmp_path,
        "import sys\n"
        "parcial = sys.argv[1]\n"
        "for n in (0, 2_500_000, 14_880_000):\n"
        "    print(f'out_time_us={n}', flush=True)\n"
        "open(parcial, 'wb').write(b'proxy')\n")
    monkeypatch.setattr(
        proxies, "orden",
        lambda ff, s, d, m: ejecutable_falso(script, d))

    avances = []
    estado = proxies.crear_proxy(
        sys.executable, src, dst, proxies.Medidas(50.0, 14.88, None),
        avances.append, threading.Event(), threading.Event(), lambda *a: None)

    assert estado == "creado"
    assert dst.read_bytes() == b"proxy"
    assert not parcial.exists()
    assert avances[-1] == 1.0
    assert all(0.0 <= valor <= 1.0 for valor in avances)


# --------------------- Criterio 6: ffmpeg que falla ----------------------- #

def test_crear_proxy_con_codigo_de_error_limpia_el_part(tmp_path, monkeypatch):
    src = tmp_path / "C0002.MP4"
    src.write_bytes(b"bruto")
    dst = tmp_path / "Proxies" / "C0002_Proxy.MP4"
    dst.parent.mkdir()
    parcial = dst.with_name(dst.name + ".part")

    script = script_falso(
        tmp_path,
        "import sys\n"
        "sys.stderr.write('bruto ilegible')\n"
        "sys.exit(1)\n")
    monkeypatch.setattr(
        proxies, "orden",
        lambda ff, s, d, m: ejecutable_falso(script, parcial))

    with pytest.raises(proxies.ErrorProxy) as info:
        proxies.crear_proxy(
            sys.executable, src, dst, proxies.Medidas(50.0, 1.0, None),
            lambda _: None, threading.Event(), threading.Event(),
            lambda *a: None)

    assert "C0002.MP4" in str(info.value)
    assert "bruto ilegible" in str(info.value)
    assert not parcial.exists()
    assert not dst.exists()


# ------------------------ Criterio 7: cancelación ------------------------- #

def test_crear_proxy_cancelado_mata_y_limpia_el_part(tmp_path, monkeypatch):
    src = tmp_path / "C0002.MP4"
    src.write_bytes(b"bruto")
    dst = tmp_path / "Proxies" / "C0002_Proxy.MP4"
    dst.parent.mkdir()
    parcial = dst.with_name(dst.name + ".part")

    script = script_falso(
        tmp_path,
        "import sys, time\n"
        "open(sys.argv[1], 'wb').write(b'parcial')\n"
        "time.sleep(10)\n")
    monkeypatch.setattr(
        proxies, "orden",
        lambda ff, s, d, m: ejecutable_falso(script, parcial))

    cancelar = threading.Event()
    cancelar.set()
    inicio = time.monotonic()

    with pytest.raises(proxies.ProxyCancelado):
        proxies.crear_proxy(
            sys.executable, src, dst, proxies.Medidas(50.0, 1.0, None),
            lambda _: None, cancelar, threading.Event(), lambda *a: None)

    assert time.monotonic() - inicio < 3
    assert not parcial.exists()
    assert not dst.exists()


# ------------------------ Criterio 8: ya existía -------------------------- #

def test_crear_proxy_con_destino_existente_se_omite(tmp_path, monkeypatch):
    src = tmp_path / "C0002.MP4"
    src.write_bytes(b"bruto")
    dst = tmp_path / "Proxies" / "C0002_Proxy.MP4"
    dst.parent.mkdir()
    dst.write_bytes(b"ya estaba")

    def no_ordenar(*args):
        raise AssertionError("no debe lanzarse ffmpeg")

    monkeypatch.setattr(proxies, "orden", no_ordenar)

    avances = []
    estado = proxies.crear_proxy(
        "ffmpeg", src, dst, proxies.Medidas(50.0, 1.0, None),
        avances.append, threading.Event(), threading.Event(), lambda *a: None)

    assert estado == "omitido"
    assert avances == [1.0]
    assert dst.read_bytes() == b"ya estaba"


# ------------------------------ Pausa real -------------------------------- #

def test_crear_proxy_se_pausa_y_reanuda(tmp_path, monkeypatch):
    src = tmp_path / "C0002.MP4"
    src.write_bytes(b"bruto")
    dst = tmp_path / "Proxies" / "C0002_Proxy.MP4"
    dst.parent.mkdir()
    parcial = dst.with_name(dst.name + ".part")
    marca = tmp_path / "listo.txt"

    script = script_falso(
        tmp_path,
        "import sys, time\n"
        "open(sys.argv[1], 'wb').write(b'proxy')\n"
        "open(sys.argv[2], 'w').write('listo')\n"
        "time.sleep(1)\n")
    monkeypatch.setattr(
        proxies, "orden",
        lambda ff, s, d, m: [sys.executable, str(script), str(d), str(marca)])

    llamadas = []
    monkeypatch.setattr(proxies, "suspender",
                        lambda proceso: llamadas.append("suspender"))
    monkeypatch.setattr(proxies, "reanudar",
                        lambda proceso: llamadas.append("reanudar"))

    pausa = threading.Event()

    def alternar():
        fin = time.monotonic() + 5
        while not marca.exists() and time.monotonic() < fin:
            time.sleep(0.01)
        pausa.set()
        time.sleep(0.2)
        pausa.clear()

    hilo = threading.Thread(target=alternar, daemon=True)
    hilo.start()
    pausas = []
    try:
        estado = proxies.crear_proxy(
            sys.executable, src, dst, proxies.Medidas(50.0, 1.0, None),
            lambda _: None, threading.Event(), pausa,
            lambda pausado, segundos: pausas.append((pausado, segundos)))
    finally:
        hilo.join(2)

    assert estado == "creado"
    assert llamadas == ["suspender", "reanudar"]
    assert pausas[0] == (True, 0.0)
    assert pausas[1][0] is False
    assert pausas[1][1] > 0
    assert not parcial.exists()


# ------------------------ Cancelación ya en marcha ------------------------ #

def test_crear_proxy_cancelado_con_el_proceso_en_marcha(tmp_path, monkeypatch):
    src = tmp_path / "C0002.MP4"
    src.write_bytes(b"bruto")
    dst = tmp_path / "Proxies" / "C0002_Proxy.MP4"
    dst.parent.mkdir()
    parcial = dst.with_name(dst.name + ".part")

    script = script_falso(
        tmp_path,
        "import sys, time\n"
        "open(sys.argv[1], 'wb').write(b'parcial')\n"
        "time.sleep(10)\n")
    monkeypatch.setattr(
        proxies, "orden",
        lambda ff, s, d, m: ejecutable_falso(script, d))

    cancelar = threading.Event()
    temporizador = threading.Timer(0.3, cancelar.set)
    temporizador.daemon = True
    temporizador.start()
    inicio = time.monotonic()

    with pytest.raises(proxies.ProxyCancelado):
        proxies.crear_proxy(
            sys.executable, src, dst, proxies.Medidas(50.0, 1.0, None),
            lambda _: None, cancelar, threading.Event(), lambda *a: None)

    assert time.monotonic() - inicio < 3
    assert not parcial.exists()
    assert not dst.exists()


# ------------------- Fallos del hilo de avance y de la pausa -------------- #

def test_crear_proxy_si_el_hilo_de_avance_falla_mata_ffmpeg(tmp_path, monkeypatch):
    src = tmp_path / "C0002.MP4"
    src.write_bytes(b"bruto")
    dst = tmp_path / "Proxies" / "C0002_Proxy.MP4"
    dst.parent.mkdir()
    parcial = dst.with_name(dst.name + ".part")

    script = script_falso(
        tmp_path,
        "import sys, time\n"
        "print('out_time_us=1000000', flush=True)\n"
        "time.sleep(10)\n")
    monkeypatch.setattr(
        proxies, "orden",
        lambda ff, s, d, m: ejecutable_falso(script, d))

    def al_avance(_):
        raise RuntimeError("avance roto")

    inicio = time.monotonic()
    with pytest.raises(proxies.ErrorProxy) as info:
        proxies.crear_proxy(
            sys.executable, src, dst, proxies.Medidas(50.0, 1.0, None),
            al_avance, threading.Event(), threading.Event(), lambda *a: None)

    assert "avance roto" in str(info.value)
    assert time.monotonic() - inicio < 3
    assert not parcial.exists()


def test_crear_proxy_si_falla_suspender_mata_ffmpeg_y_limpia(tmp_path, monkeypatch):
    src = tmp_path / "C0002.MP4"
    src.write_bytes(b"bruto")
    dst = tmp_path / "Proxies" / "C0002_Proxy.MP4"
    dst.parent.mkdir()
    parcial = dst.with_name(dst.name + ".part")

    script = script_falso(
        tmp_path,
        "import sys, time\n"
        "open(sys.argv[1], 'wb').write(b'parcial')\n"
        "time.sleep(10)\n")
    monkeypatch.setattr(
        proxies, "orden",
        lambda ff, s, d, m: ejecutable_falso(script, d))
    monkeypatch.setattr(
        proxies, "suspender",
        lambda proceso: (_ for _ in ()).throw(
            proxies.ErrorProxy("no se pudo suspender")))

    pausa = threading.Event()
    pausa.set()
    inicio = time.monotonic()

    with pytest.raises(proxies.ErrorProxy) as info:
        proxies.crear_proxy(
            sys.executable, src, dst, proxies.Medidas(50.0, 1.0, None),
            lambda _: None, threading.Event(), pausa, lambda *a: None)

    assert "no se pudo suspender" in str(info.value)
    assert time.monotonic() - inicio < 3
    assert not parcial.exists()
