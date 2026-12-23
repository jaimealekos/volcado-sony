# -*- coding: utf-8 -*-
r"""
Proyecto de Premiere Pro (2024.3) para un volcado: clona un molde de clip y lo
coloca en la carpeta `BRUTOS` y en la secuencia `4K 00` del proyecto del usuario.

Sin interfaz: recibe rutas y una función de aviso. El formato `.prproj` no está
documentado por Adobe; todo lo que hace aquí está deducido en
`docs/investigacion-prproj.md` y en `premiere_molde.xml`.
"""

import copy
import gzip
import os
import re
import sys
import tempfile
import uuid
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

# ----------------------------- Configuración ------------------------------ #

PLANTILLA_NOMBRE = "plantilla_premiere.txt"
PLANTILLA_POR_DEFECTO = Path.home() / "Videos" / "plantilla_premiere.prproj"
CARPETA = "BRUTOS"          # BinProjectItem donde entran los clips
SECUENCIA = "4K 00"         # Sequence donde se colocan
TICKS_POR_SEGUNDO = 254016000000
CANALES_AUDIO = 2           # únicos admitidos (el molde es estéreo)


def _base_configuracion() -> Path:
    """Carpeta donde buscar la configuración: la del exe o la del repositorio."""
    if getattr(sys, "_MEIPASS", None):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent


def _plantilla_configurada() -> Path:
    """Plantilla de Premiere: entorno, `plantilla_premiere.txt` o ruta genérica.

    `VOLCADO_PLANTILLA_PREMIERE` manda; si no, se lee una línea de
    `plantilla_premiere.txt` junto al ejecutable; si no existe, se usa
    `PLANTILLA_POR_DEFECTO` (el usuario puede crear ese fichero o la variable)."""
    desde_entorno = os.environ.get("VOLCADO_PLANTILLA_PREMIERE", "").strip()
    if desde_entorno:
        return Path(desde_entorno)
    fichero = _base_configuracion() / PLANTILLA_NOMBRE
    try:
        ruta = fichero.read_text(encoding="utf-8").strip()
    except OSError:
        return PLANTILLA_POR_DEFECTO
    return Path(ruta) if ruta else PLANTILLA_POR_DEFECTO


PLANTILLA = _plantilla_configurada()


def _ruta_molde() -> Path:
    """`premiere_molde.xml`: en `sys._MEIPASS` dentro del exe, junto al módulo si no."""
    congelado = getattr(sys, "_MEIPASS", None)
    if congelado:
        return Path(congelado) / "volcadosony" / "premiere_molde.xml"
    return Path(__file__).with_name("premiere_molde.xml")


RUTA_MOLDE = _ruta_molde()

MARCA = re.compile(r"\{([A-Z_]+)\}")
RE_FPS = re.compile(r"^(\d+)(?:\.(\d+))?p?$", re.IGNORECASE)
RE_TIMECODE = re.compile(r"^(\d{2})(\d{2})(\d{2})(\d{2})$")


class ErrorPremiere(Exception):
    """Fallo al leer un clip de Sony o al crear el proyecto de Premiere."""


@dataclass(frozen=True)
class ClipPremiere:
    bruto: Path              # ruta absoluta del MP4 en el destino
    proxy: Path | None       # destino/Proxies/<stem>_Proxy.MP4 si existe
    fotograma: int           # ticks por fotograma
    duracion: int            # ticks (fotogramas × fotograma)
    inicio_tc: int           # ticks del timecode inicial
    ancho: int
    alto: int


# ------------------------------- XML de Sony ------------------------------ #

def _local(etiqueta: str) -> str:
    return etiqueta.rsplit("}", 1)[-1]


def _primero(raiz: ET.Element, nombre: str) -> ET.Element | None:
    for elemento in raiz.iter():
        if _local(elemento.tag) == nombre:
            return elemento
    return None


def _dato(elemento: ET.Element | None, nombre: str, atributo: str, xml: Path) -> str:
    valor = (elemento.get(atributo) or "").strip() if elemento is not None else ""
    if valor == "":
        raise ErrorPremiere(
            f"{xml.name}: falta el dato {nombre}/@{atributo} en el XML de Sony")
    return valor


