# -*- coding: utf-8 -*-
"""Pruebas de `volcadosony.premiere`: XML de Sony y .prproj sin Premiere."""

import gzip
import hashlib
import os
import re
import shutil
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

from volcadosony import premiere

DATOS = Path(__file__).parent / "datos" / "premiere"
PLANTILLA = DATOS / "plantilla.prproj"
XML_EJEMPLO = DATOS / "C4525M01.XML"

FOTOGRAMA_25P = 10160640000
NS = "urn:schemas-professionalDisc:nonRealTimeMeta:ver.2.20"
MARCA = re.compile(r"\{[A-Z_]+\}")


# ------------------------------- Utilidades ------------------------------- #

def escribir_xml(ruta: Path, fps: str = "25p", fotogramas: int = 312,
                 ltc: str | None = "16570622", canales: int = 2,
                 ancho: int = 3840, alto: int = 2160) -> Path:
    tabla = (f'<LtcChangeTable tcFps="25">'
             f'<LtcChange frameCount="0" value="{ltc}" status="increment"/>'
             f"</LtcChangeTable>") if ltc is not None else ""
    ruta.write_text(
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        f'<NonRealTimeMeta xmlns="{NS}">'
        f'<Duration value="{fotogramas}"/>'
        f"{tabla}"
        "<VideoFormat>"
        f'<VideoFrame formatFps="{fps}"/>'
        f'<VideoLayout pixel="{ancho}" numOfVerticalLine="{alto}" aspectRatio="16:9"/>'
        "</VideoFormat>"
        f'<AudioFormat numOfChannel="{canales}"/>'
        "</NonRealTimeMeta>",
        encoding="utf-8")
    return ruta


def clip(nombre: str, duracion: int, carpeta: Path, con_proxy: bool = False,
         inicio_tc: int = 0) -> premiere.ClipPremiere:
    bruto = carpeta / nombre
    proxy = (carpeta / "Proxies" / f"{Path(nombre).stem}_Proxy.MP4"
             if con_proxy else None)
    return premiere.ClipPremiere(
        bruto=bruto, proxy=proxy, fotograma=FOTOGRAMA_25P, duracion=duracion,
        inicio_tc=inicio_tc, ancho=3840, alto=2160)


def leer_prproj(ruta: Path) -> ET.Element:
    return ET.fromstring(gzip.decompress(ruta.read_bytes()))


def resolver(raiz: ET.Element, ref: str) -> ET.Element:
    for elemento in raiz:
        if elemento.get("ObjectID") == ref or elemento.get("ObjectUID") == ref:
            return elemento
    raise AssertionError(f"No existe el objeto {ref}")


def buscar_bin(raiz: ET.Element, nombre: str) -> ET.Element:
    for elemento in raiz.findall("BinProjectItem"):
        if elemento.findtext("ProjectItem/Name") == nombre:
            return elemento
    raise AssertionError(f"No existe la carpeta {nombre}")


def buscar_secuencia(raiz: ET.Element, nombre: str) -> ET.Element:
    for elemento in raiz.findall("Sequence"):
        if elemento.findtext("Name") == nombre:
            return elemento
    raise AssertionError(f"No existe la secuencia {nombre}")


def pista(raiz: ET.Element, secuencia: ET.Element, indice_grupo: int) -> ET.Element:
    grupo_ref = secuencia.findall("TrackGroups/TrackGroup")[indice_grupo]
    grupo = resolver(raiz, grupo_ref.find("Second").get("ObjectRef"))
    track = grupo.find('TrackGroup/Tracks/Track[@Index="0"]')
    assert track is not None
    return resolver(raiz, track.get("ObjectURef"))


def track_items(raiz: ET.Element, track: ET.Element) -> list[ET.Element]:
    contenedor = track.find("ClipTrack/ClipItems/TrackItems")
    if contenedor is None:
        return []
    return [resolver(raiz, item.get("ObjectRef"))
            for item in contenedor.findall("TrackItem")]


def nombres_en_items(raiz: ET.Element) -> list[str]:
    bin_brutos = buscar_bin(raiz, premiere.CARPETA)
    items = bin_brutos.find("ProjectItemContainer/Items")
    nombres = []
    for item in items.findall("Item"):
        cpi = resolver(raiz, item.get("ObjectURef"))
        nombres.append(cpi.findtext("ProjectItem/Name"))
    return nombres


