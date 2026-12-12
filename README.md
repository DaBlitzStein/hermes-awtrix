# awtrix

Control completo de un reloj AWTRIX NG (Ulanzi TC001/TC002) desde Hermes: avisos
que permanecen o caducan, apps fijas, efectos, paletas, gráficos, barras de
progreso, dibujo, sonido, indicadores, luz ambiental, brillo e iconos.

Habla solo la API v1 de NG. Las rutas de AWTRIX 3 no se traducen: un 404 o un 422
llega con el campo culpable, en vez de un fallo mudo.

## Herramientas

| Herramienta | Qué hace |
|---|---|
| `awtrix_notify` | Aviso efímero. `hold: true` lo deja hasta descartarlo; `duration_ms` fija cuánto dura. Admite icono, color, efecto, sonido, gráfico, dibujo y `stack`. |
| `awtrix_app` | App fija en la rotación (`set`), la borra (`delete`) o reordena (`order`). Lleva todas las claves de visualización y `lifetime_ms`. |
| `awtrix_control` | `power`, `brightness`, `overlay`, `next`, `previous`, `switch`, `dismiss`, `sleep`, `reboot`, `moodlight`, `indicator`. |
| `awtrix_info` | `device`, `settings`, `capabilities`, `app`, `apps`, `icons`, `audio`. |
| `awtrix_icons` | `list`, `generate` (formas 32x8), `upload` (GIF o JPEG), `rename`, `delete`. |
| `awtrix_sound` | `play` (MP3 guardado, melodía, RTTTL, voz, radio), `stop`, `list`. |

Claves de visualización que aceptan `notify` y `app`: `text`, `text_case`,
`font`, `color` (se envía como `textColor`), `background_color`,
`text_blink_ms`, `text_fade_ms`, `text_align`, `text_offset_x`, `text_in_front`,
`icon`, `icons`, `icon_mode`, `scroll`, `palette`, `palette_blend`,
`palette_span`, `palette_speed`, `effect`, `effect_speed`, `overlay`, `draw`,
`bar_chart`, `chart_color`, `chart_autoscale`, `progress`, `progress_color`,
`progress_track_color`, `lifetime_ms`, `lifetime_expiry`.

`palette` acepta un nombre (`Lava`, `Rainbow`, …) o una lista de hasta 16 colores
separados por comas.

## Permanecer o irse

| Quieres | Pasa |
|---|---|
| Que se quede hasta descartarlo | `hold: true` |
| Que dure N milisegundos | `duration_ms: 8000` |
| Que desaparezca solo, valor del firmware | no pases ninguno de los dos |

La respuesta incluye `stays`, que dice cuál de los tres casos se ha aplicado.

## Qué eventos del sistema llegan al reloj

El plugin se suscribe a catorce eventos de Hermes y deja apagados todos menos uno.
El menú se abre en el chat con `/awtrix` y en la shell con `hermes awtrix`:

```
awtrix list                     menú con una casilla por categoría
awtrix on attention             aprobaciones y peticiones al humano
awtrix off tools                llamadas a herramientas; ruidoso, apagado
awtrix set attention color=#FF0000 icon=alert.gif duration_ms=6000
awtrix test attention           manda una muestra ahora
awtrix mute | unmute            silencia todo sin perder la elección
```

| Categoría | Eventos | Por defecto |
|---|---|---|
| `attention` | aprobación de comando, pregunta al humano | **encendida** |
| `session` | inicio y fin de sesión | apagada |
| `message` | mensaje entrante de un canal | apagada |
| `tools` | cada llamada a herramienta | apagada |
| `errors` | error de proveedor o de API | apagada |
| `kanban` | tarea completada o bloqueada | apagada |
| `subagent` | subagente empieza o termina | apagada |
| `interrupt` | turno interrumpido | apagada |
| `compact` | compresión de contexto | apagada |
| `curator` | pasada del curador | apagada |

