# Contrato — proxies (tarea 9)

## Responsabilidad

Al pulsar Volcar, avisar de los clips elegidos que no tienen proxy en la tarjeta
y, si el usuario acepta, crearlos con ffmpeg en el formato de los proxies que
hace la cámara, dentro del mismo volcado (carpeta `Proxies/`, nombre
`<stem>_Proxy.MP4`). Si todos los clips tienen proxy no se dice nada.

Caso real que lo motiva: la Sony graba proxy en 25p/50p pero no en 100p. En la
tarjeta de prueba los clips de 50p tienen `SUB/<stem>S03.MP4` y los de 100p no.

## Formato medido de un proxy de la cámara (referencia)

MP4 de marca mayor `XAVC`; vídeo H.264 perfil Main, 1280×720, píxel 1:1,
`yuvj420p` (rango completo, `video_full_range_flag=1`), primarias, transferencia
y matriz BT.709; ~6 Mbit/s a 50p; GOP ~1 s; misma cadencia que el bruto. Audio
AAC LC 128 kbit/s, 48 kHz, estéreo. Lleva el timecode del bruto.

Decisión: el proxy creado conserva la cadencia del bruto (un 100p da un proxy
de 100p, para que el montador lo enlace sin desfase) y la tasa de vídeo escala
con la cadencia: `BITRATE_50P * fps / 50`.

## Ficheros

- Nuevo: `volcadosony/proxies.py` (sin importar `nucleo` ni nada de interfaz).
- Nuevo: `tests/test_proxies.py`.
- Cambian: `volcadosony/nucleo.py`, `volcadosony/gui.py`, `volcadosony/ui/index.html`,
  `volcadosony/ui/app.js`, `volcadosony/ui/app.css`, `tests/test_nucleo.py`,
  `tests/test_gui.py`, `requirements.txt`, `VolcadoSony.spec`.

## ffmpeg

Dependencia nueva fijada: `imageio-ffmpeg==0.6.0` en `requirements.txt`
(sección Ejecución). Trae un ffmpeg estático. En `VolcadoSony.spec`:
`from PyInstaller.utils.hooks import collect_data_files` y
`datas += collect_data_files('imageio_ffmpeg', subdir='binaries')`, más
`'imageio_ffmpeg'` en `hiddenimports`.

## Interfaz pública de `volcadosony/proxies.py`

Configuración (constantes al principio, documentadas):

```python
ANCHO, ALTO = 1280, 720
BITRATE_50P = 6_000_000          # bit/s de vídeo de un proxy de 50p (medido)
BITRATE_AUDIO = 128_000          # bit/s AAC
GOP_S = 1                        # segundos entre fotogramas clave
PRESET_X264 = "fast"
ESPERA_S = 0.1                   # tramo de sondeo de pausa/cancelación
TIMEOUT_MEDIR_S = 20             # espera máxima de `medir`
```

```python
class ErrorProxy(Exception): ...      # fallo al medir o al crear; mensaje en castellano con el nombre del fichero
class ProxyCancelado(Exception): ...  # se pidió cancelar mientras se creaba

def ffmpeg_ruta() -> str | None
```
`imageio_ffmpeg.get_ffmpeg_exe()` dentro de `try` (captura `ImportError` y
`RuntimeError`); si no, `shutil.which("ffmpeg")`; si no, `None`.

```python
@dataclass
class Medidas:
    fps: float          # p. ej. 50.0, 100.0, 25.0, 29.97
    duracion: float     # segundos
    timecode: str | None  # "13:18:13:04" o None

def medir(ffmpeg: str, video: Path) -> Medidas
```
Ejecuta `[ffmpeg, "-hide_banner", "-i", str(video)]` (sale con código 1 porque
no hay salida: es normal; solo se lee stderr, decodificado utf-8 con
`errors="replace"`), con `timeout=TIMEOUT_MEDIR_S` y
`creationflags=CREATE_NO_WINDOW` (como `nucleo.miniatura`). Extrae con regex:
- `Duration: (\d+):(\d+):(\d+(?:\.\d+)?)` → segundos.
- En la primera línea que contenga `Video:`, `(\d+(?:\.\d+)?) fps`.
- Primera aparición de `timecode\s*:\s*(\d\d:\d\d:\d\d[:;]\d\d)` en todo el texto
  (en los brutos Sony está en el flujo de datos, no en el de vídeo).
Sin duración o sin fps, o `OSError`/`TimeoutExpired`: `ErrorProxy` con el
nombre del fichero y el motivo. La función de análisis del texto va aparte
(`analizar_salida(texto: str, nombre: str) -> Medidas`) para probarla sin ffmpeg.

