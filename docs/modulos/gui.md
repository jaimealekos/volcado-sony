# Contrato — gui (`volcadosony/gui.py`, `volcadosony/ui/`)

Ventana única pywebview con estética de consola. Referencia de estilo y técnica:
otro proyecto del autor (hilo de entrega de eventos,
`evaluate_js`, ventana oculta para pruebas; retícula de caracteres,
cajas de línea, casillas `.check`). No se copia nada de
él que no se use aquí.

Modo «Trabajar desde la tarjeta» y orden actual de las secciones (jornadas antes que
destino, con el pie y el botón en destino): `docs/modulos/tarjeta.md`, que manda sobre lo
escrito aquí.

## gui.py

```python
def run(ruta_argumento: str | None) -> int
```
Crea la ventana (`title="VolcadoSony"`, 1000×820, mínimo 820×600,
`background_color` = `--bg`), carga `ui/index.html` (ruta resuelta con
`sys._MEIPASS` si está congelado; si no, junto al módulo), expone `Api` con
`js_api` y llama a `webview.start(icon=recursos/VolcadoSony.ico)` (`ruta_icono`,
también desde `sys._MEIPASS`). En Windows fija antes un AppUserModelID propio
para que la barra de tareas muestre el icono y no agrupe con Python.
Variable de entorno `VOLCADO_VENTANA_OCULTA`:
con valor, `hidden=True` (solo pruebas). Devuelve 0.

### Eventos Python → vista

Un hilo `Emisor` (como `EventPump` de ese proyecto, simplificado) entrega como mucho
cada `INTERVALO_UI_MS = 100` con `window.evaluate_js("recibir(" + json + ")")` una
lista de eventos. De varios `progreso` seguidos solo queda el último. Tipos:

| type | campos | cuándo |
|---|---|---|
| `buscando` | — | empieza la búsqueda |
| `tarjetas` | `rutas: [str]` | varias tarjetas: elegir |
| `sin_tarjeta` | `mensaje` | ninguna, o la ruta dada no es tarjeta |
| `escaneando` | `ruta` | empieza el escaneo |
| `tarjeta` | `ruta`, `resumen` (dict de `nucleo.resumen_tarjeta`), `jornadas` (lista de `describir_jornada`), `escritorio` (str), `vacia` (bool) | escaneo hecho |
| `miniatura` | `indice`, `cual` (`"primero"` \| `"ultimo"`), `nombre`, `datos` (data URL JPEG o `null`) | tras `tarjeta`, una por el primer y el último clip de cada jornada (jornada de un clip: solo `primero`) |
| `miniatura_clip` | `indice`, `posicion` (dentro de la jornada), `datos` (data URL JPEG o `null`) | tras `miniaturas_jornada`, una por clip y en orden |
| `aviso` | `texto` | cualquier `avisar` del núcleo |
| `progreso` | campos de `nucleo.Progreso` (incluye `pausado`) + `velocidad` (B/s del total copiado) y `eta` (s o null) | durante el volcado |
| `error` | `texto` | error de copia o de los controles |
| `fin` | `ok`, `filas`, `errores: [str]`, `registro` (texto de la línea final: «Registro guardado en X» o el error) | volcado terminado |
| `detenido` | `modo` (`"conservar"` \| `"borrar"`), `copiados` y `registro` (conservar), o `borrados`, `errores` y `destino` (borrar) | volcado detenido desde la vista |
| `cancelado` | — | volcado cancelado al cerrar |

### Api (métodos llamados desde JS; ninguno bloquea la vista más de un instante)

- `iniciar()` → lanza en hilo la búsqueda: con `ruta_argumento`, la valida
  (`es_tarjeta`, si no `sin_tarjeta` con el mensaje de la v1); sin él,
  `detectar_tarjetas`. Una tarjeta → escanea directamente.
- `usar_tarjeta(texto)` → `ruta_unidad(texto)`; si es tarjeta, escanea; si no,
  `sin_tarjeta` con «X no contiene la estructura Sony (PRIVATE\M4ROOT\CLIP).»
- `buscar_de_nuevo()` → repite la detección.
- `examinar(ruta_actual)` → diálogo nativo de carpeta (`webview.FOLDER_DIALOG`,
  directorio inicial = `ruta_actual` o Escritorio); devuelve la ruta o `""`.
- `revisar_destino(nombre, ruta)` → `{"destino": str, "existe": bool, "valido": bool}`
  con `sanear_nombre`; ruta vacía = Escritorio. Nombre vacío → `valido=False`.
