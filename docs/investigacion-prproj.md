# Investigación: formato .prproj (Premiere 2024.3)

Fuente: comparación de una plantilla vacía de Premiere 2024.3 con un proyecto
de prueba con clips importados a mano (con proxy y en la secuencia).
Formato no documentado por Adobe: todo lo que sigue es ingeniería inversa sobre
estos dos ficheros.

## Contenedor
- gzip de un XML UTF-8, raíz `<PremiereData Version="3">`, objetos planos hijos de la raíz.
- Referencias: `ObjectID` numérico ↔ `ObjectRef`; `ObjectUID` (GUID) ↔ `ObjectURef`.
- Premiere renumera los `ObjectID` al guardar (los grupos de pistas de las 3 secuencias cambian de número
  sin otro cambio): los números no tienen que ser estables, solo únicos.

## Unidades
- Tiempo en ticks: 254 016 000 000 por segundo. 25p → `FrameRate` 10 160 640 000; audio 48 kHz → 5 292 000.
- `Media/Start` = timecode inicial en ticks. Sale del XML de Sony: `LtcChange frameCount="0" value="FFSSMMHH"`
  (p. ej. `16570622` → 22:06:57:16). Duración = `Duration value` (fotogramas) / fps.
- Todo lo que hace falta por clip (fps, resolución, canales, duración, timecode) está en `_xml\<stem>M01.XML`.

## Objetos por clip en el proyecto (carpeta)
`ClipProjectItem` (Name) → `MasterClip` → `ClipLoggingInfo` (in/out en ticks de timecode),
`AudioComponentChain`, `VideoClip` → `Markers` + `VideoMediaSource` → `Media` bruto y `ProxyMedia` → `Media` proxy
(`IsProxy=true`, cada `Media` con su `VideoStream` y `AudioStream`); `AudioClip` → `AudioMediaSource`
(`AudioProxy` ×2, uno por canal, apuntando al proxy) + `SecondaryContent` ×2; `ClipChannelGroupVectorSerializer`
→ `ClipChannelVectorSerializer` → `ClipChannelSerializer` ×2.
- La carpeta es el `BinProjectItem` llamado `BRUTOS`: se añade un `<Item ObjectURef=…>` por clip.
- El proxy 1280×720 declara `OverriddenFrameRect` 3840×2160 en su `VideoStream`.

## Objetos por clip en la secuencia
Secuencia `4K 00` (la primera; hay `4K 01` y `4K 02`), pista V1 y pista A1 (estéreo).
- `VideoClipTrackItem` (Start/End en ticks, `FrameRect`) → `VideoComponentChain` + `SubClip` → `VideoClip` propio
  (In/Out) con el mismo `VideoMediaSource` del MasterClip.
- `AudioClipTrackItem` (ID GUID) → `AudioComponentChain` + `SubClip` → `AudioClip` propio.
- Un `Link` agrupa vídeo y audio; la secuencia los lista en `<Links>`; cada pista en `<TrackItems>`.
- Los clips van seguidos: Start del siguiente = End del anterior.

## Campos de significado desconocido
- `ModificationState` (base64 de UTF-16 de un GUID que coincide con `ContentAndMetadataState`), `BinaryHash`,
  `FileKey`, `Markers/LastMetadataState`: hashes o claves de caché. Suposición: Premiere los recalcula si no cuadran.
- `ConformedAudioPath`/`PeakFilePath`: ficheros de picos en la carpeta de picos de Premiere; suposición: se regeneran.
- Constantes en los clips: `ImplementationID`, `DefMappingID`, los `ClassID` de cada tipo.

## Enfoque propuesto
Molde: extraer de la plantilla los objetos de un clip y de su colocación, guardarlos parametrizados
(nombre, rutas absoluta y relativa, timecode, duración, fps, resolución, canales) y clonarlos con IDs nuevos
por cada clip volcado. Verificación: abrirlo en Premiere.
