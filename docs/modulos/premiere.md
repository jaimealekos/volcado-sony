# Contrato — premiere (tarea 11)

## Responsabilidad

Al terminar un volcado, crear en la carpeta Destino un proyecto de Premiere Pro
(2024.3) a partir de la plantilla del usuario: los brutos volcados entran en la
carpeta `BRUTOS` del proyecto, cada uno con su proxy vinculado, y se colocan
seguidos, en orden alfabético de nombre, en la secuencia `4K 00` (vídeo en V1,
audio estéreo en A1). Se hace editando el fichero `.prproj` directamente, sin
Premiere. El formato no está documentado: ver `docs/investigacion-prproj.md`.

## Ficheros

- Nuevo: `volcadosony/premiere.py` (no importa `nucleo` ni nada de interfaz).
- Ya existe y no se toca: `volcadosony/premiere_molde.xml` (molde de un clip,
  generado con `recursos/premiere/extraer_molde.py`).
- Nuevo: `tests/test_premiere.py`, con fixtures mínimas en `tests/datos/premiere/`
  (ver Pruebas).
- Cambian: `volcadosony/gui.py`, `volcadosony/ui/index.html`, `volcadosony/ui/app.js`,
  `tests/test_gui.py`, `VolcadoSony.spec` (añadir `premiere_molde.xml` a `datas`,
  igual que la carpeta `ui`).

## Configuración (constantes al principio de `premiere.py`, como en `nucleo.py`)

```python
PLANTILLA_NOMBRE = "plantilla_premiere.txt"
PLANTILLA_POR_DEFECTO = Path.home() / "Videos" / "plantilla_premiere.prproj"
CARPETA = "BRUTOS"          # BinProjectItem donde entran los clips
SECUENCIA = "4K 00"         # Sequence donde se colocan
TICKS_POR_SEGUNDO = 254016000000
CANALES_AUDIO = 2           # únicos admitidos (el molde es estéreo)
RUTA_MOLDE = _ruta_molde()  # junto al módulo o en sys._MEIPASS
```
`PLANTILLA` se calcula al importar: `VOLCADO_PLANTILLA_PREMIERE` si está, si no
`plantilla_premiere.txt` junto al ejecutable (una línea con la ruta), si no
`PLANTILLA_POR_DEFECTO`. `RUTA_MOLDE` funciona también empaquetado con
PyInstaller (mismo mecanismo que `gui.ruta_vista()` para `ui/`).

## Interfaz pública

```python
class ErrorPremiere(Exception): ...   # mensaje en castellano: qué falló y cómo corregirlo

@dataclass(frozen=True)
class ClipPremiere:
    bruto: Path              # ruta absoluta del MP4 en el destino
    proxy: Path | None       # destino/Proxies/<stem>_Proxy.MP4 si existe
    fotograma: int           # ticks por fotograma
    duracion: int            # ticks (fotogramas × fotograma)
    inicio_tc: int           # ticks del timecode inicial
    ancho: int
    alto: int

def leer_clip(bruto: Path, xml: Path, proxy: Path | None) -> ClipPremiere
def crear_proyecto(plantilla: Path, clips: list[ClipPremiere], salida: Path) -> Path
def proyecto_de_volcado(destino: Path, brutos: list[Path],
                        avisar: Callable[[str], None],
                        plantilla: Path | None = None) -> Path
```

### `leer_clip`
Lee el XML de Sony (`NonRealTimeMeta`, espacio de nombres
`urn:schemas-professionalDisc:nonRealTimeMeta:ver.2.20`; buscar por nombre local
para no depender de la versión):
- `VideoFrame/@formatFps` (`"25p"`, `"50p"`, `"29.97p"`, `"23.98p"`, `"59.94p"`,
  `"100p"`, `"119.88p"`…): fps. Enteros: `fotograma = TICKS // fps`. Fraccionarios
  (`x.97`, `x.98`, `x.94`, `x.88`): fps = (entero redondeado hacia arriba) × 1000/1001,
  `fotograma = TICKS * 1001 // (n * 1000)`; p. ej. 29.97p → 8475667200.