```python
def bitrate_video(fps: float) -> int        # round(BITRATE_50P * fps / 50)
def tamano_estimado(m: Medidas) -> int      # int((bitrate_video(m.fps) + BITRATE_AUDIO) * m.duracion / 8)
def orden(ffmpeg: str, src: Path, dst: Path, m: Medidas) -> list[str]
```
`orden` devuelve exactamente (en este orden; `fps_gop = max(1, round(m.fps * GOP_S))`,
`b = bitrate_video(m.fps)`):
```
ffmpeg -hide_banner -v error -nostats -y -hwaccel auto -i <src>
 -map 0:v:0 -map 0:a:0?
 -vf scale=1280:720:flags=bicubic:out_range=full,format=yuvj420p
 -c:v libx264 -profile:v main -preset fast
 -b:v <b> -maxrate <b> -bufsize <b> -g <fps_gop>
 -color_range pc -colorspace bt709 -color_primaries bt709 -color_trc bt709
 -c:a aac -b:a 128000 -ar 48000 -ac 2
 [-timecode <m.timecode>]          (solo si no es None)
 -brand XAVC -movflags +faststart -f mp4
 -progress pipe:1 <dst>
```
(los valores numéricos salen de las constantes; `-hwaccel auto` cae a CPU solo
si no hay GPU).

```python
def crear_proxy(ffmpeg: str, src: Path, dst: Path, m: Medidas,
                al_avance: Callable[[float], None],
                cancelar: threading.Event, pausa: threading.Event,
                al_pausa: Callable[[bool, float], None]) -> str
```
- Si `dst` existe y pesa más de 0 bytes: `al_avance(1.0)` y devuelve `"omitido"`.
- Escribe en `parcial = dst.with_name(dst.name + ".part")` (por eso `-f mp4`) y
  al acabar bien hace `os.replace(parcial, dst)` y copia fecha con
  `shutil.copystat(src, dst)` (si falla, se ignora solo ese `OSError`: no es
  grave, pero nunca se silencia otro error). Devuelve `"creado"`.
- Lanza el proceso con `subprocess.Popen(orden(...), stdout=PIPE, stderr=PIPE,
  creationflags=CREATE_NO_WINDOW)`. Un hilo lee stdout línea a línea: cada
  `out_time_us=<n>` (o `out_time_ms`, que ffmpeg también da en microsegundos)
  llama a `al_avance(min(1.0, n / 1e6 / m.duracion))`; valores no numéricos
  (`N/A`) se saltan. Otro hilo acumula stderr (para el mensaje de error).
- Bucle principal cada `ESPERA_S` hasta que el proceso acabe:
  - `cancelar` puesto → mata el proceso, espera, borra `parcial`, `ProxyCancelado`.
  - `pausa` puesta y proceso no suspendido → `suspender(proceso)`; quitada y
    suspendido → `reanudar(proceso)`. Al suspender llama a `al_pausa(True, 0.0)`;
    al reanudar, a `al_pausa(False, segundos_suspendido)`. Durante la pausa la cancelación sigue
    funcionando (reanudar antes de matar no hace falta en Windows; en POSIX
    enviar SIGCONT tras SIGKILL es inocuo).
- Código de salida distinto de 0 → borra `parcial`, `ErrorProxy(f"{src.name}: no se pudo crear el proxy: <stderr recortado a 300 caracteres o 'ffmpeg terminó con código N'>")`.
- `OSError` al lanzar → `ErrorProxy` igual. `parcial` nunca queda en disco
  (bloque `finally`, como `nucleo.copiar_archivo`).
- Al acabar bien llama a `al_avance(1.0)`.

```python
def suspender(proceso: subprocess.Popen) -> None
def reanudar(proceso: subprocess.Popen) -> None
```
Windows: `ctypes.windll.ntdll.NtSuspendProcess / NtResumeProcess` sobre
`OpenProcess(PROCESS_SUSPEND_RESUME=0x0800, False, pid)` y `CloseHandle`.
Otros sistemas: `os.kill(pid, signal.SIGSTOP / SIGCONT)`. Fallo → `ErrorProxy`.

## Cambios en `volcadosony/nucleo.py`