- `miniaturas_jornada(indice)` → saca en un hilo la miniatura de cada clip de
  la jornada (eventos `miniatura_clip`); una vez por jornada y escaneo (repetir
  devuelve `True` sin volver a sacarlas). Jornada inexistente: `error` y `False`.
  La vista lo llama al abrir el anexo «Elegir clips».
- Selección por clips: `preparar` y `volcar` aceptan un último argumento
  opcional `clips = {"indice": [posiciones]}` para las jornadas elegidas a
  medias; una jornada de `indices` sin entrada en `clips` va entera. La vista
  solo manda en `indices` las jornadas con algún clip elegido.
- `preparar(nombre, ruta, indices)` → comprueba espacio de las jornadas marcadas:
  `{"ok": True}` o `{"ok": False, "mensaje": "Espacio insuficiente: se necesitan X y
  solo hay Y libres en Z"}`; si no se pudo comprobar, emite `aviso` (texto de la v1)
  y devuelve `{"ok": True}`.
- `volcar(nombre, ruta, indices)` → lanza el volcado en un hilo con las jornadas
  marcadas; al acabar, `fin` (incluye `guardar_registro`). Una sola vez por sesión.
- `pausar()` / `reanudar()` → ponen y quitan `self._pausa` (solo con volcado en
  curso; si no, `error`).
- `detener(modo)` → `modo` es `"conservar"` o `"borrar"` (otro valor: `error`
  explícito). Solo con volcado en curso (si no, `error`). Guarda el modo, pone
  `cancelar` y quita la pausa. Al capturar `Cancelado`: sin modo (cierre) emite
  `cancelado`; con `"conservar"` guarda el registro de `e.resultados` y emite
  `detenido` con `copiados` (resultados `"copiado"`), `registro` y `errores`; con
  `"borrar"` llama a `nucleo.borrar_copiados` y emite `detenido` con `borrados`,
  `errores`, `destino`, sin registro.
- `salir()` → cierra la ventana.
- `ajustar_ventana(falta, alto_maximo, cima)` → agranda la ventana `falta` px sin
  pasar de `alto_maximo` (área útil de la pantalla, desde `cima`) y la sube si se
  saldría por abajo; nunca la encoge. La vista lo pide desde que empieza el
  volcado (al empezar y con un `ResizeObserver` sobre `body`) cuando
  `scrollHeight > innerHeight`, para que barras, botones y resultado quepan sin
  scroll. El alto final lo calcula Python con el alto real de la ventana: en
  WebView2 `outerHeight` es el del control web, no el de la ventana.
- Al cerrar la ventana (`events.closing`) con un volcado en marcha: se pone el
  `threading.Event` de cancelación y se espera al hilo (máx. 5 s); el núcleo borra
  el `.part`.

Velocidad y ETA: `velocidad = total_hecho / segundos`; `eta =
(total_total - total_hecho) / velocidad` o `null` si no hay velocidad.

## Vista (`ui/index.html`, `ui/app.css`, `ui/app.js`, `ui/barras.js`, `ui/barras.css`, `ui/fonts/`)

Fuente: copiar `iosevka-latin-400-normal.woff2`, `iosevka-latin-600-normal.woff2` y
`OFL-iosevka.txt` de la distribución oficial de Iosevka. `font: 15px/22px
"Iosevka", "Cascadia Mono", Consolas, monospace`; sin ligaduras. Todo en ch y em
salvo grosores de línea (1px). `textContent` siempre (nunca `innerHTML` con datos).

Paleta (tokens en `:root`), la de la consola v1 sobre fondo de terminal:
`--bg #0C0C10`, `--bg-2 #15151C` (campos), `--bg-3 #1E1E28` (fila encima),
`--line #34344A`, `--fg #E6E6EE`, `--fg-2 #A6A6B8` (secundario), `--dim #8A8AA3`,
`--magenta #E879F9` (marco del banner, reglas, barras, acción principal),
`--cyan #67E8F9` (rótulos y bordes de tablas), `--green #4ADE80` (✔, completado),
`--yellow #FACC15` (avisos ⚠), `--red #F87171` (✖ errores). Contraste ≥ 4.5:1 del
texto sobre `--bg`.

Estructura, una columna centrada de `max-width: 96ch`, desplazamiento vertical del
contenido (no de la ventana), en este orden:

