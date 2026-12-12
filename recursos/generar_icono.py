# -*- coding: utf-8 -*-
"""Genera recursos/VolcadoSony.ico y recursos/icono-256.png desde los SVG.

Sin dependencias nuevas: una ventana oculta de pywebview dibuja cada tamaño en
un <canvas> a partir del SVG (vectorial, nítido en cada tamaño) y devuelve los
PNG en base64; aquí se arma el .ico con entradas PNG.

Hasta 32 px se usa `icono-pequeno.svg` (trazos gruesos, sin detalles finos);
desde 40 px, `icono.svg`.

Uso: python recursos/generar_icono.py
"""

import base64
import struct
import sys
import threading
import time
from pathlib import Path

import webview

AQUI = Path(__file__).resolve().parent
TAMANOS = [16, 20, 24, 32, 40, 48, 64, 96, 128, 256]
PEQUENO_HASTA = 32
ESPERA_S = 20

JS = """
(() => {
  window.__icono = null;
  const cargar = (src) => new Promise((ok, mal) => {
    const img = new Image(); img.onload = () => ok(img);
    img.onerror = () => mal(new Error("no carga " + src.slice(0, 40))); img.src = src;
  });
  (async () => {
    const grande = await cargar(%(grande)r), pequeno = await cargar(%(pequeno)r);
    const salida = [];
    for (const t of %(tamanos)s) {
      const c = document.createElement("canvas"); c.width = c.height = t;
      const g = c.getContext("2d"); g.imageSmoothingQuality = "high";
      g.drawImage(t <= %(pequeno_hasta)d ? pequeno : grande, 0, 0, t, t);
      salida.push(c.toDataURL("image/png").split(",")[1]);
    }
    window.__icono = salida;
  })().catch((e) => { window.__icono = "FALLO: " + e.message; });
})();
"""


def svg_datos(nombre: str) -> str:
    return ("data:image/svg+xml;base64,"
            + base64.b64encode((AQUI / nombre).read_bytes()).decode("ascii"))


def armar_ico(pngs: list[bytes]) -> bytes:
    """ICO con una entrada PNG de 32 bits por tamaño."""
    cabecera = struct.pack("<HHH", 0, 1, len(pngs))
    entradas, cuerpo = b"", b""
    posicion = 6 + 16 * len(pngs)
    for tamano, png in zip(TAMANOS, pngs):
        lado = tamano % 256  # 0 significa 256
        entradas += struct.pack("<BBBBHHII", lado, lado, 0, 0, 1, 32,
                                len(png), posicion)
        cuerpo += png
        posicion += len(png)
    return cabecera + entradas + cuerpo


def main() -> int:
    resultado: dict = {}
    ventana = webview.create_window("icono", html="<!doctype html><body></body>",
                                    hidden=True)

    def trabajar() -> None:
        try:
            ventana.evaluate_js(JS % {
                "grande": svg_datos("icono.svg"),
                "pequeno": svg_datos("icono-pequeno.svg"),
                "tamanos": TAMANOS,
                "pequeno_hasta": PEQUENO_HASTA,
            })
            fin = time.monotonic() + ESPERA_S
            while time.monotonic() < fin:
                valor = ventana.evaluate_js("window.__icono")
                if valor:
                    resultado["valor"] = valor
                    break
                time.sleep(0.1)
        finally:
            ventana.destroy()

    webview.start(trabajar)
    valor = resultado.get("valor")
    if not isinstance(valor, list):
        print(f"No se pudo dibujar el icono: {valor or 'tiempo agotado'}",
              file=sys.stderr)
        return 1
    pngs = [base64.b64decode(v) for v in valor]
    (AQUI / "VolcadoSony.ico").write_bytes(armar_ico(pngs))
    (AQUI / "icono-256.png").write_bytes(pngs[-1])
    print("Generados recursos/VolcadoSony.ico y recursos/icono-256.png")
    return 0


if __name__ == "__main__":
    sys.exit(main())