- `miniatura` usa `proxies.ffmpeg_ruta()` en vez de `shutil.which("ffmpeg")`.
- `def sin_proxy(seleccion: list[Clip]) -> list[Clip]`: los que tienen `proxy is None`, en el orden recibido.
- `def nombre_proxy_nuevo(clip: Clip) -> str`: `f"{clip.ruta.stem}{SUFIJO_PROXY_DESTINO}.MP4"` (mismo nombre que da `nombre_proxy_destino` a un proxy de cámara: `C4382_Proxy.MP4`).
- `espacio_necesario(seleccion, medidas: dict[Path, proxies.Medidas] | None = None)`:
  suma además `proxies.tamano_estimado(medidas[c.ruta])` de cada clip sin proxy que esté en `medidas`.
- `def medir_sin_proxy(seleccion, avisar) -> dict[Path, proxies.Medidas]`:
  mide con `proxies.medir` cada clip de `sin_proxy(seleccion)`; sin ffmpeg devuelve `{}`;
  un `ErrorProxy` se avisa con `avisar(str(e))` y ese clip no entra.
- `volcar(..., pausa, medidas: dict[Path, proxies.Medidas] | None = None)`:
  `medidas` (clave `clip.ruta`) es la orden de crear: para cada clip sin proxy
  con entrada en `medidas`, tras su bruto y su XML va un trabajo de creación
  con destino `destino / CARPETA_PROXIES / nombre_proxy_nuevo(c)`.
  - Los trabajos pasan a llevar su tamaño contable: `(src, dst, tipo, tamano, medidas_o_None)`.
    Copias: `tamano = src.stat().st_size`, `None`. Creación: `src = c.ruta`
    (el bruto de la tarjeta), `tipo = "proxy"`, `tamano = proxies.tamano_estimado(m)`, `m`.
    `total_bytes`, `lote_total` y `fichero_total` salen de ese `tamano`.
  - Ejecución de la creación: la entrada de ffmpeg es el bruto ya copiado
    (`destino / c.ruta.name`) si existe y pesa `c.tamano`; si no, `c.ruta`.
    Avance: `al_avance(f)` se convierte en bytes `int(f * tamano)` y se suma la
    diferencia con lo ya contado a fichero/lote/total (nunca negativa), e informa.
    Al acabar se completa hasta `tamano` exacto. `fichero` del progreso: el
    nombre del destino (`C4382_Proxy.MP4`); `tipo`: `"proxy"`.
  - `ProxyCancelado` → `raise cancelado(...)`; `ErrorProxy` → a `errores` y `al_error`, como `ErrorCopia`.
  - Resultado: `(src, dst, "proxy", estado)` con estado `"creado"` u `"omitido"`.
  - La pausa la gestiona `crear_proxy` (suspende ffmpeg). `nucleo` le pasa
    `al_pausa(pausado, segundos)`: suma `segundos` a `pausa.pausado` (el
    `_PausaContada`) e `informar()`, para que la vista vea la pausa y el tiempo
    activo no cuente lo pausado.
  - `visibles_total` cuenta también las creaciones.
- `resumen_final`: los bytes de un resultado `"creado"` salen de `dst.stat().st_size`
  (helper `_bytes(r)`; el resto, de `src` como ahora), y cuentan como copiados para la
  velocidad. Fila Proxies: `f"{n} → carpeta Proxies\\"` y, si hay creados,
  ` (k creados)` al final.
- `guardar_registro`: mismo `_bytes`; las líneas ya muestran el estado `creado`.
- `borrar_copiados`: borra también los `"creado"` (los hizo este volcado).

## Cambios en `volcadosony/gui.py`

- Estado nuevo en `Api`: `self._medidas: dict[Path, proxies.Medidas] = {}` (se vacía en `reiniciar`).
- `preparar(nombre, ruta, indices, clips=None, crear_proxies=False) -> dict`:
  - Con `crear_proxies=False`: devuelve además `"sin_proxy": [nombres de fichero de los brutos sin proxy, p. ej. "C4382.MP4"]` y `"puede_crear": proxies.ffmpeg_ruta() is not None`. Sin medir nada (rápido).
  - Con `crear_proxies=True`: `self._medidas = nucleo.medir_sin_proxy(seleccion, self._avisar)` y la comprobación de espacio incluye `self._medidas`.
  - La comprobación de espacio y su respuesta `{"ok": False, "mensaje"}` no cambian.
- `volcar(nombre, ruta, indices, clips=None, crear_proxies=False)`: pasa
  `medidas=self._medidas if crear_proxies else None` a `nucleo.volcar` (vía `_copiar`).

## Cambios en la vista