def plantilla_plana_modificada(tmp_path: Path, modificar) -> Path:
    """Copia la plantilla como XML plano y aplica `modificar(raiz)`."""
    raiz = ET.fromstring(gzip.decompress(PLANTILLA.read_bytes()))
    modificar(raiz)
    destino = tmp_path / "plantilla.xml"
    destino.parent.mkdir(parents=True, exist_ok=True)
    ET.ElementTree(raiz).write(destino, encoding="utf-8", xml_declaration=True)
    return destino


# ---------------------- Configuración de la plantilla ---------------------- #

def test_plantilla_desde_variable_de_entorno(tmp_path, monkeypatch):
    ruta = tmp_path / "plantilla.prproj"
    monkeypatch.setenv("VOLCADO_PLANTILLA_PREMIERE", str(ruta))
    assert premiere._plantilla_configurada() == ruta


def test_plantilla_desde_fichero_y_por_defecto(tmp_path, monkeypatch):
    monkeypatch.delenv("VOLCADO_PLANTILLA_PREMIERE", raising=False)
    monkeypatch.setattr(premiere, "_base_configuracion", lambda: tmp_path)
    fichero = tmp_path / "plantilla_premiere.txt"
    ruta = tmp_path / "mi plantilla.prproj"
    fichero.write_text(f"  {ruta} \n", encoding="utf-8")
    assert premiere._plantilla_configurada() == ruta
    fichero.write_text("\n", encoding="utf-8")
    assert premiere._plantilla_configurada() == premiere.PLANTILLA_POR_DEFECTO


# --------------- Criterio 1: XML de ejemplo de la cámara -------------------- #

def test_leer_clip_del_xml_de_ejemplo():
    bruto = Path("C4525.MP4")
    c = premiere.leer_clip(bruto, XML_EJEMPLO, None)

    assert c == premiere.ClipPremiere(
        bruto=bruto, proxy=None, fotograma=10160640000,
        duracion=3170119680000, inicio_tc=20224154442240000,
        ancho=3840, alto=2160)


# ------------------ Criterio 2: cadencias enteras y fraccionarias ---------- #

def test_leer_clip_con_2997p_y_50p(tmp_path):
    c2997 = premiere.leer_clip(
        tmp_path / "C1.MP4", escribir_xml(tmp_path / "C1M01.XML", "29.97p"), None)
    c50 = premiere.leer_clip(
        tmp_path / "C2.MP4", escribir_xml(tmp_path / "C2M01.XML", "50p"), None)

    assert c2997.fotograma == 8475667200
    assert c50.fotograma == 5080320000


# -------------------- Criterio 3: XML inválido o incompleto ---------------- #

def test_leer_clip_con_cuatro_canales_es_error(tmp_path):
    xml = escribir_xml(tmp_path / "C1M01.XML", canales=4)
    with pytest.raises(premiere.ErrorPremiere) as info:
        premiere.leer_clip(tmp_path / "C1.MP4", xml, None)

    assert xml.name in str(info.value)


def test_leer_clip_sin_tabla_de_timecode_es_error(tmp_path):
    xml = escribir_xml(tmp_path / "C1M01.XML", ltc=None)
    with pytest.raises(premiere.ErrorPremiere) as info:
        premiere.leer_clip(tmp_path / "C1.MP4", xml, None)

    assert xml.name in str(info.value)


def test_leer_clip_sin_xml_es_error(tmp_path):
    with pytest.raises(premiere.ErrorPremiere) as info:
        premiere.leer_clip(tmp_path / "C1.MP4", tmp_path / "no_existe.XML", None)

    assert "no_existe.XML" in str(info.value)


# ------------- Criterio 4: proyecto con tres clips ------------------------- #