- `Duration/@value`: fotogramas → `duracion = fotogramas * fotograma`.
- `LtcChangeTable/LtcChange[@frameCount="0"]/@value`: 8 cifras `FFSSMMHH`
  (`"16570622"` = 22:06:57:16). `inicio_tc = ((HH*60+MM)*60+SS) * fps_entero * fotograma + FF * fotograma`,
  donde `fps_entero` es el redondeo hacia arriba (25 → 25, 29.97 → 30).
  Caso de ejemplo: 25p, `16570622` → 20224154442240000.
- `VideoLayout/@pixel` y `@numOfVerticalLine`: ancho y alto.
- `AudioFormat/@numOfChannel` distinto de 2 → `ErrorPremiere`.
- XML ausente o ilegible, o falta cualquiera de esos datos → `ErrorPremiere`
  nombrando el fichero y el dato.

### `crear_proyecto`
1. Lee `plantilla` (gzip si empieza por `1f 8b`; si no, XML plano). Raíz
   `PremiereData`; si no, `ErrorPremiere`.
2. Busca el `BinProjectItem` cuyo `ProjectItem/Name` es `CARPETA` y la `Sequence`
   cuyo `Name` es `SECUENCIA`; si falta alguno, `ErrorPremiere` con el nombre.
3. Pistas: `Sequence/TrackGroups/TrackGroup[0]/Second@ObjectRef` es el
   `VideoTrackGroup`; `TrackGroup[1]` el `AudioTrackGroup`. V1 y A1 son el
   `Track Index="0"` de `TrackGroup/Tracks` de cada uno (`ObjectURef` a un
   `VideoClipTrack` / `AudioClipTrack`).
4. Posición inicial en la secuencia: el mayor `End` de los `TrackItem` que ya
   tenga V1 (0 si está vacía).