def _cadencia(texto: str, xml: Path) -> tuple[int, int]:
    """(ticks por fotograma, fps entero) de `formatFps`, p. ej. `"29.97p"`."""
    coincidencia = RE_FPS.match(texto.strip())
    if not coincidencia:
        raise ErrorPremiere(
            f"{xml.name}: no se entiende la cadencia {texto!r} del XML de Sony")
    entero = int(coincidencia.group(1))
    fraccion = coincidencia.group(2)
    if entero <= 0:
        raise ErrorPremiere(
            f"{xml.name}: la cadencia {texto!r} del XML de Sony no es válida")
    if fraccion is None or int(fraccion) == 0:
        return TICKS_POR_SEGUNDO // entero, entero
    fps_entero = entero + 1          # redondeo hacia arriba: 29.97 → 30
    fotograma = TICKS_POR_SEGUNDO * 1001 // (fps_entero * 1000)
    return fotograma, fps_entero


def leer_clip(bruto: Path, xml: Path, proxy: Path | None) -> ClipPremiere:
    """Datos del clip a partir del XML de Sony que graba la cámara."""
    xml = Path(xml)
    try:
        datos = xml.read_bytes()
    except OSError as e:
        raise ErrorPremiere(f"{xml.name}: no se pudo leer el XML de Sony: {e}") from e
    try:
        raiz = ET.fromstring(datos)
    except ET.ParseError as e:
        raise ErrorPremiere(f"{xml.name}: no se pudo leer el XML de Sony: {e}") from e

    video_frame = _primero(raiz, "VideoFrame")
    if video_frame is None or not video_frame.get("formatFps"):
        raise ErrorPremiere(
            f"{xml.name}: falta el dato VideoFrame/formatFps en el XML de Sony")
    fotograma, fps_entero = _cadencia(video_frame.get("formatFps"), xml)

    duracion = _primero(raiz, "Duration")
    try:
        fotogramas = int(_dato(duracion, "Duration", "value", xml))
    except ValueError as e:
        raise ErrorPremiere(
            f"{xml.name}: el dato Duration del XML de Sony no es un número") from e

    layout = _primero(raiz, "VideoLayout")
    if layout is None or not layout.get("pixel") or not layout.get("numOfVerticalLine"):
        raise ErrorPremiere(
            f"{xml.name}: falta el dato VideoLayout del XML de Sony")
    try:
        ancho = int(layout.get("pixel"))
        alto = int(layout.get("numOfVerticalLine"))
    except ValueError as e:
        raise ErrorPremiere(
            f"{xml.name}: el tamaño de la imagen del XML de Sony no es válido") from e

    audio = _primero(raiz, "AudioFormat")
    if audio is None or not audio.get("numOfChannel"):
        raise ErrorPremiere(
            f"{xml.name}: falta el dato AudioFormat/numOfChannel en el XML de Sony")
    try:
        canales = int(audio.get("numOfChannel"))
    except ValueError as e:
        raise ErrorPremiere(
            f"{xml.name}: el número de canales del XML de Sony no es válido") from e
    if canales != CANALES_AUDIO:
        raise ErrorPremiere(
            f"{xml.name}: el XML de Sony tiene {canales} canales de audio; "
            f"Premiere solo admite {CANALES_AUDIO}")

    tabla = _primero(raiz, "LtcChangeTable")
    ltc = None
    if tabla is not None:
        for cambio in tabla.iter():
            if _local(cambio.tag) == "LtcChange" and cambio.get("frameCount") == "0":
                ltc = cambio.get("value")
                break
    if not ltc:
        raise ErrorPremiere(
            f"{xml.name}: falta el dato LtcChangeTable del XML de Sony")
    timecode = RE_TIMECODE.match(ltc.strip())
    if not timecode:
        raise ErrorPremiere(
            f"{xml.name}: el timecode inicial {ltc!r} del XML de Sony no es válido")
    fotograma_ff, segundo, minuto, hora = (int(g) for g in timecode.groups())
    inicio_tc = (((hora * 60 + minuto) * 60 + segundo) * fps_entero * fotograma
                 + fotograma_ff * fotograma)

    return ClipPremiere(
        bruto=Path(bruto), proxy=Path(proxy) if proxy is not None else None,
        fotograma=fotograma, duracion=fotogramas * fotograma,
        inicio_tc=inicio_tc, ancho=ancho, alto=alto)