def test_crear_proyecto_con_tres_clips(tmp_path):
    entrega = tmp_path / "entrega"
    entrega.mkdir()
    duraciones = [1000, 2000, 3000]
    clips = [clip(f"C000{n}.MP4", duraciones[n - 1], tmp_path)
             for n in (1, 2, 3)]
    salida = entrega / "Proyecto.prproj"

    resultado = premiere.crear_proyecto(PLANTILLA, clips, salida)

    assert resultado == salida
    assert salida.read_bytes()[:2] == b"\x1f\x8b"
    raiz = leer_prproj(salida)

    bin_brutos = buscar_bin(raiz, premiere.CARPETA)
    items = bin_brutos.find("ProjectItemContainer/Items")
    assert len(items.findall("Item")) == 3

    secuencia = buscar_secuencia(raiz, premiere.SECUENCIA)
    items_v1 = track_items(raiz, pista(raiz, secuencia, 0))
    items_a1 = track_items(raiz, pista(raiz, secuencia, 1))
    assert len(items_v1) == 3
    assert len(items_a1) == 3

    links = secuencia.find(
        "PersistentGroupContainer/LinkContainer/Links")
    assert len(links.findall("Link")) == 3

    inicios = [int(item.findtext(".//Start")) for item in items_v1]
    finales = [int(item.findtext(".//End")) for item in items_v1]
    assert inicios == [0, duraciones[0], duraciones[0] + duraciones[1]]
    assert finales == [duraciones[0], duraciones[0] + duraciones[1],
                       sum(duraciones)]

    ids = {e.get("ObjectID") for e in raiz if e.get("ObjectID")}
    uids = {e.get("ObjectUID") for e in raiz if e.get("ObjectUID")}
    for raiz_hijo in raiz:
        if raiz_hijo.tag == "Project":  # estado de la interfaz, no objetos
            continue
        for elemento in raiz_hijo.iter():
            for atributo, valor in elemento.attrib.items():
                if atributo == "ObjectRef":
                    assert valor in ids, f"ObjectRef roto: {valor}"
                elif atributo == "ObjectURef":
                    assert valor in uids, f"ObjectURef roto: {valor}"

    for elemento in raiz.iter():
        for valor in elemento.attrib.values():
            assert not re.fullmatch(r"@\d+", valor)
        assert "Papel" not in elemento.attrib
        for texto in (elemento.text, elemento.tail):
            if texto:
                assert not MARCA.search(texto)

    object_ids = [e.get("ObjectID") for e in raiz if e.get("ObjectID")]
    assert len(object_ids) == len(set(object_ids))


def test_crear_proyecto_sin_clips_es_error(tmp_path):
    with pytest.raises(premiere.ErrorPremiere) as info:
        premiere.crear_proyecto(PLANTILLA, [], tmp_path / "Proyecto.prproj")

    assert str(info.value) == "No hay clips para el proyecto de Premiere"


# --------------- Criterio 5: V1 ya ocupada hasta T ------------------------- #

def test_el_primer_clip_empieza_donde_acaba_v1(tmp_path):
    def ocupar(raiz):
        secuencia = buscar_secuencia(raiz, premiere.SECUENCIA)
        grupo_ref = secuencia.findall("TrackGroups/TrackGroup")[0]
        grupo = resolver(raiz, grupo_ref.find("Second").get("ObjectRef"))
        track = resolver(raiz, grupo.find(
            'TrackGroup/Tracks/Track[@Index="0"]').get("ObjectURef"))
        nuevo_id = str(max(int(e.get("ObjectID")) for e in raiz
                           if e.get("ObjectID")) + 1)
        target = ET.SubElement(raiz, "VideoClipTrackItem",
                               {"ObjectID": nuevo_id})
        clip_track_item = ET.SubElement(target, "ClipTrackItem")
        track_item = ET.SubElement(clip_track_item, "TrackItem")
        ET.SubElement(track_item, "Start").text = "0"
        ET.SubElement(track_item, "End").text = "555"
        clip_items = track.find("ClipTrack/ClipItems")
        contenedor = ET.SubElement(clip_items, "TrackItems", {"Version": "1"})
        ET.SubElement(contenedor, "TrackItem",
                      {"Index": "0", "ObjectRef": nuevo_id})

    plantilla = plantilla_plana_modificada(tmp_path, ocupar)
    entrega = tmp_path / "entrega"
    entrega.mkdir()
    salida = entrega / "Proyecto.prproj"

    premiere.crear_proyecto(plantilla, [clip("C0001.MP4", 700, tmp_path)], salida)

    raiz = leer_prproj(salida)
    secuencia = buscar_secuencia(raiz, premiere.SECUENCIA)
    items = track_items(raiz, pista(raiz, secuencia, 0))
    assert len(items) == 2
    nuevo = items[-1]
    assert int(nuevo.findtext(".//Start")) == 555
    assert int(nuevo.findtext(".//End")) == 1255


# --------------------- Criterio 6: clip sin proxy -------------------------- #

