# Contrato — trabajar desde la tarjeta

Segundo modo de la aplicación. En vez de copiar al disco, deja preparada en la
propia tarjeta **una** jornada de rodaje para montarla en Premiere directamente:

- Los brutos y sus XML no se copian ni se tocan: se quedan en `PRIVATE/M4ROOT/CLIP`.
- Los proxies de la jornada se copian a `CLIP/Proxys/`, con `S03` cambiado por
  `_Proxy` (`C0001S03.MP4` → `C0001_Proxy.MP4`). Los originales de `SUB` se quedan.
- Los que falten se pueden crear con ffmpeg (mismo panel que al volcar) en `CLIP/Proxys/`.
- Si la opción «Generar proyecto de Premiere al terminar» está marcada, se crea
  `CLIP/AAAA.MM.DD.prproj` (fecha de la jornada) con los brutos y sus proxies
  enlazados. Si no, al terminar queda el botón manual, como al volcar.

Con el modo desactivado, todo funciona exactamente como antes.

Ficheros: `volcadosony/nucleo.py`, `volcadosony/premiere.py`, `volcadosony/gui.py`,
`volcadosony/ui/index.html`, `volcadosony/ui/app.js`, `volcadosony/ui/app.css`,
`tests/test_nucleo.py`, `tests/test_premiere.py`, `tests/test_gui.py`.

## nucleo.py

```python
CARPETA_PROXIES_TARJETA = "Proxys"   # subcarpeta de proxies junto a los brutos, en la tarjeta

def destino_en_tarjeta(clip: Clip) -> Path
```
Ruta del proxy de `clip` en la tarjeta:
`clip.ruta.parent / CARPETA_PROXIES_TARJETA / nombre`, con `nombre_proxy_destino(clip.proxy)`
si tiene proxy de cámara y `nombre_proxy_nuevo(clip)` si no.

```python
def nombre_proyecto_tarjeta(fecha: date) -> str     # "2026.12.23" (sin extensión)
def sin_proxy_en_tarjeta(seleccion: list[Clip]) -> list[Clip]
```
Los de `sin_proxy(seleccion)` cuyo `destino_en_tarjeta` tampoco existe (los creados en
una preparación anterior no se vuelven a pedir).

```python
def espacio_en_tarjeta(seleccion, medidas=None) -> int
```
Bytes nuevos que ocuparán los proxies: por cada clip con proxy de cámara, su tamaño,
salvo que `destino_en_tarjeta` exista ya con el mismo tamaño; por cada clip de
`sin_proxy_en_tarjeta` que esté en `medidas`, `proxies.tamano_estimado`. Nunca suma brutos.

`describir_jornada` añade la clave
`"en_tarjeta": {"proxies": str(<CLIP>/Proxys), "proyecto": str(<CLIP>/AAAA.MM.DD.prproj)}`,
con `<CLIP>` = `j.clips[0].ruta.parent`.

`volcar(..., medidas=None, en_tarjeta: bool = False)`: con `en_tarjeta=True` y
`destino` = carpeta de los brutos, solo genera trabajos `"proxy"` (ni `"bruto"` ni
`"xml"`), con destino `destino_en_tarjeta(c)`; crea la carpeta `Proxys` (no `Proxies` ni
`_xml`) y solo si hay algún proxy. Progreso, pausa, cancelación, errores y creación con
ffmpeg, los mismos de ahora.

`borrar_copiados`: añade `destino / CARPETA_PROXIES_TARJETA` a las carpetas que se
quitan si quedan vacías. Un bruto de la tarjeta nunca puede aparecer en `resultados`.

`resumen_final(..., brutos_en_tarjeta: int | None = None)`: con valor, la fila `Brutos` es
`"<n> clips · se quedan en la tarjeta"` y la de `Proxies` nombra la carpeta `Proxys`.

## premiere.py

```python
def proyecto_de_volcado(destino, brutos, avisar, plantilla=None, *,
                        carpeta_xml: str = "_xml", carpeta_proxies: str = "Proxies",
                        nombre: str | None = None) -> Path
```
`plantilla=None` usa `PLANTILLA` en el momento de la llamada. `carpeta_xml=""` busca los XML junto a los brutos. `nombre` (sin extensión) sustituye a
`destino.name` como nombre del `.prproj`; si ya existe, ` (2)`, ` (3)`… como ahora.
`premiere` sigue sin importar `nucleo`.

## gui.py

- `preparar(nombre, ruta, indices, clips=None, crear_proxies=False, en_tarjeta=False)`:
  con `en_tarjeta`, el espacio se comprueba en la carpeta de los brutos con
  `espacio_en_tarjeta`, `sin_proxy` lista `sin_proxy_en_tarjeta` y se miden solo esos.
  `nombre` y `ruta` se ignoran. Selección vacía: `{"ok": False, "mensaje": ...}`.
- `volcar(nombre, ruta, indices, clips=None, crear_proxies=False, premiere_auto=False,
  en_tarjeta=False)`: con `en_tarjeta`, `nombre` y `ruta` se ignoran (el nombre puede ir
  vacío) y `destino` es la carpeta de los brutos. Más de una jornada en `indices`: `error`
  «Para trabajar desde la tarjeta elige una sola jornada.» y no empieza nada.