5. Por cada clip, en el orden recibido, clona las dos secciones del molde
   (`<Proyecto>` y `<Secuencia>`, hijos directos = objetos):
   - Cada `ObjectID="@n"` recibe un número nuevo (empezando en el mayor
     `ObjectID` numérico de TODOS los elementos del fichero, también los anidados dentro de otros objetos, + 1; en la plantilla real el máximo de primer nivel es 282 pero hay anidados hasta 2166) y cada `ObjectUID="@n"` un `uuid4`
     nuevo; los `ObjectRef`/`ObjectURef` con `@n` se cambian igual. Las marcas
     son por clip: dos clips no comparten objetos.
   - Marcas de texto: `{NOMBRE}` = nombre del bruto (`C4525.MP4`);
     `{RUTA_BRUTO}`/`{RUTA_PROXY}` = ruta absoluta con `\`; `{RUTA_REL_BRUTO}`/
     `{RUTA_REL_PROXY}` = `os.path.relpath(ruta, salida.parent)` con `\`;
     `{TITULO_BRUTO}`/`{TITULO_PROXY}` = nombre del fichero; `{DURACION}`,
     `{FOTOGRAMA}`, `{INICIO_TC}`, `{FIN_TC}` (= inicio_tc + duracion) en ticks;
     `{RECT}` = `0,0,<ancho>,<alto>`; `{INICIO_SEC}`/`{FIN_SEC}` = posición en la
     secuencia (el siguiente clip empieza donde acaba este); `{GUID}` = `uuid4`
     nuevo en cada aparición.
   - Se borra el atributo `Papel` de los `Media` (solo marca bruto/proxy en el molde).
   - Clip sin proxy: no se copia el `Media` con `Papel="proxy"` ni los
     `VideoStream`/`AudioStream` a los que apunta; se quita el elemento
     `ProxyMedia` de `VideoMediaSource/MediaSource/Content`, el elemento
     `AudioProxies` de `AudioMediaSource/MediaSource/Content` y los objetos
     `AudioProxy`.
   - Los objetos clonados se añaden como hijos de la raíz, al final.
   - Enlaces: `<Item Index="i" ObjectURef="<uid del ClipProjectItem>"/>` en
     `BinProjectItem/ProjectItemContainer/Items` (crear `Items Version="1"` si no
     existe); `<Link Index="i" ObjectRef="<id del Link>"/>` en
     `Sequence/PersistentGroupContainer/LinkContainer/Links` (crear `Links
     Version="1"` si no existe); `<TrackItem Index="i" ObjectRef=…/>` del
     `VideoClipTrackItem` en V1 y del `AudioClipTrackItem` en A1, dentro de
     `ClipTrack/ClipItems/TrackItems` (crear `TrackItems Version="1"` como primer
     hijo de `ClipItems` si no existe). `Index` sigue la numeración existente.
6. Escribe `salida` como XML UTF-8 con declaración, comprimido con gzip. Escritura
   atómica: fichero temporal en la misma carpeta y `os.replace`. Devuelve `salida`.
   Si `salida` ya existe, `ErrorPremiere` (no se pisa). Riesgo aceptado: si otro
   proceso crea `salida` entre la comprobación y el `os.replace`, se pisa; `os.link`
   lo evitaría pero falla en discos exFAT, habituales como destino.
- `clips` vacío → `ErrorPremiere("No hay clips para el proyecto de Premiere")`.
- La plantilla no se modifica nunca.

### `proyecto_de_volcado`
- `plantilla=None` usa `PLANTILLA` en el momento de la llamada.
- `brutos`: rutas de los brutos del volcado ya en `destino`; se ordenan por nombre
  sin distinguir mayúsculas.
- Por cada bruto: XML en `destino/_xml/<stem>M01.XML`, proxy en
  `destino/Proxies/<stem>_Proxy.MP4` (si no existe, `None`). Un bruto cuyo
  `leer_clip` falla se salta con `avisar(mensaje)` y sigue el resto.
- `salida = destino / f"{destino.name}.prproj"`; si existe, `"{destino.name} (2).prproj"`,
  `(3)`… hasta uno libre.
- Plantilla inexistente → `ErrorPremiere` con la ruta. Ningún clip válido →
  `ErrorPremiere`.

## Integración en la ventana (gui y ui) — tarea 13

La opción «Generar proyecto de Premiere al terminar» vive en un panel modal que
abre la tuerca al final de la línea de estado de la tarjeta. Viene marcada por
defecto; al guardar, el próximo volcado crea el proyecto solo al terminar y el
resultado lo indica, sin abrirlo. Si se desmarca, se mantiene el botón manual
de la tarea 12, que crea el proyecto y lo abre.

- `index.html`: la línea `#card-status` lleva al final el botón-tuerca
  `#options-open` (SVG de una tuerca, `aria-label="Opciones"`). El panel
  `#options-modal` (rol `dialog`, `aria-modal`) contiene la casilla
  `#opt-premiere-auto` —marcada—, el selector `#opt-premiere-version` con una
  sola opción, «Premiere 2024» (se desactiva al desmarcar la casilla), y los
  botones `#options-save` (Guardar) y `#options-discard` (Descartar). Mientras
  está abierto, `.app` queda `inert` y el fondo no deja interactuar con la
  ventana; Escape descarta.
- `app.js`: `view.opciones = {premiereAuto: true, premiereVersion: "2024"}`.
  `empezarVolcado` pasa `view.opciones.premiereAuto` como último argumento de
  `Api.volcar`; la tuerca se desactiva mientras hay un volcado en curso. En el
  resultado de `fin`, si llega `premiere_auto` (`{ok, texto}`) se pinta su texto
  como línea `result__log` (roja si `ok` es falso) bajo el registro. El botón
  manual solo se añade si `evento.premiere === true`.
- `Api.volcar(..., crear_proxies=False, premiere_auto=False)` y `_copiar`
  reciben la opción. Al terminar sin cancelar, guarda `_premiere_destino` y
  `_premiere_brutos` (los `dst` de los resultados de tipo `"bruto"` con estado
  `copiado`, `omitido` o `reemplazado`). El evento `fin` lleva:
  - `premiere`: `True` si hay brutos y `prproj.PLANTILLA.is_file()` y la opción
    automática está apagada; `False` si no hay que ofrecer el botón.
  - `premiere_auto`: `None` con la opción apagada; con ella encendida,
    `{"ok": True, "texto": "Proyecto de Premiere creado: <ruta>"}` o
    `{"ok": False, "texto": ...}` si no hay brutos, falta la plantilla o falla
    `proyecto_de_volcado`. Generar solo no abre Premiere.