def test_clip_sin_proxy_no_lleva_proxy(tmp_path):
    entrega = tmp_path / "entrega"
    entrega.mkdir()
    clips = [clip("C0001.MP4", 100, tmp_path, con_proxy=True),
             clip("C0002.MP4", 200, tmp_path, con_proxy=True),
             clip("C0003.MP4", 300, tmp_path, con_proxy=False)]
    salida = entrega / "Proyecto.prproj"

    premiere.crear_proyecto(PLANTILLA, clips, salida)

    raiz = leer_prproj(salida)
    cpi = next(e for e in raiz.findall("ClipProjectItem")
               if e.findtext("ProjectItem/Name") == "C0003.MP4")
    master = resolver(raiz, cpi.find("MasterClip").get("ObjectURef"))
    video_clip = resolver(
        raiz, master.find('Clips/Clip[@Index="0"]').get("ObjectRef"))
    video_fuente = resolver(raiz, video_clip.find(".//Source").get("ObjectRef"))
    audio_clip = resolver(
        raiz, master.find('Clips/Clip[@Index="1"]').get("ObjectRef"))
    audio_fuente = resolver(raiz, audio_clip.find(".//Source").get("ObjectRef"))

    assert video_fuente.find("MediaSource/Content/ProxyMedia") is None
    assert audio_fuente.find("MediaSource/Content/AudioProxies") is None
    assert len(raiz.findall("AudioProxy")) == 4


# ------------------------- Criterio 7: rutas relativas --------------------- #

def test_las_rutas_relativas_son_respecto_a_la_carpeta_de_salida(tmp_path):
    entrega = tmp_path / "destino"
    (entrega / "Proxies").mkdir(parents=True)
    bruto = entrega / "C0001.MP4"
    proxy = entrega / "Proxies" / "C0001_Proxy.MP4"
    salida = entrega / "Proyecto.prproj"

    exacto = premiere.ClipPremiere(
        bruto=bruto, proxy=proxy, fotograma=FOTOGRAMA_25P, duracion=100,
        inicio_tc=0, ancho=3840, alto=2160)
    premiere.crear_proyecto(PLANTILLA, [exacto], salida)

    raiz = leer_prproj(salida)
    relativas = {}
    for media in raiz.iter("Media"):
        ruta = media.findtext("FilePath")
        if ruta:
            relativas[ruta] = media.findtext("RelativePath")

    assert relativas[str(bruto)] == os.path.relpath(bruto, salida.parent).replace(
        "/", "\\")
    assert relativas[str(proxy)] == os.path.relpath(proxy, salida.parent).replace(
        "/", "\\")
    assert "\\" in relativas[str(proxy)]


# ------------------- Criterio 8: errores de plantilla y salida ------------- #

def test_salida_existente_no_se_pisa_y_la_plantilla_no_cambia(tmp_path):
    antes = hashlib.sha256(PLANTILLA.read_bytes()).hexdigest()
    entrega = tmp_path / "entrega"
    entrega.mkdir()
    salida = entrega / "Proyecto.prproj"
    salida.write_bytes(b"contenido anterior")

    with pytest.raises(premiere.ErrorPremiere):
        premiere.crear_proyecto(
            PLANTILLA, [clip("C0001.MP4", 100, tmp_path)], salida)

    assert salida.read_bytes() == b"contenido anterior"
    assert hashlib.sha256(PLANTILLA.read_bytes()).hexdigest() == antes


def test_plantilla_sin_carpeta_o_sin_secuencia_es_error(tmp_path):
    def sin_carpeta(raiz):
        bin_brutos = buscar_bin(raiz, premiere.CARPETA)
        bin_brutos.find("ProjectItem/Name").text = "OTRA"

    def sin_secuencia(raiz):
        buscar_secuencia(raiz, premiere.SECUENCIA).find("Name").text = "OTRA"

    entrega = tmp_path / "entrega"
    entrega.mkdir()
    for modificar, nombre in ((sin_carpeta, "BRUTOS"),
                              (sin_secuencia, "4K 00")):
        plantilla = plantilla_plana_modificada(tmp_path / nombre, modificar)
        with pytest.raises(premiere.ErrorPremiere) as info:
            premiere.crear_proyecto(
                plantilla, [clip("C0001.MP4", 100, tmp_path)],
                entrega / f"{nombre}.prproj")
        assert nombre in str(info.value)


# -------------------- Criterio 9: proyecto de un volcado ------------------- #