# ------------------------------- Plantilla -------------------------------- #

def _leer_plantilla(plantilla: Path) -> ET.Element:
    try:
        datos = plantilla.read_bytes()
    except OSError as e:
        raise ErrorPremiere(
            f"{plantilla}: no se pudo leer la plantilla de Premiere: {e}") from e
    if datos[:2] == b"\x1f\x8b":
        try:
            datos = gzip.decompress(datos)
        except OSError as e:
            raise ErrorPremiere(
                f"{plantilla}: la plantilla de Premiere está corrupta: {e}") from e
    try:
        raiz = ET.fromstring(datos)
    except ET.ParseError as e:
        raise ErrorPremiere(
            f"{plantilla}: no se pudo leer la plantilla de Premiere: {e}") from e
    if raiz.tag != "PremiereData":
        raise ErrorPremiere(
            f"{plantilla}: la plantilla no es un proyecto de Premiere "
            "(falta PremiereData)")
    return raiz


def _resolver(raiz: ET.Element, referencia: str) -> ET.Element:
    for elemento in raiz:
        if (elemento.get("ObjectID") == referencia
                or elemento.get("ObjectUID") == referencia):
            return elemento
    raise ErrorPremiere(
        f"La plantilla de Premiere tiene una referencia rota: {referencia}")


def _buscar_bin(raiz: ET.Element) -> ET.Element:
    for elemento in raiz.findall("BinProjectItem"):
        if elemento.findtext("ProjectItem/Name") == CARPETA:
            return elemento
    raise ErrorPremiere(
        f"La plantilla de Premiere no tiene la carpeta {CARPETA}")


def _buscar_secuencia(raiz: ET.Element) -> ET.Element:
    for elemento in raiz.findall("Sequence"):
        if elemento.findtext("Name") == SECUENCIA:
            return elemento
    raise ErrorPremiere(
        f"La plantilla de Premiere no tiene la secuencia {SECUENCIA}")


def _grupo(raiz: ET.Element, secuencia: ET.Element, indice: int) -> ET.Element:
    grupos = secuencia.findall("TrackGroups/TrackGroup")
    if len(grupos) <= indice:
        raise ErrorPremiere(
            f"La secuencia {SECUENCIA} no tiene el grupo de pistas {indice}")
    second = grupos[indice].find("Second")
    referencia = second.get("ObjectRef") if second is not None else None
    if not referencia:
        raise ErrorPremiere(
            f"La secuencia {SECUENCIA} no tiene el grupo de pistas {indice}")
    return _resolver(raiz, referencia)


def _pista(raiz: ET.Element, grupo: ET.Element) -> ET.Element:
    contenedor = grupo.find("TrackGroup")
    if contenedor is None:
        contenedor = grupo
    tracks = contenedor.find("Tracks")
    pista = tracks.find('Track[@Index="0"]') if tracks is not None else None
    referencia = (pista.get("ObjectURef") or pista.get("ObjectRef")
                  if pista is not None else None)
    if not referencia:
        raise ErrorPremiere(
            f"La secuencia {SECUENCIA} no tiene la pista 1")
    return _resolver(raiz, referencia)


def _siguiente_object_id(raiz: ET.Element) -> int:
    numeros = [int(e.get("ObjectID")) for e in raiz.iter()
               if e.get("ObjectID") and e.get("ObjectID").isdigit()]
    return max(numeros, default=0) + 1


def _inicio_secuencia(raiz: ET.Element, v1: ET.Element) -> int:
    contenedor = v1.find("ClipTrack/ClipItems/TrackItems")
    if contenedor is None:
        return 0
    final = 0
    for item in contenedor.findall("TrackItem"):
        referencia = item.get("ObjectRef")
        if not referencia:
            continue
        texto = _resolver(raiz, referencia).findtext(".//End")
        if texto:
            final = max(final, int(texto))
    return final