`index.html`: sección nueva justo después de `#sec-space`, con el mismo estilo:
```html
<section class="section" id="sec-proxies" hidden>
  <p class="status status--warn" id="proxies-text"></p>
  <ul class="proxies-list" id="proxies-list"></ul>
  <div class="actions actions--right">
    <button class="btn btn--primary" id="proxies-create" type="button">Crear proxies y volcar</button>
    <button class="btn" id="proxies-skip" type="button">Volcar sin crearlos</button>
  </div>
</section>
```
(si `status--warn` no existe en `app.css`, créala con el color de aviso que ya
use la hoja; la lista: monoespaciada, en columnas `columns: 16ch`, sin viñetas,
alto máximo 12 líneas con scroll.)

`app.js`, en `pedirVolcado`:
1. `preparar(..., false)`. Si `ok !== true` → como ahora.
2. Si `sin_proxy` no está vacío: texto `«N clips no tienen proxy:»` (`«1 clip no tiene proxy:»`
   en singular), lista con los nombres, y se muestra `#sec-proxies` (con `revelar`).
   Si `puede_crear` es false, el texto añade ` No se encontró ffmpeg para crearlos.`
   y `#proxies-create` queda oculto. No se vuelca hasta pulsar un botón.
3. `#proxies-create`: oculta la sección, `preparar(..., true)`; si `ok !== true`
   muestra el error de espacio como en el paso 1; si no, `empezarVolcado(..., true)`.
4. `#proxies-skip`: oculta la sección y `empezarVolcado(..., false)`.
5. Sin clips sin proxy: `empezarVolcado(..., false)` directamente, sin mostrar nada.
`empezarVolcado(nombre, ruta, indices, clips, crearProxies)` pasa el sexto
argumento a `llamar("volcar", ...)`. El título pasa a
`Volcando B brutos + P proxies + K a crear · tamaño` (el tramo `+ K a crear` solo si K > 0).
Si el usuario cambia la selección o el destino con el panel abierto, el panel
se oculta (`bloquear`/`pintarSeleccion` ya se llaman: ocúltalo donde se oculta
`#sec-space`).

## Criterios de aceptación (pruebas sin ffmpeg real salvo donde se dice)

1. `analizar_salida` con el texto real de un bruto 100p (copiar en la prueba las líneas `Duration: 00:00:14.88`, `Stream #0:0... 100 fps, 100 tbr`, `timecode : 13:18:13:04` bajo el flujo Data) da `Medidas(100.0, 14.88, "13:18:13:04")`.
2. Sin línea de timecode → `timecode is None`; sin `Duration` o sin fps → `ErrorProxy`.
3. `bitrate_video(50) == 6_000_000`, `bitrate_video(100) == 12_000_000`, `bitrate_video(25) == 3_000_000`.
4. `orden` contiene `-timecode 13:18:13:04` con timecode y no lo contiene sin él; `-g 100` a 100 fps; `-g 25` a 25; termina en `str(dst)`; incluye `-brand XAVC` y `yuvj420p`.
5. `crear_proxy` con un ffmpeg falso (script Python lanzado con `sys.executable`; `orden` se parchea con monkeypatch) que escribe `out_time_us=` en stdout y crea el fichero: devuelve `"creado"`, `dst` existe, no queda `.part`, `al_avance` termina en 1.0.
6. ffmpeg falso que sale con código 1 y escribe en stderr → `ErrorProxy` con ese texto; no queda `.part` ni `dst`.
7. `cancelar` puesto mientras el falso duerme → `ProxyCancelado`, proceso terminado, sin `.part`.
8. `dst` ya existente con bytes → `"omitido"` sin lanzar proceso.
9. `nucleo.volcar` con `medidas` para un clip sin proxy y `proxies.crear_proxy` parcheado: el resultado tiene `(c.ruta, destino/"Proxies"/"C0002_Proxy.MP4", "proxy", "creado")`, en orden tras el bruto y el XML de ese clip; `total_total` del progreso = brutos + XML + proxies copiados + `tamano_estimado`; el último progreso tiene `total_hecho == total_total`.
10. `nucleo.volcar` sin `medidas` (o `None`) no crea nada: comportamiento actual intacto (las pruebas existentes siguen verdes).
11. `borrar_copiados` borra los `"creado"`; `resumen_final` dice `(1 creados)` y suma los bytes del proxy creado.
12. `Api.preparar(..., crear_proxies=False)` devuelve `sin_proxy` con los nombres correctos y `puede_crear`; con `True` llama a `medir_sin_proxy` (parcheado) y su estimación entra en el espacio necesario.
13. `Api.volcar(..., crear_proxies=True)` pasa las medidas a `nucleo.volcar`; con `False`, `None`.

Comando de pruebas: `python -m pytest -q`.