def test_proyecto_de_volcado_ordena_avisa_y_no_pisa(tmp_path):
    destino = tmp_path / "2026.11.29 - Copia"
    (destino / "_xml").mkdir(parents=True)
    (destino / "Proxies").mkdir()
    for nombre in ("C0001", "C0002", "C0003"):
        shutil.copy(XML_EJEMPLO, destino / "_xml" / f"{nombre}M01.XML")
    brutos = []
    for nombre in ("C0003", "C0001", "C0002", "C0009"):
        bruto = destino / f"{nombre}.MP4"
        bruto.write_bytes(b"")
        brutos.append(bruto)
    (destino / "Proxies" / "C0002_Proxy.MP4").write_bytes(b"")

    avisos = []
    salida = premiere.proyecto_de_volcado(
        destino, brutos, avisos.append, plantilla=PLANTILLA)

    assert salida == destino / "2026.11.29 - Copia.prproj"
    assert len(avisos) == 1
    assert "C0009" in avisos[0]
    raiz = leer_prproj(salida)
    assert nombres_en_items(raiz) == ["C0001.MP4", "C0002.MP4", "C0003.MP4"]
    assert any(m.findtext("FilePath") == str(
        destino / "Proxies" / "C0002_Proxy.MP4") for m in raiz.iter("Media"))

    segunda = premiere.proyecto_de_volcado(
        destino, brutos, avisos.append, plantilla=PLANTILLA)
    assert segunda == destino / "2026.11.29 - Copia (2).prproj"


def test_proyecto_de_volcado_sin_plantilla_o_sin_clips_es_error(tmp_path):
    destino = tmp_path / "destino"
    (destino / "_xml").mkdir(parents=True)
    bruto = destino / "C0001.MP4"
    bruto.write_bytes(b"")

    with pytest.raises(premiere.ErrorPremiere) as info:
        premiere.proyecto_de_volcado(
            destino, [bruto], lambda _: None,
            plantilla=tmp_path / "no_existe.prproj")
    assert str(tmp_path / "no_existe.prproj") in str(info.value)

    with pytest.raises(premiere.ErrorPremiere):
        premiere.proyecto_de_volcado(
            destino, [bruto], lambda _: None, plantilla=PLANTILLA)


def test_ruta_molde_empaquetado_busca_en_meipass(tmp_path, monkeypatch):
    monkeypatch.setattr(premiere.sys, "_MEIPASS", str(tmp_path), raising=False)
    assert premiere._ruta_molde() == tmp_path / "volcadosony" / "premiere_molde.xml"


def test_sin_meipass_el_molde_esta_junto_al_modulo(monkeypatch):
    monkeypatch.delattr(premiere.sys, "_MEIPASS", raising=False)
    assert premiere._ruta_molde() == Path(premiere.__file__).with_name("premiere_molde.xml")
    assert premiere._ruta_molde().is_file()


# ------------------- Proyecto creado en la tarjeta ------------------------- #

def test_proyecto_de_volcado_en_tarjeta_usa_xml_junto_al_bruto_y_nombre(tmp_path):
    clip_dir = tmp_path / "PRIVATE" / "M4ROOT" / "CLIP"
    (clip_dir / "Proxys").mkdir(parents=True)
    shutil.copy(XML_EJEMPLO, clip_dir / "C4525M01.XML")
    bruto = clip_dir / "C4525.MP4"
    bruto.write_bytes(b"")
    proxy = clip_dir / "Proxys" / "C4525_Proxy.MP4"
    proxy.write_bytes(b"")

    avisos = []
    salida = premiere.proyecto_de_volcado(
        clip_dir, [bruto], avisos.append, plantilla=PLANTILLA,
        carpeta_xml="", carpeta_proxies="Proxys", nombre="2026.12.23")

    assert salida == clip_dir / "2026.12.23.prproj"
    assert avisos == []
    raiz = leer_prproj(salida)
    assert nombres_en_items(raiz) == ["C4525.MP4"]
    rutas = {m.findtext("FilePath") for m in raiz.iter("Media")
             if m.findtext("FilePath")}
    assert str(bruto).replace("/", "\\") in rutas
    assert str(proxy).replace("/", "\\") in rutas

    segunda = premiere.proyecto_de_volcado(
        clip_dir, [bruto], avisos.append, plantilla=PLANTILLA,
        carpeta_xml="", carpeta_proxies="Proxys", nombre="2026.12.23")
    assert segunda == clip_dir / "2026.12.23 (2).prproj"