Los cambios se aplican en el acto: los hooks se registran una vez y consultan la
configuración en cada evento. Hay un intervalo mínimo por categoría (3 s por
defecto) para que una ráfaga no inunde la matriz, y el envío va en un hilo aparte:
un reloj lento nunca frena al agente.

La configuración vive en `plugin-data/awtrix/notifications.json`.

## Estados, plantillas y webhook

Seis estados con nombre, que valen igual para la herramienta que para el webhook:

| Estado | Cuándo | Texto por defecto | Se queda |
|---|---|---|---|
| `happy` | ha salido bien | OK | no |
| `angry` | ha fallado | FALLO | **sí, hasta descartarlo** |
| `sad` | aviso | AVISO | no |
| `busy` | trabajando | TRABAJANDO | no |
| `party` | celebración, con efecto | GENIAL | no |
| `plain` | texto libre | — | no |

Cada estado vive en `plugin-data/awtrix/templates.json` con su plantilla, color,
icono, efecto y duración. En la plantilla se pueden usar `{{text}}`, `{{detail}}`,
`{{source}}` y `{{mood}}`:

```sh
hermes awtrix mood                                   # lista los estados
hermes awtrix mood angry "BUILD"                     # prueba uno
hermes awtrix template angry "{{source}} {{text}}"   # cambia la plantilla
```

Los textos se recortan a `max_chars` (20 por defecto): en la matriz caben ocho
caracteres con holgura, y un aviso largo se corta antes de salir.

### Webhook

Cualquier cosa que sepa hacer un POST puede pintar un estado, sin pasar por un
turno del agente:

```sh
curl -X POST http://127.0.0.1:18791/mood \
  -H "Authorization: Bearer $AWTRIX_WEBHOOK_TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"mood":"angry","text":"BUILD","source":"ci"}'
```

Responde `202 {"accepted":true,"mood":"angry","text":"BUILD"}`; `401` sin token,
`400` si el estado no existe. Acepta también `{"status":"fail"}` como alias de
`mood`, y las rutas `/mood`, `/awtrix/mood` y `/webhook`. `GET /health` contesta
sin token.

Variables: `AWTRIX_WEBHOOK_PORT` (0 lo apaga), `AWTRIX_WEBHOOK_BIND` (por defecto
`127.0.0.1`) y `AWTRIX_WEBHOOK_TOKEN`. **Sin token no arranca**: es preferible un
webhook apagado a uno abierto.

## Dónde se configura todo

Dos capas, y la de Hermes manda:

| Capa | Dónde | Para qué |
|---|---|---|
| Configuración de Hermes | `hermes plugins config awtrix` | lo que se toca a diario: silenciar, intervalo, categorías activas, plantilla, color e icono de cada estado |
| `templates.json` / `notifications.json` | `plugin-data/awtrix/` | los ajustes finos que el manifiesto no declara: `hold`, duración, efecto, `text_in_front`, sonido |

El editor de Hermes muestra 31 campos declarados en el manifiesto, con su valor
actual y una descripción. Lo que se escriba ahí gana sobre el JSON, así que el
editor y el CLI nunca discrepan.

Los iconos se eligen entre los GIF que ya están en el reloj:

```sh
hermes awtrix icons
```

Lista lo que hay en `/ICONS` con su tamaño. Solo valen `.gif` y `.jpg`; el
firmware rechaza PNG con `415 expected GIF or JPEG`.

## Fondos animados

El generador hace GIF de varios fotogramas, así que un fondo de llamas o de
confeti es un icono animado de 32x8 con el texto encima:

```sh
# desde el agente
awtrix_icons(action="generate", shape="flames", frames=10, delay_ms=70)
```

Luego se usa como fondo: `icon`, `icon_mode: fixed` y `text_in_front: true`. Los
estados `angry` y `party` ya vienen así —llamas y confeti— con el texto en blanco
encima. El firmware no trae un efecto de fuego entre sus 19; el fuego real es
este GIF.

