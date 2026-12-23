# VolcadoSony

**[English version here](README.en.md)**

![Windows 11](https://img.shields.io/badge/Windows-11-0078D4?logo=windows&logoColor=white)
![Python 3.12](https://img.shields.io/badge/Python-3.12-3776AB?logo=python&logoColor=white)
![Licencia MIT](https://img.shields.io/badge/Licencia-MIT-green)

Volcado de tarjetas de memoria de **cámaras Sony** al disco duro, en una sola
ventana con estética de consola: barras de progreso triples (fichero, lote,
total), velocidad, tiempo transcurrido y ETA.

Funciona con **cualquier cámara Sony que grabe XAVC S / XAVC HS** — Alpha,
ZV, RX, FX3/FX30, compactas y Handycam 4K — porque todas usan la misma
estructura de tarjeta. [Lista completa aquí](#cámaras-compatibles).

![Captura de VolcadoSony](docs/captura.jpg)

## Qué hace

Todo ocurre en la misma ventana, de arriba abajo:

1. Detecta automáticamente la tarjeta SD (busca `PRIVATE\M4ROOT\CLIP` en todas
   las unidades). Si hay varias, eliges cuál; si no hay ninguna, puedes escribir
   la unidad o buscar de nuevo.
2. Muestra el resumen: brutos, proxies, proxies huérfanos y jornadas.
3. Pide el **nombre** de la carpeta Destino y su **ruta** (vacía = Escritorio;
   botón *Examinar* para elegirla).
4. Las **jornadas** (fecha de grabación) aparecen en líneas con casilla, todas
   marcadas al empezar, con la miniatura del primer y del último clip (se
   amplía al pasar el ratón): desmarca las que no quieras volcar y pulsa *Volcar*.
   Para volcar solo parte de una jornada, *Elegir clips* despliega debajo de
   ella la rejilla de miniaturas de todos sus clips (nombre, hora y tamaño):
   clic marca o quita, Mayús+clic marca un tramo seguido, *Todos* / *Ninguno* /
   *Invertir* actúan sobre la jornada y la miniatura se amplía al dejar el ratón
   encima. Una jornada a medias se ve como `[-]` con «n/m clips».
   Si no hay espacio libre suficiente, avisa y deja continuar o cancelar.
5. Copia los brutos por lotes en orden cronológico; cada bruto va seguido de
   su XML de metadatos de cámara (a la subcarpeta `_xml\`) y de su proxy (a
   la subcarpeta `Proxies\`, renombrando el sufijo `S03` por `_Proxy`, ej.
   `C0001S03.MP4` → `C0001_Proxy.MP4`). Los proxies sin bruto asociado no se
   copian. *Pausar* detiene la copia; en pausa puedes reanudar, detener
   conservando lo copiado o detener borrando lo copiado en ese volcado.
6. Deja un registro `volcado_AAAAMMDD_HHMMSS.txt` en el Destino con el detalle
   de cada fichero. Al acabar o detener, *Salir* cierra y *Reiniciar* vuelve a
   buscar la tarjeta para otro volcado.
7. Si hay una plantilla de Premiere configurada (un `plantilla_premiere.txt` junto
   al `.exe` con la ruta de tu `.prproj`, o la variable `VOLCADO_PLANTILLA_PREMIERE`),
   al acabar el volcado se crea solo `<nombre del destino>.prproj` en el Destino,
   con los brutos en la carpeta `BRUTOS`, su proxy vinculado y uno tras otro en
   la secuencia `4K 00`. La opción viene marcada por defecto y se cambia (y se
   elige la versión de Premiere) en el panel que abre la tuerca al final de la
   línea de estado. Si se desmarca, al acabar aparece *Crear proyecto de Premiere
   y abrirlo*, que lo crea y lo abre; pulsarlo otra vez solo vuelve a abrir el
   mismo proyecto.

**Trabajar desde la tarjeta**: la casilla del mismo nombre en *Destino* deja los
brutos y sus XML en `PRIVATE\M4ROOT\CLIP`, copia (o crea con ffmpeg) los
proxies de una sola jornada en `CLIP\Proxys` renombrando `S03` por `_Proxy` y,
si la opción de Premiere está marcada, crea allí `AAAA.MM.DD.prproj` con los
brutos y sus proxies enlazados. No se copia nada al disco ni se escribe registro.

![Miniatura ampliada de una jornada](docs/captura-miniatura.jpg)

## Cámaras compatibles

Sirve para **cualquier cámara Sony que grabe XAVC S, XAVC S-I o XAVC HS**:
todas guardan los brutos en `PRIVATE\M4ROOT\CLIP` y los proxies en
`PRIVATE\M4ROOT\SUB`.

- **Cinema Line**: FX3, FX30
- **Alpha full-frame**: A7S, A7S II, A7S III · A7 II\*, A7 III, A7 IV ·
  A7R II, A7R III, A7R IV, A7R V · A7C, A7C II, A7CR · A9, A9 II, A9 III ·
  A1, A1 II
- **Alpha APS-C**: A6100, A6300, A6400, A6500, A6600, A6700
- **Serie ZV**: ZV-1, ZV-1 II, ZV-1F, ZV-E10, ZV-E10 II, ZV-E1
- **Serie RX**: RX100 III a VII · RX10\* y RX10 II a IV · RX0, RX0 II ·
  RX1R II
- **Compactas de viaje**: HX95, HX99, WX700, WX800
- **Handycam 4K**: FDR-AX33, AX40, AX43, AX45, AX53, AX60, AX100, AX700
  (y variantes AXP con proyector)
- **Videocámaras pro compactas**: HXR-NX80, PXW-Z90 (en modo XAVC S)
- **Montura A**: A99 II

\* Los A7 II y RX10 originales necesitan el firmware 2.0, que añadió XAVC S.

No todos los modelos generan proxies (solo los que tienen *Proxy Recording*);
en los demás simplemente no habrá nada que copiar a `Proxies\`.

**No compatibles**: las cámaras de cine FX6, FX9, Burano y Venice y los
equipos XDCAM usan otra estructura (`PRIVATE\XDROOT`, ficheros MXF), y los
modelos que solo graban AVCHD/MP4 (A6000, A5100, RX100 originales...) no
generan la carpeta `M4ROOT`.

## Descarga

Descarga `VolcadoSony.exe` desde la página de
[**Releases**](../../releases). No necesita instalación ni dependencias:
doble clic con la tarjeta insertada y listo.

Necesita Microsoft Edge WebView2 Runtime (viene de serie en Windows 11).
Opcionalmente se le puede pasar la unidad de origen:

```
VolcadoSony.exe E:\        # usa esa unidad como origen
```

O directamente con Python:

```
pip install -r requirements.txt
python volcado_sony.py
```

## Detalles de funcionamiento

- **Fecha de grabación**: se lee del XML de la cámara (`CXXXXM01.XML`,
  campo `CreationDate`), que es fiable aunque la fecha del sistema de archivos
  no lo sea. Si un clip no tiene XML, se usa la fecha del fichero.
- **Proxies**: se buscan en `PRIVATE\M4ROOT\SUB` (ubicación real en las Sony)
  y también en `PRIVATE\M4ROOT\CLIP`.
- **Copias seguras**: se copia a un fichero temporal `.part` que solo se
  renombra al nombre final si la copia se completa y el tamaño coincide.
  Se conservan las fechas originales de los ficheros.
- **Reanudable**: si un fichero ya existe en el destino con el mismo tamaño,
  se omite. Puedes relanzar un volcado interrumpido sin recopiar nada.
- **Espacio**: comprueba el espacio libre del destino antes de empezar.

## Compilar el .exe

```
pip install -r requirements.txt pyinstaller pytest
powershell -NoProfile -ExecutionPolicy Bypass -File desplegar.ps1
```

`desplegar.ps1` pasa las pruebas (`python -m pytest -q`), compila con
`VolcadoSony.spec` y deja `dist\VolcadoSony.exe`.

## Mac

La interfaz es HTML/CSS/JS sobre pywebview, que en macOS usa WebKit: el mismo
código debería funcionar allí (`python volcado_sony.py`; la tarjeta se busca en
`/Volumes`). No se ha probado en un Mac ni hay empaquetado para él.

## Configuración

Constantes al principio de `volcadosony/nucleo.py`:

| Constante | Por defecto | Significado |
|---|---|---|
| `COPIAR_XML` | `True` | Copiar los sidecars XML de la cámara a la subcarpeta `_xml\` |
| `CARPETA_XML` | `"_xml"` | Nombre de la subcarpeta de sidecars XML |
| `CARPETA_PROXIES` | `"Proxies"` | Nombre de la subcarpeta de proxies |
| `SUFIJO_PROXY_DESTINO` | `"_Proxy"` | Sufijo con el que se renombra el proxy |
| `CHUNK` | 8 MB | Tamaño de bloque de copia |

**Plantilla de Premiere**: el programa busca el fichero `plantilla_premiere.txt`
junto al `.exe` (una línea con la ruta del `.prproj`); también vale la variable
de entorno `VOLCADO_PLANTILLA_PREMIERE`. Sin plantilla configurada, la opción de
Premiere y el botón manual no aparecen.

## Licencia

[MIT](LICENSE) — úsalo, modifícalo y compártelo libremente.