1. Banner: caja de doble línea (`border: 3px double var(--magenta)`), título
   «VOLCADO SONY» en negrita blanca centrado, debajo «Volcado de brutos y proxies
   de tarjeta SD al disco duro» en cyan, y «v2.0.2» en `--dim` abajo a la derecha
   sobre el borde (como el subtítulo de rich).
2. Sección tarjeta: línea de estado con prefijo de símbolo: spinner de texto
   (`⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏` cada 80 ms, cyan) «Buscando tarjeta SD de Sony...» /
   «Escaneando la tarjeta...»; `✔` verde «Tarjeta SD detectada en E:\»; `!`
   amarillo «Se han detectado varias tarjetas:» + una fila por tarjeta con botón
   «Usar»; `✖` rojo + el mensaje + fila `▸ Unidad de la tarjeta [campo] [Usar]
   [Buscar de nuevo]`. Tarjeta vacía: `!` amarillo «La tarjeta no contiene ningún
   bruto en PRIVATE\M4ROOT\CLIP» y nada más debajo.
3. Resumen: tabla sin cabecera con borde redondeado cyan (`border-radius: 6px`),
   columna de rótulos de 18ch, rótulo en negrita y valor; filas Tarjeta, Brutos,
   Proxies, (huérfanos en amarillo con rótulo vacío), Jornadas (fechas en `--dim`).
4. Destino: filas `▸ Nombre de la carpeta Destino [campo]` y `▸ Ruta para la
   carpeta Destino [campo con placeholder = `escritorio` del evento `tarjeta`]
   [Examinar]`; debajo, en cuanto cambia algo (llamando a `revisar_destino`):
   verde «Destino: X» o amarillo «La carpeta X ya existe: se añadirá contenido
   (lo idéntico se omite).». El nombre solo se marca en rojo cuando el usuario lo
   ha tocado y lo ha dejado vacío. Al pintar la sección tras `tarjeta`, el nombre
   ya lleva la fecha local «AAAA.MM.DD - » (`nombrePorDefecto()`) y el cursor al
   final; el usuario escribe detrás.
5. Jornadas: regla «Selección por jornadas» (línea magenta con el texto en medio).
   Casilla maestra «Todas» (estado mixto `[-]`); una fila por jornada con casilla
   (marcada al empezar):
   `☑ Lote 1/3 · lunes 3 de noviembre de 2026 · 5 clips · 12.3 GB · 5 proxies` con
   «Lote i/n» en magenta negrita y la fecha en negrita; segunda línea en `--dim` con
    los nombres separados por dos espacios y «y N más...». Casillas dibujadas como
    texto (`[x]`/`[ ]` en Iosevka, la casilla real oculta pero accesible por teclado
    con foco visible). A la derecha, alineadas arriba y sin mover el texto, las
    miniaturas del primer y del último clip: 16:9 de 8ch de ancho, separadas 1ch,
    borde 1px `--line`, radio 2px; mientras llegan muestran «…» sobre `--bg-2`, y
    con `datos` nulo «sin imagen» en `--dim` a 11px. Cada miniatura es focusable
    (`tabindex=0`, `title` = nombre del clip); al pasar el ratón o al recibir foco
    se amplía en una capa flotante (`position: fixed`, `z-index` alto, 56ch, imagen
    16:9, borde `--cyan`, sombra) con pie «Primer clip · X» / «Último clip · X» en
    `--fg-2`, colocada junto a la miniatura y siempre dentro de la ventana (encima
    si no cabe debajo). Desaparece al salir el ratón o perder el foco; solo anima
    la opacidad (120 ms, sin animación con `prefers-reduced-motion`). Pulsar una
    miniatura no cambia la casilla de la jornada. Pie: «Seleccionado: N brutos +
    M proxies · X» y botón primario «Volcar» (magenta, texto oscuro), desactivado
    sin nombre de carpeta o sin jornadas marcadas.
6. Si `preparar` no da ok: `✖` rojo con el mensaje y botones «Continuar de todas
   formas» / «Cancelar».
