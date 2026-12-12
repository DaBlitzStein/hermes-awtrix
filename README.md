# awtrix

Cuatro herramientas para mandar mensajes y apps fijas a un reloj AWTRIX NG
(Ulanzi TC001/TC002), por HTTP o por MQTT, y para leer su estado.

Habla solo la API v1 de NG. Las rutas de AWTRIX 3 no se traducen: cuando llega un
404 o un 422, el mensaje de error dice qué ruta o qué clave ha fallado, en vez de
dejar un fallo mudo.

## Herramientas

| Herramienta | Qué hace | HTTP | MQTT |
|---|---|---|---|
| `awtrix_notify` | Aviso efímero que interrumpe la rotación | `POST /api/v1/notifications` | `<prefijo>/cmd/notify` |
| `awtrix_app` | App fija que entra en la rotación, o la borra | `PUT /api/v1/apps/pushed/<n>` · `DELETE /api/v1/apps/<n>` | `cmd/apps/pushed/<n>` (vacío borra) |
| `awtrix_control` | Encendido, brillo, overlay, siguiente/anterior, cambiar app, descartar aviso, reiniciar | `/api/v1/display`, `/settings`, `/apps/...` | `cmd/display`, `cmd/settings`, `cmd/apps/switch` |
| `awtrix_info` | Estado del dispositivo, ajustes, capacidades o app activa | `GET /api/v1/...` | topics retenidos `state/...` |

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

- El prefijo MQTT es obligatorio. Si se deja vacío, el reloj usa su uid (la MAC)
  y desde aquí no se puede adivinar; el plugin lo rechaza en vez de publicar al
  vacío.
- TLS siempre verifica el certificado. Para un broker con certificado propio,
  se pasa la CA en `AWTRIX_MQTT_CA`; no hay interruptor para desactivar la
  verificación.
- `awtrix_info` por MQTT lee los topics retenidos (`state/device`,
  `state/settings`, `state/capabilities`, `state/apps/active`). El firmware no
  expone más lectura por MQTT: lo demás es HTTP.

## Confirmación de entrega

`awtrix_notify` y `awtrix_app` por MQTT se suscriben a `<topic>/result` antes de
publicar y esperan la respuesta del reloj. El resultado distingue las dos cosas
que importan:

- `published: true, confirmed: true` — el reloj vio el comando y contestó.
- `published: true, confirmed: false` — el broker aceptó, pero el reloj no
  contestó. Casi siempre es un topic mal escrito: NG no responde a topics que no
  reconoce.

## Pruebas

```sh
python3 tests/test_plugin.py
```

24 comprobaciones contra dos dobles locales: un servidor HTTP que registra la
petición y un broker MQTT mínimo que acepta CONNECT, SUBSCRIBE y PUBLISH, y
contesta en `<topic>/result` como hace el reloj. No hace falta ni reloj ni
broker reales.

Validación con el propio Hermes:

```sh
hermes plugins doctor ~/.hermes/profiles/development/plugins/awtrix
```

## Límites conocidos

- `awtrix_info` con `app` por HTTP usa `GET /api/v1/apps/active`; el resto son
  rutas verificadas en la documentación de NG.
- `draw` se pasa tal cual: son arrays con nombre (`["pixel",x,y,"#F00"]`), no
  los objetos con códigos de AWTRIX 3.
- Sin `AWTRIX_MQTT_TLS=1` la conexión al broker va en claro. En una LAN propia
  es aceptable; fuera de ella, no.