# ------------------------------ Molde y clones ---------------------------- #

def _leer_molde() -> ET.Element:
    try:
        datos = RUTA_MOLDE.read_bytes()
    except OSError as e:
        raise ErrorPremiere(
            f"No se pudo leer el molde de Premiere {RUTA_MOLDE}: {e}") from e
    try:
        return ET.fromstring(datos)
    except ET.ParseError as e:
        raise ErrorPremiere(
            f"El molde de Premiere {RUTA_MOLDE} no es XML válido: {e}") from e


def _clonar_seccion(molde: ET.Element, etiqueta: str) -> list[ET.Element]:
    seccion = molde.find(etiqueta)
    if seccion is None:
        raise ErrorPremiere(
            f"El molde de Premiere no tiene la sección {etiqueta}")
    return [copy.deepcopy(hijo) for hijo in seccion]


def _quitar_proxy(objetos: list[ET.Element]) -> None:
    """Fuera el Media proxy, sus streams, el ProxyMedia y los AudioProxy."""
    tokens = set()
    quitar = []
    for elemento in objetos:
        if elemento.tag == "Media" and elemento.get("Papel") == "proxy":
            quitar.append(elemento)
            for hijo in elemento:
                if hijo.tag in ("VideoStream", "AudioStream") and hijo.get("ObjectRef"):
                    tokens.add(hijo.get("ObjectRef"))
    for elemento in objetos:
        if elemento.get("ObjectID") in tokens:
            quitar.append(elemento)
        if elemento.tag == "AudioProxy":
            quitar.append(elemento)
    for elemento in objetos:
        for contenido in elemento.iter("Content"):
            for hijo in list(contenido):
                if hijo.tag in ("ProxyMedia", "AudioProxies"):
                    contenido.remove(hijo)
    for elemento in quitar:
        if elemento in objetos:
            objetos.remove(elemento)


def _elementos(objetos: list[ET.Element]) -> list[ET.Element]:
    return [elemento for objeto in objetos for elemento in objeto.iter()]


def _quitar_papel(objetos: list[ET.Element]) -> None:
    for elemento in _elementos(objetos):
        if elemento.tag == "Media":
            elemento.attrib.pop("Papel", None)


def _asignar_ids(objetos: list[ET.Element], siguiente: int) -> int:
    """Da ObjectID numérico nuevo y ObjectUID uuid4 a los clones y sus referencias."""
    mapa: dict[str, str] = {}
    elementos = _elementos(objetos)
    for elemento in elementos:
        referencia = elemento.get("ObjectID")
        if referencia is not None:
            mapa[referencia] = str(siguiente)
            elemento.set("ObjectID", str(siguiente))
            siguiente += 1
    for elemento in elementos:
        referencia = elemento.get("ObjectUID")
        if referencia is not None:
            nuevo = str(uuid.uuid4())
            mapa[referencia] = nuevo
            elemento.set("ObjectUID", nuevo)
    for elemento in elementos:
        for atributo, valor in list(elemento.attrib.items()):
            if valor in mapa:
                elemento.set(atributo, mapa[valor])
    return siguiente


def _ruta_absoluta(ruta: Path) -> str:
    return str(ruta).replace("/", "\\")


def _ruta_relativa(ruta: Path, base: Path) -> str:
    return os.path.relpath(ruta, base).replace("/", "\\")


def _datos_del_clip(clip: ClipPremiere, salida: Path, inicio: int) -> dict[str, str]:
    return {
        "NOMBRE": clip.bruto.name,
        "RUTA_BRUTO": _ruta_absoluta(clip.bruto),
        "RUTA_PROXY": _ruta_absoluta(clip.proxy) if clip.proxy else "",
        "RUTA_REL_BRUTO": _ruta_relativa(clip.bruto, salida.parent),
        "RUTA_REL_PROXY": (_ruta_relativa(clip.proxy, salida.parent)
                           if clip.proxy else ""),
        "TITULO_BRUTO": clip.bruto.name,
        "TITULO_PROXY": clip.proxy.name if clip.proxy else "",
        "DURACION": str(clip.duracion),
        "FOTOGRAMA": str(clip.fotograma),
        "INICIO_TC": str(clip.inicio_tc),
        "FIN_TC": str(clip.inicio_tc + clip.duracion),
        "RECT": f"0,0,{clip.ancho},{clip.alto}",
        "INICIO_SEC": str(inicio),
        "FIN_SEC": str(inicio + clip.duracion),
    }