- `_premiere_brutos` = las rutas de todos los clips elegidos, en la tarjeta, aunque falte
  o falle algún proxy. El proyecto se crea con `carpeta_xml=""`,
  `carpeta_proxies=nucleo.CARPETA_PROXIES_TARJETA` y
  `nombre=nucleo.nombre_proyecto_tarjeta(<fecha de la jornada>)`. En el modo de disco la
  llamada a `proyecto_de_volcado` no lleva argumentos nuevos. `reiniciar` limpia este estado.
- No se escribe registro `volcado_*.txt` en la tarjeta: `registro` del evento `fin` y del
  `detenido` («conservar») es `"Brutos sin tocar en <CLIP>"`.
- `fin` y `detenido` añaden `en_tarjeta: bool`.

## Vista

Orden nuevo de las secciones: resumen → **jornadas** (`#sec-days`) → **destino**
(`#sec-dest`) → espacio / proxies / progreso / resultado. Primero se elige qué, luego dónde,
luego el botón. El pie `footer.actions` (`#selection` y `#btn-dump`) pasa de `#sec-days` al
final de `#sec-dest`, antes de sus avisos. `#sec-dest` empieza con una regla
`<div class="rule"><span>Destino</span></div>`.

```
──────────────────────── Destino ────────────────────────
[ ] Trabajar desde la tarjeta · los brutos no se copian al disco
▸ Nombre de la carpeta Destino   [2026.12.23 -            ]
▸ Ruta para la carpeta Destino   [C:\...\Desktop] [ Examinar ]
                                 Destino: C:\...
Seleccionado: 24 brutos + 24 proxies · 59.2 GB     [ Volcar ]
```
Con la casilla marcada:
```
[x] Trabajar desde la tarjeta · los brutos no se copian al disco
▸ Proxies                        H:\PRIVATE\M4ROOT\CLIP\Proxys
▸ Proyecto de Premiere           H:\PRIVATE\M4ROOT\CLIP\2026.12.23.prproj
En la tarjeta: 24 brutos · 24 proxies a copiar · 1.2 GB   [ Preparar tarjeta ]
```

- Casilla: `label.check` con `input#work-card`; el texto tras « · » en `--dim`
  (`span.dim`). Las filas de disco van en `div#dest-disk` y las de tarjeta en
  `div#dest-card` (oculto al empezar); ambos con la misma separación vertical que `.section`
  (clase `.dest-group`: flex en columna, `gap: 0.5em`).
- Filas de tarjeta: `.row` con `.row__label` y un `span.row__value` (`#card-proxies`,
  `#card-project`): `--green`, `min-inline-size: 0`, `overflow-wrap: anywhere`. Sin jornada
  elegida: «Elige una jornada de rodaje» en `--yellow` en la primera fila y «—» en
  `--dim` en la segunda. Con la opción de Premiere apagada, la segunda dice
  «No se genera al terminar (opción en la tuerca)» en `--dim`; se repinta al guardar opciones.
- Una sola jornada en este modo. Al marcar la casilla se guarda una copia de la selección;
  si había más de una jornada marcada, se vacía para que el usuario elija; si había una,
  se conserva (también si es parcial). Marcar una jornada, o elegir clips en
  ella (clic, «Todos», «Invertir»), vacía las demás. «Todas» (su `label`) se oculta. Al
  desmarcar la casilla se recupera la selección guardada.
- «Elegir clips» sigue valiendo dentro de la jornada.
- `#btn-dump` dice «Preparar tarjeta»; activo con una jornada con algún clip, sin exigir
  nombre de carpeta. El tamaño del pie es la suma de `necesario - tamano` de los clips elegidos.
- Al llegar un evento `tarjeta` el modo vuelve a desactivado. `bloquear` también desactiva
  `#work-card`.
- Regla de progreso: «Preparando la tarjeta: M proxies[ + K a crear] · X».
  Resultado: «✔ TARJETA PREPARADA» o «TARJETA PREPARADA CON ERRORES»; detenido:
  «Preparación detenida. …» en vez de «Volcado detenido. …».
- `preparar` y `volcar` reciben el modo como último argumento en todas las llamadas, también
  desde «Crear proxies», «sin crearlos» y «Continuar de todas formas». En este modo los
  botones del panel de proxies dicen «Crear proxies y preparar» y «Preparar sin crearlos».

## Criterios de aceptación

1. `volcar(en_tarjeta=True)`: solo aparece `CLIP/Proxys/C0001_Proxy.MP4` con el contenido del
   proxy; brutos, XML y `SUB` idénticos antes y después; no hay `Proxies`, `_xml` ni registro.
2. Un `S03` en minúsculas (`C0001s03.mp4`) queda como `C0001_Proxy.mp4`.
3. Repetir la preparación da `"omitido"` y no pide espacio.
4. Con un proxy ya creado en `Proxys`, `sin_proxy_en_tarjeta` no devuelve ese clip.
5. «Detener y borrar» borra solo los proxies copiados en esa sesión; los brutos siguen.
6. `Api.volcar(en_tarjeta=True)` con dos jornadas da `error` y no escribe nada; con una y
   nombre vacío termina en `fin` con `en_tarjeta=True`.
7. Con `premiere_auto`, el `.prproj` real (plantilla de `tests/datos/premiere`) queda en `CLIP`
   con el nombre de la fecha y contiene las rutas del bruto en `CLIP` y del proxy en `Proxys`.
8. Con `en_tarjeta=False`, las pruebas existentes pasan sin cambiarlas (salvo las que comparen
   el diccionario entero de `describir_jornada`).

Pruebas: `python -m pytest -q`.
