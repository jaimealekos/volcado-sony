# Arquitectura — VolcadoSony 2

VolcadoSony vuelca brutos, XML y proxies de una tarjeta Sony (XAVC S/HS, estructura
`PRIVATE/M4ROOT`) a una carpeta del disco. Desde la versión 2 es una aplicación
gráfica de una sola ventana con estética de consola; el modo consola desaparece.

## Tecnología

- Ventana: pywebview 6.2.1 (WebView2 en Windows, WKWebView en macOS). La vista es
  HTML/CSS/JS sin dependencias, con la fuente Iosevka (OFL) empaquetada, igual que
  otro proyecto del autor. Portable a macOS sin tocar la vista: lo específico de cada sistema vive
  en dos funciones de `nucleo` (detección de tarjetas y Escritorio).
- Empaquetado: PyInstaller (`VolcadoSony.spec`, `console=False`), un único .exe.
- Icono: `recursos/icono.svg` (48 px en adelante) e `icono-pequeno.svg` (hasta
  32 px). `python recursos/generar_icono.py` los dibuja con una ventana oculta de
  pywebview y escribe `recursos/VolcadoSony.ico` (16–256 px) e `icono-256.png`.
  El .ico va al .exe (`icon=` del spec) y a la ventana (`webview.start(icon=)`).

## Módulos

| Módulo | Fichero | Responsabilidad | Nivel |
|---|---|---|---|
| nucleo | `volcadosony/nucleo.py` | Lógica sin interfaz: detectar tarjetas, escanear clips, agrupar jornadas, comprobar espacio, copiar con progreso, escribir el registro. Comunica avisos y progreso por funciones de retorno. | normal |
| gui | `volcadosony/gui.py` + `volcadosony/ui/` | Ventana pywebview, clase `Api` expuesta a JS, hilo de volcado, entrega de eventos a la vista; vista HTML/CSS/JS. | normal |
| proxies | `volcadosony/proxies.py` | Mide brutos y crea proxies con ffmpeg (imageio-ffmpeg empaquetado) en el formato de los de la cámara; pausa suspendiendo el proceso. Contrato: `docs/modulos/proxies.md`. | normal |
| premiere | `volcadosony/premiere.py` + `premiere_molde.xml` | Crea `<destino>/<nombre>.prproj` desde la plantilla de Premiere 2024.3: brutos en la carpeta `BRUTOS` con su proxy y en fila en la secuencia `4K 00`, editando el XML del proyecto con un molde de clip. Por defecto se genera solo al terminar el volcado (opción marcada); si se desmarca, queda el botón «Crear proyecto de Premiere y abrirlo». Contrato: `docs/modulos/premiere.md`. | normal |
| entrada | `volcado_sony.py` | Lee el argumento opcional (ruta de la tarjeta) y llama a `gui.run`. | trivial |

Dependencias: `entrada → gui → nucleo → proxies` (gui también usa `proxies.ffmpeg_ruta`) y `gui → premiere` (sin dependencias propias). `nucleo` no importa nada de interfaz.

## Flujo (todo en la misma ventana, de arriba abajo)

1. Tarjeta: al abrir se busca sola (o se usa la ruta del argumento). Una: se usa.
   Varias: el usuario elige una. Ninguna: campo para escribir la unidad y botón
   para buscar de nuevo. Al final de la línea de estado, la tuerca de opciones
   abre un panel modal sobre la ventana (la bloquea hasta Guardar o Descartar)
   con «Generar proyecto de Premiere al terminar» (marcada por defecto) y la
   versión de Premiere (solo 2024 por ahora).
2. Resumen: tarjeta, brutos (clips y tamaño), proxies, proxies huérfanos, jornadas.
3. Jornadas: una línea por jornada con casilla, todas marcadas al empezar.
   «Elegir clips» despliega bajo la jornada un anexo (uno abierto cada vez)
   con la rejilla de miniaturas de sus clips para volcar solo parte; la casilla
   de la jornada pasa a `[-]`. Las miniaturas se piden al abrirlo
   (`Api.miniaturas_jornada`); la elección viaja a `preparar`/`volcar` como
   `{"indice": [posiciones]}`.
4. Destino: nombre de carpeta (obligatorio) y ruta base (por defecto el Escritorio,
   botón Examinar con diálogo nativo). Se indica si la carpeta ya existe.
   Con «Trabajar desde la tarjeta» no se copia nada al disco: los proxies de una
   sola jornada van a `CLIP/Proxys/` y el proyecto de Premiere, si está
   activado, a `CLIP/`. Contrato: `docs/modulos/tarjeta.md`.
5. Volcado: tres barras (fichero, lote, total) con porcentaje, bytes, velocidad,
   tiempo y ETA; errores en rojo debajo.
6. Resultado: mismo resumen que la versión de consola y registro `volcado_*.txt`
   en el destino. Con la opción marcada, el proyecto de Premiere se crea solo y
   el resultado lo indica (sin abrirlo); desmarcada, aparece el botón manual que
   lo crea y lo abre. Botones Salir y Reiniciar (también tras detener): Reiniciar
   llama a `Api.reiniciar` (deja la sesión limpia; rechaza si hay volcado en
   curso) y recarga la página, que vuelve a buscar la tarjeta.

Orden de copia por clip: bruto → XML (`_xml/`) → proxy (`Proxies/`, `S03`→`_Proxy`),
dentro de su lote de jornada, en orden cronológico. Clip sin proxy en la tarjeta: al pulsar Volcar se listan y se ofrece crearlos; si se acepta, el proxy se crea tras el XML (`Proxies/<stem>_Proxy.MP4`, 1280×720, misma cadencia que el bruto).

## Pruebas

`python -m pytest -q`: `tests/test_nucleo.py` (tarjeta falsa en `tmp_path`) y
`tests/test_gui.py` (la `Api` con una ventana falsa que recoge los eventos; sin
abrir ventana real).