def _sustituir_texto(texto: str, datos: dict[str, str]) -> str:
    def reemplazo(coincidencia: re.Match) -> str:
        clave = coincidencia.group(1)
        if clave == "GUID":
            return str(uuid.uuid4())
        if clave in datos:
            return datos[clave]
        raise ErrorPremiere(
            f"El molde de Premiere usa una marca desconocida: {{{clave}}}")

    return MARCA.sub(reemplazo, texto)


def _sustituir_marcas(objetos: list[ET.Element], datos: dict[str, str]) -> None:
    for elemento in _elementos(objetos):
        if elemento.text:
            elemento.text = _sustituir_texto(elemento.text, datos)
        if elemento.tail:
            elemento.tail = _sustituir_texto(elemento.tail, datos)


# ------------------------------- Enlaces ---------------------------------- #

def _siguiente_indice(contenedor: ET.Element) -> int:
    indices = [int(e.get("Index")) for e in contenedor
               if e.get("Index") and e.get("Index").isdigit()]
    return max(indices) + 1 if indices else len(list(contenedor))


def _anadir_item(bin_brutos: ET.Element, uid: str) -> None:
    contenedor = bin_brutos.find("ProjectItemContainer")
    if contenedor is None:
        contenedor = ET.SubElement(bin_brutos, "ProjectItemContainer",
                                   {"Version": "1"})
    items = contenedor.find("Items")
    if items is None:
        items = ET.SubElement(contenedor, "Items", {"Version": "1"})
    ET.SubElement(items, "Item", {"Index": str(_siguiente_indice(items)),
                                  "ObjectURef": uid})


def _anadir_link(secuencia: ET.Element, referencia: str) -> None:
    contenedor = secuencia.find("PersistentGroupContainer/LinkContainer")
    if contenedor is None:
        raise ErrorPremiere(
            f"La secuencia {SECUENCIA} no tiene LinkContainer")
    links = contenedor.find("Links")
    if links is None:
        links = ET.SubElement(contenedor, "Links", {"Version": "1"})
    ET.SubElement(links, "Link", {"Index": str(_siguiente_indice(links)),
                                  "ObjectRef": referencia})


def _anadir_track_item(pista: ET.Element, referencia: str) -> None:
    clip_items = pista.find("ClipTrack/ClipItems")
    if clip_items is None:
        raise ErrorPremiere("La pista de la secuencia no tiene ClipItems")
    items = clip_items.find("TrackItems")
    if items is None:
        items = ET.Element("TrackItems", {"Version": "1"})
        clip_items.insert(0, items)
    ET.SubElement(items, "TrackItem",
                  {"Index": str(_siguiente_indice(items)),
                   "ObjectRef": referencia})


# ------------------------------- Escritura -------------------------------- #

def _escribir(raiz: ET.Element, salida: Path) -> None:
    datos = ET.tostring(raiz, encoding="utf-8", xml_declaration=True)
    comprimido = gzip.compress(datos)
    temporal = None
    try:
        descriptor, temporal = tempfile.mkstemp(
            dir=salida.parent, prefix=salida.name + ".", suffix=".tmp")
        with os.fdopen(descriptor, "wb") as fichero:
            fichero.write(comprimido)
        os.replace(temporal, salida)
        temporal = None
    except OSError as e:
        raise ErrorPremiere(
            f"{salida}: no se pudo escribir el proyecto de Premiere: {e}") from e
    finally:
        if temporal is not None and os.path.exists(temporal):
            os.unlink(temporal)


# ------------------------------- Público ---------------------------------- #

