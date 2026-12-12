---
name: awtrix-messaging
description: "Send, read and clear messages on an AWTRIX NG clock."
version: 1.0.0
author: DaBlitzStein
license: MIT
platforms: [linux, macos, windows]
metadata:
  hermes:
    tags: [awtrix, ulanzi, led-matrix, notifications, mqtt, http]
---

# AWTRIX messaging

## When to Use

Use when the user wants something shown on an AWTRIX NG clock, asks what is on
it, wants a message cleared, wants an icon for it, or asks which Hermes events
should reach it. Also use when a send fails and the firmware's rules have to be
checked.

The clock is a 32x8 LED panel on the desk. Use this skill when the user wants
something shown on it, wants to know what is on it, or wants to clean it up.

Everything goes through the `awtrix` plugin's six tools. If they are missing,
the plugin is not enabled or `AWTRIX_HOST` is unset: say so instead of guessing.

## Write a message

`awtrix_notify` is the default: it interrupts whatever is rotating, shows, and
goes away. The only required argument is `text`.

| Intent | Arguments |
|---|---|
| Short alert | `text`, `color`, `icon` |
| Keep it until dismissed | `hold: true` (and give it a `name` so you can dismiss it) |
| Time-boxed | `duration_ms: 8000` |
| Build finished | `text: "OK"`, `color: "#00FF00"`, `icon: "check"` |
| Something broke | `text: "FALLO"`, `color: "#FF4040"`, `hold: true` |

`awtrix_app` is for things that should live in the rotation: a CPU figure, a
price, a sensor. Name it (`[A-Za-z0-9_-]{1,32}`), and give it `lifetime_ms` so it
does not stay for ever.

Text on the panel: about eight characters fit comfortably. Long strings scroll,
but nobody reads a scrolling error at two metres. Put the verdict in the panel
and the detail in the chat.

## Two rules the firmware enforces

- **Colour is `textColor` on the wire.** The tool takes `color`; the plugin maps
  it. A raw `color` key answers `422 unknown field`.
- **Icons are GIF or JPEG.** A PNG is refused with `415 expected GIF or JPEG`.
  Use `awtrix_icons` with `action=generate` for a shape, or `upload` for a file.

A rejected payload is rejected whole: one unknown key shows nothing.

## Moods: the short way

Six named moods already carry colour, icon, timing and wording, so a success and a
failure look like themselves instead of like two arbitrary messages:

| Mood | Means | Stays |
|---|---|---|
| `happy` | it worked | no |
| `angry` | it failed | yes, until dismissed |
| `sad` | warning | no |
| `busy` | working | no |
| `party` | shipped, celebration | no |
| `plain` | free text | no |

Use `awtrix_mood(mood="happy", text="BUILD")` instead of hand-building a
notification when the message is a verdict. The wording lives in
`templates.json` (`{{text}}`, `{{detail}}`, `{{source}}`, `{{mood}}`), so quote the
user's phrasing when they want it changed, then edit the template:
`hermes awtrix template angry "{{source}} {{text}}"`.

A failure that stays on the panel is useful; a success that stays is clutter.
That is why `angry` holds and `happy` expires.

## Where the look is configured

Hermes's own settings editor is the source of truth for what each mood looks
like — `hermes plugins config awtrix` shows 31 fields: muted, interval, which
categories fire, and per mood the template, colour and GIF. It wins over the
JSON files, so do not edit two places.

To choose a GIF, list what the clock actually has:

```sh
hermes awtrix icons     # only .gif and .jpg count; PNG is rejected with 415
```

## Animated backgrounds

The firmware has no fire effect among its 19, so fire is a GIF: `flames` and
`confetti` are generated as multi-frame icons.

```
awtrix_icons(action="generate", shape="flames", frames=10, delay_ms=70)
```

Used as a background with `icon_mode: fixed` and `text_in_front: true`, the
text sits over the fire. `angry` and `party` already ship that way. Keep the
text white over footage; a dark colour disappears into the flames.

## Read what is on it

| Question | Call |
|---|---|
| Is it alive, battery, brightness? | `awtrix_info(what="device")` |
| What is on screen? | `awtrix_info(what="app")` |
| What apps exist? | `awtrix_info(what="apps")` |
| Which icons are installed? | `awtrix_info(what="icons")` |
| What can it play or show? | `awtrix_info(what="capabilities")` — effects, overlays, palettes, fonts |

`capabilities` is the source of truth for effect and overlay names. Do not
invent one.

## Clear it

| Want | Call |
|---|---|
| Remove the live notification | `awtrix_control(action="dismiss")` |
| Remove one by name | `awtrix_control(action="dismiss", value="check")` |
| Remove a pushed app | `awtrix_app(action="delete", name="cpu")` |
| Remove an icon | `awtrix_icons(action="delete", name="gen-check.gif")` |
| Screen off | `awtrix_control(action="power", value="false")` |

Leave the clock as you found it: dismiss what you put up, delete test apps.

## The notification menu

Which Hermes events reach the panel is the user's choice, not yours. It lives in
`/awtrix` (chat) and `hermes awtrix` (shell):

```
awtrix list                     menu with a checkbox per category
awtrix on attention             approvals and human-input prompts
awtrix off tools                tool calls are noisy; off by default
awtrix set attention color=#FF0000 icon=alert.gif duration_ms=6000
awtrix test attention           send a sample now
awtrix mute | unmute            silence everything without losing the choices
```

Categories: `attention`, `session`, `message`, `tools`, `errors`, `kanban`,
`subagent`, `interrupt`, `compact`, `curator`. Only `attention` is on by
default. Changes apply immediately; no restart.

Do not turn `tools` on without being asked: it is one message per tool call.

## Pitfalls

- A `404` from `/api/notify` or `/api/custom` is an AWTRIX 3 snippet. NG uses
  `/api/v1/notifications` and `/api/v1/apps/pushed/<name>`.
- Over MQTT, `published: true, confirmed: false` means the broker took it and the
  clock did not answer — almost always a misspelled topic.
- The MQTT prefix may be the device uid (twelve digits). Read it from
  `awtrix_info(what="settings")` if publishing seems to go nowhere.
- `sleep` really puts the panel into deep sleep. Do not test it on a clock the
  user is watching without saying so.