7. Volcado: regla «Volcando N brutos + M proxies · X» (X = suma del campo
   numérico `necesario` de las jornadas marcadas); tres filas de barra (nombre del fichero sin
   icono; lote; «TOTAL k/n»): rejilla `etiqueta 24ch | barra flexible`, con los
   datos siempre en una segunda línea bajo la barra; rótulo cyan negrita (recorta
   con …). Las barras las pinta `ui/barras.js` (`Barras.montar(jornadas)` al
   empezar, `Barras.pintar(prefijo, fraccion, tipo)` en cada progreso) con
   `ui/barras.css`:
   - Fichero y lote: bloques de consola con resolución de octavos (`▏…▉█`) sobre
     una pista `·` con marca `╵` cada 10 caracteres, brillo que recorre lo hecho y
     cabezal `▌` que parpadea en el borde. Color del fichero según lo que se copia:
     bruto magenta, proxy cyan, XML gris. Verde al 100 %.
   - Total: tira de película con las miniaturas de las jornadas marcadas; cada
     jornada ocupa lo que pesa (`necesario`). Lo pendiente se ve en negativo
     anaranjado y lo copiado revelado; una ventanilla de luz cyan marca el avance y
     las perforaciones ruedan mientras se copia. En pausa todo se para y la
     ventanilla pasa a amarillo; al 100 %, borde verde. Sin miniatura, fotograma
     rayado. Animaciones desactivadas con `prefers-reduced-motion`.
   En fichero y lote solo `%`, `X/Y GB` y `h:mm:ss` transcurrido; en TOTAL
   además `N MB/s` y `ETA h:mm:ss`. Errores debajo, en rojo con `✖`. Durante el
   volcado, destino y jornadas quedan desactivados. Bajo las barras, fila
   `#dump-controls` con «Pausar» (`#btn-pause`); en pausa ese botón pasa a
   «Reanudar» y aparecen «Detener y conservar lo copiado» (`#btn-stop-keep`) y
   «Detener y borrar lo copiado» (`#btn-stop-del`, clase `btn--danger`: borde y
   texto `--red`). Ocultos fuera del volcado y al terminar.
   «Detener y borrar» pide confirmación en dos pasos sin diálogos nativos: el
   primer clic cambia el texto a «Pulsa otra vez para borrar» durante
   `CONFIRMAR_MS = 4000`; el segundo dentro del plazo llama a `detener("borrar")`.
   En pausa, el título de la regla añade « · EN PAUSA» en `--yellow` y
   `#sec-progress` lleva la clase `is-paused`.
8. Resultado: las barras y los errores del volcado NO se ocultan; debajo aparece una
   caja de doble línea verde con «✔ VOLCADO COMPLETADO» (texto blanco sobre verde) o
   roja con «VOLCADO TERMINADO CON ERRORES», la lista de errores, la tabla de `filas`
   (columna de rótulos de 18ch, borde verde o rojo) y la línea del registro en
   `--dim` (en rojo si falló). Botón «Salir». El evento `detenido` oculta los
   controles, desbloquea lo mismo que `fin` y muestra en esa zona una línea:
   conservar → «Volcado detenido. Se conservan N ficheros copiados. <registro>»;
   borrar → «Volcado detenido. Se borraron N ficheros copiados en esta sesión.».
   Sus errores van a la caja `#errors` existente.

Avisos (`aviso`): se añaden a una lista `⚠ texto` en amarillo justo bajo la
sección en curso. La vista se desplaza sola para que la sección en curso quede a
la vista. Teclado: Enter en los campos de destino = Volcar si está activo.

## Criterios de aceptación (tests/test_gui.py, sin ventana real)

1. `Api` con ventana falsa (objeto con `evaluate_js` que guarda el JSON): `iniciar`
   con ruta de tarjeta falsa emite `escaneando` y `tarjeta` con resumen y jornadas.
2. `iniciar` con ruta que no es tarjeta emite `sin_tarjeta`; `usar_tarjeta` con la
   buena emite `tarjeta`.
3. `revisar_destino` sanea el nombre, usa el Escritorio con ruta vacía y marca
   `existe`.
4. `volcar` con solo la jornada 2 marcada copia solo sus clips y emite `fin` con
   `ok=True`; el registro existe en el destino.
5. El emisor deja solo el último `progreso` de una ráfaga y conserva el orden del
   resto.
6. Comprobación manual de la sesión (no prueba): la vista con datos falsos.
7. Tras `iniciar` con tarjeta falsa con `THMBNL`, llegan eventos `miniatura` con
   data URL para el primero y el último de cada jornada; una jornada de un solo
   clip solo emite `primero`.
8. `detener("conservar")` a mitad emite `detenido` con `modo="conservar"` y deja
   los ficheros copiados y el registro.
9. `detener("borrar")` a mitad emite `detenido` con `modo="borrar"` y no deja
   nada copiado.
10. `detener` sin volcado en curso da `error`; un `modo` distinto de
    `"conservar"`/`"borrar"` da `error` explícito.