def crear_proyecto(plantilla: Path, clips: list[ClipPremiere],
                   salida: Path) -> Path:
    """Crea `salida` a partir de `plantilla` con `clips` en BRUTOS y en 4K 00."""
    if not clips:
        raise ErrorPremiere("No hay clips para el proyecto de Premiere")
    plantilla = Path(plantilla)
    salida = Path(salida)
    if salida.exists():
        raise ErrorPremiere(
            f"{salida}: ya existe; no se sobrescribe el proyecto de Premiere")

    raiz = _leer_plantilla(plantilla)
    bin_brutos = _buscar_bin(raiz)
    secuencia = _buscar_secuencia(raiz)
    v1 = _pista(raiz, _grupo(raiz, secuencia, 0))
    a1 = _pista(raiz, _grupo(raiz, secuencia, 1))
    inicio = _inicio_secuencia(raiz, v1)
    siguiente_id = _siguiente_object_id(raiz)
    molde = _leer_molde()

    for clip_actual in clips:
        proyecto = _clonar_seccion(molde, "Proyecto")
        secuencia_clip = _clonar_seccion(molde, "Secuencia")
        if clip_actual.proxy is None:
            _quitar_proxy(proyecto)
        objetos = proyecto + secuencia_clip
        _quitar_papel(objetos)
        siguiente_id = _asignar_ids(objetos, siguiente_id)
        datos = _datos_del_clip(clip_actual, salida, inicio)
        _sustituir_marcas(objetos, datos)
        for elemento in objetos:
            raiz.append(elemento)

        clip_item = next(e for e in proyecto if e.tag == "ClipProjectItem")
        _anadir_item(bin_brutos, clip_item.get("ObjectUID"))
        enlace = next(e for e in secuencia_clip if e.tag == "Link")
        _anadir_link(secuencia, enlace.get("ObjectID"))
        video_item = next(e for e in secuencia_clip
                          if e.tag == "VideoClipTrackItem")
        _anadir_track_item(v1, video_item.get("ObjectID"))
        audio_item = next(e for e in secuencia_clip
                          if e.tag == "AudioClipTrackItem")
        _anadir_track_item(a1, audio_item.get("ObjectID"))
        inicio += clip_actual.duracion

    _escribir(raiz, salida)
    return salida


def _salida_libre(destino: Path, nombre: str | None = None) -> Path:
    base = destino.name if nombre is None else nombre
    salida = destino / f"{base}.prproj"
    if not salida.exists():
        return salida
    numero = 2
    while True:
        salida = destino / f"{base} ({numero}).prproj"
        if not salida.exists():
            return salida
        numero += 1


def proyecto_de_volcado(destino: Path, brutos: list[Path],
                        avisar: Callable[[str], None],
                        plantilla: Path | None = None, *,
                        carpeta_xml: str = "_xml",
                        carpeta_proxies: str = "Proxies",
                        nombre: str | None = None) -> Path:
    """Proyecto de Premiere con los brutos de un volcado ya copiados en `destino`.

    `plantilla=None` usa `PLANTILLA` en el momento de la llamada;
    `carpeta_xml=""` busca los XML junto a los brutos; `nombre` (sin extensión)
    sustituye a `destino.name` como nombre del `.prproj`."""
    destino = Path(destino)
    plantilla = PLANTILLA if plantilla is None else Path(plantilla)
    if not plantilla.is_file():
        raise ErrorPremiere(
            f"No existe la plantilla de Premiere: {plantilla}")

    clips = []
    for bruto in sorted((Path(b) for b in brutos), key=lambda p: p.name.lower()):
        carpeta_xml_actual = destino / carpeta_xml if carpeta_xml else bruto.parent
        xml = carpeta_xml_actual / f"{bruto.stem}M01.XML"
        proxy = destino / carpeta_proxies / f"{bruto.stem}_Proxy.MP4"
        try:
            clips.append(leer_clip(bruto, xml, proxy if proxy.is_file() else None))
        except ErrorPremiere as e:
            avisar(str(e))

    if not clips:
        raise ErrorPremiere(
            "No hay ningún bruto válido para el proyecto de Premiere")

    salida = _salida_libre(destino, nombre)
    return crear_proyecto(plantilla, clips, salida)