- `Api._crear_premiere()` crea una sola vez el proyecto y recuerda la ruta;
  `_generar_premiere()` valida brutos y plantilla y lo llama;
  `Api.premiere_abrir()` usa `_crear_premiere()` y después abre el proyecto con
  `abrir_con_sistema`. Los textos y casos de error del botón manual no cambian.
- `reiniciar` borra `_premiere_destino`, `_premiere_brutos` y la ruta recordada.
- No se genera ni se ofrece nada al detener el volcado.

## Criterio de aceptación (pruebas sin red y sin Premiere)

1. `leer_clip` con el XML de ejemplo de `tests/datos/premiere/C4525M01.XML`
   da fotograma 10160640000, duración 3170119680000, inicio_tc 20224154442240000,
   3840×2160.
2. `leer_clip` con 29.97p da fotograma 8475667200; con 50p, 5080320000.
3. XML con 4 canales, o sin `LtcChangeTable` → `ErrorPremiere`.
4. `crear_proyecto` con la plantilla de prueba (ver abajo) y 3 clips: el resultado
   es gzip; la carpeta tiene 3 `Item` nuevos; V1 y A1 tienen 3 `TrackItem` cada una;
   la secuencia 3 `Link`; Start/End consecutivos (0, d1, d1+d2…); cada
   `ObjectRef`/`ObjectURef` del fichero apunta a un objeto que existe; no queda
   ninguna marca `{…}` ni `@n` ni atributo `Papel`; los `ObjectID` son únicos.
5. Plantilla con V1 ya ocupada hasta T: el primer clip nuevo empieza en T.
6. Clip sin proxy: su `VideoMediaSource` no tiene `ProxyMedia`, no hay `AudioProxy`
   que lo cuelgue, y sigue cumpliéndose el punto 4.
7. Rutas: `RelativePath` relativo a la carpeta de `salida`, con `\`.
8. Sin la carpeta o sin la secuencia → `ErrorPremiere` nombrándola; `salida`
   existente → `ErrorPremiere` y el fichero existente intacto; la plantilla no
   cambia (mismo hash antes y después).
9. `proyecto_de_volcado`: ordena por nombre, salta con aviso el bruto sin XML,
   nombra `<destino>.prproj` y luego `(2)`.
10. gui (con `proyecto_de_volcado` y `abrir_con_sistema` sustituidos por dobles):
    tras un volcado, `fin` lleva `premiere` True (False sin plantilla) y no se llama a
    `proyecto_de_volcado`; `premiere_abrir` lo llama con los brutos
    copiados/omitidos/reemplazados y abre la ruta devuelta; una segunda llamada no
    lo vuelve a crear pero sí abre; si el doble lanza → `ok` False con «No se pudo
    crear…»; si abrir lanza `OSError` → `ok` False con «…pero no se pudo abrir…»;
    sin volcado → `ok` False; tras `reiniciar`, sin volcado otra vez.
11. gui con `premiere_auto=True` (dobles): `fin` lleva `premiere` False y
    `premiere_auto` con «Proyecto de Premiere creado: <ruta>»; `proyecto_de_volcado`
    se llama una vez con los brutos y no se abre nada; `premiere_abrir` después no
    lo vuelve a crear. Si la creación falla o falta la plantilla, `fin` sigue `ok`
    y `premiere_auto` explica el fallo con `ok` False; sin plantilla no se llama a
    `proyecto_de_volcado` y no se ofrece botón.

### Fixtures
- `tests/datos/premiere/plantilla.prproj`: plantilla gzip de ejemplo con la
  carpeta `BRUTOS` y la secuencia `4K 00` (123 KB, sin datos personales).
- `tests/datos/premiere/C4525M01.XML`: XML de ejemplo de una cámara Sony, sin
  información personal. Los demás casos de XML se escriben en `tmp_path` dentro
  de las pruebas.
- Los brutos y proxies de las pruebas son ficheros vacíos en `tmp_path` (el módulo
  no los lee).

## Comando de pruebas

`python -m pytest -q`