Formas animadas: `flames` y `confetti`. Estáticas: `check`, `cross`, `alert`,
`heart`, `dot`, las cuatro flechas, `border` y `barsN`.

## Configuración

En el `.env` del perfil (`~/.hermes/profiles/<perfil>/.env`):

```sh
# HTTP
AWTRIX_HOST=192.0.2.10            # dirección de ejemplo; usa la de tu reloj
AWTRIX_USER=                      # solo si authEnabled está activo en el reloj
AWTRIX_PASS=

# MQTT
AWTRIX_MQTT_HOST=192.0.2.20
AWTRIX_MQTT_PORT=1883
AWTRIX_MQTT_USER=
AWTRIX_MQTT_PASS=
AWTRIX_MQTT_PREFIX=awtrixNG       # el mismo que tenga el reloj; obligatorio
AWTRIX_MQTT_TLS=0
AWTRIX_MQTT_CA=                   # ruta a la CA si el broker usa certificado propio

# http | mqtt | auto (por defecto: http si hay AWTRIX_HOST)
AWTRIX_TRANSPORT=auto
```

Reglas que aplica el plugin:

- El prefijo MQTT es obligatorio. Si se deja vacío, el reloj usa su uid y desde
  aquí no se puede adivinar; el plugin lo rechaza en vez de publicar al vacío.
- TLS siempre verifica el certificado. Para un broker con certificado propio,
  la CA va en `AWTRIX_MQTT_CA`; no hay interruptor para desactivar la
  verificación.
- `awtrix_info` por MQTT lee los topics retenidos (`state/device`,
  `state/settings`, `state/capabilities`, `state/apps/active`). Lo demás es HTTP.

## Iconos

El firmware acepta **GIF o JPEG**, no PNG: a un PNG contesta
`415 unsupportedMediaType, "expected GIF or JPEG"`.

`generate` dibuja una forma en 32x8 y la codifica como GIF89a con índice
transparente, sin dependencias. Formas: `check`, `cross`, `alert`, `heart`,
`dot`, `arrow_up`, `arrow_down`, `arrow_left`, `arrow_right`, `border`,
`bars<N>`. La respuesta trae el nombre, el tamaño y una vista previa en texto de
8 filas.

`upload` sube un GIF o JPEG propio a `/ICONS`. `list` muestra lo que hay y el
espacio usado; el almacenamiento es compartido con melodías y scripts.

## Confirmación de entrega

Por MQTT, `notify` y `app` se suscriben a `<topic>/result` antes de publicar:

- `published: true, confirmed: true` — el reloj vio el comando y contestó.
- `published: true, confirmed: false` — el broker aceptó, pero el reloj no
  contestó. Casi siempre es un topic mal escrito.

## Pruebas

```sh
python3 tests/test_plugin.py
```

Comprobaciones contra dos dobles locales: un servidor HTTP que registra la
petición y un broker MQTT mínimo que contesta en `<topic>/result` como el reloj.
Cubren rutas, payloads, `hold`, paletas, efectos, el GIF generado y los errores
de configuración. No hace falta ni reloj ni broker reales.

```sh
hermes plugins doctor ~/.hermes/profiles/development/plugins/awtrix
```

## Límites conocidos

- **Iconos: GIF o JPEG.** PNG se rechaza con 415.
- `draw` se pasa tal cual: arrays con nombre (`["pixel",x,y,"#F00"]`), no los
  objetos con códigos de AWTRIX 3.
- La app activa se lee de `device.currentApp`: `GET /api/v1/apps/active` no
  existe (solo `PUT`).
- Reordenar la rotación (`order`) y la gestión de iconos son solo HTTP.
- Sin `AWTRIX_MQTT_TLS=1` la conexión al broker va en claro. En una LAN propia es
  aceptable; fuera de ella, no.
