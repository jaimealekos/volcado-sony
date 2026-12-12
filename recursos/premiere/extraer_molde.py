"""Extrae el molde de un clip de un proyecto de Premiere hecho a mano.

Uso: python recursos/premiere/extraer_molde.py <proyecto lleno.prproj> <nombre del clip>

Toma del proyecto los objetos que Premiere creó para ese clip (en la carpeta y
en la secuencia), sustituye identificadores y valores propios del clip por
marcas y escribe `volcadosony/premiere_molde.xml`. Se ejecuta a mano cuando
cambie la versión de Premiere; el formato está en docs/modulos/premiere.md.
"""
import gzip
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

TICKS_POR_SEGUNDO = 254016000000
SALIDA = Path(__file__).resolve().parents[2] / "volcadosony" / "premiere_molde.xml"
REFS = ("ObjectRef", "ObjectURef")
# Hashes y cachés que Premiere recalcula: no se copian.
QUITAR = {"ModificationState", "ContentAndMetadataState", "LastMetadataState",
          "LastContentState", "ConformedAudioPath", "PeakFilePath"}
GUIDS = {"ClipID", "FileKey", "ID"}


def cargar(ruta: Path) -> ET.Element:
    datos = ruta.read_bytes()
    if datos[:2] == b"\x1f\x8b":
        datos = gzip.decompress(datos)
    return ET.fromstring(datos)


def clave(e: ET.Element) -> str | None:
    return e.get("ObjectID") or e.get("ObjectUID")


def referencias(e: ET.Element):
    for x in e.iter():
        for a in REFS:
            if x.get(a):
                yield x.get(a)


def cierre(inicio: list[str], por_clave: dict, parar: set[str]) -> list[str]:
    """Claves alcanzables desde `inicio` sin entrar en `parar`, en orden de visita."""
    vistos: list[str] = []
    pendientes = list(inicio)
    while pendientes:
        k = pendientes.pop(0)
        if k in vistos or k in parar or k not in por_clave:
            continue
        vistos.append(k)
        pendientes.extend(referencias(por_clave[k]))
    return vistos


def valores_del_clip(nombre: str, bruto: ET.Element, por_clave: dict) -> dict[str, str]:
    """Valores propios del clip (duración, timecode, cadencia, tamaño) y su marca."""
    video = por_clave[bruto.find("VideoStream").get("ObjectRef")]
    duracion = video.findtext("Duration")
    inicio = bruto.findtext("Start")
    return {
        duracion: "{DURACION}",
        inicio: "{INICIO_TC}",
        str(int(inicio) + int(duracion)): "{FIN_TC}",
        video.findtext("FrameRate"): "{FOTOGRAMA}",
        video.findtext("FrameRect"): "{RECT}",
        nombre: "{NOMBRE}",
    }


def marcar_valores(molde: ET.Element, valores: dict[str, str]) -> None:
    for x in molde.iter():
        for hijo in x:
            if x.tag == "TrackItem" and hijo.tag in ("Start", "End"):
                hijo.text = "{INICIO_SEC}" if hijo.tag == "Start" else "{FIN_SEC}"
            elif hijo.text in valores and len(hijo) == 0:
                hijo.text = valores[hijo.text]


def main(proyecto: Path, nombre: str) -> None:
    raiz = cargar(proyecto)
    por_clave = {clave(c): c for c in raiz if clave(c)}
    item = next(c for c in raiz if c.tag == "ClipProjectItem"
                and c.findtext("ProjectItem/Name") == nombre)
    maestro = item.find("MasterClip").get("ObjectURef")
    contenedores = {clave(c) for c in raiz
                    if c.tag in ("BinProjectItem", "RootProjectItem", "Project", "Sequence")}
    proyecto_claves = cierre([clave(item)], por_clave, contenedores)
    subclips = [clave(c) for c in raiz if c.tag == "SubClip"
                and c.find("MasterClip").get("ObjectURef") == maestro]
    pistas = [clave(c) for c in raiz if c.tag.endswith("ClipTrackItem")
              and c.find("ClipTrackItem/SubClip").get("ObjectRef") in subclips]
    link = next(clave(c) for c in raiz if c.tag == "Link"
                and {t.get("ObjectRef") for t in c.iter("TrackItem")} == set(pistas))
    secuencia_claves = cierre([link], por_clave, contenedores | set(proyecto_claves))

    marcas: dict[str, str] = {}
    for n, k in enumerate(proyecto_claves + secuencia_claves):
        marcas[k] = f"@{n}"
    bruto = next(por_clave[k] for k in proyecto_claves
                 if por_clave[k].tag == "Media" and por_clave[k].findtext("IsProxy") != "true")
    valores = valores_del_clip(nombre, bruto, por_clave)

    molde = ET.Element("Molde", {"Origen": proyecto.name, "Clip": nombre})
    for seccion, claves in (("Proyecto", proyecto_claves), ("Secuencia", secuencia_claves)):
        nodo = ET.SubElement(molde, seccion)
        for k in claves:
            e = por_clave[k]
            for a in ("ObjectID", "ObjectUID"):
                if e.get(a):
                    e.set(a, marcas[k])
            for x in e.iter():
                for a in REFS:
                    if x.get(a):
                        if x.get(a) not in marcas:
                            sys.exit(f"Referencia externa sin resolver en {e.tag}: {x.get(a)}")
                        x.set(a, marcas[x.get(a)])
                for hijo in list(x):
                    if hijo.tag in QUITAR:
                        x.remove(hijo)
                    elif hijo.tag in GUIDS and len(hijo) == 0:
                        hijo.text = "{GUID}"
            if e.tag == "Media":
                proxy = e.findtext("IsProxy") == "true"
                e.set("Papel", "proxy" if proxy else "bruto")
                sufijo = "PROXY" if proxy else "BRUTO"
                for etiqueta, marca in (("FilePath", "RUTA"), ("ActualMediaFilePath", "RUTA"),
                                        ("RelativePath", "RUTA_REL"), ("Title", "TITULO")):
                    if e.find(etiqueta) is not None:
                        e.find(etiqueta).text = "{" + marca + "_" + sufijo + "}"
                e.find("Start").text = "{INICIO_TC}"
            nodo.append(e)
    marcar_valores(molde, valores)
    ET.indent(molde, space="\t")
    SALIDA.write_bytes(ET.tostring(molde, encoding="utf-8", xml_declaration=True))
    print(f"Molde escrito en {SALIDA} ({len(proyecto_claves)} + {len(secuencia_claves)} objetos)")


if __name__ == "__main__":
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    main(Path(sys.argv[1]), sys.argv[2])
