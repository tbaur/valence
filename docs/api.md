# API

All routes start with `/v1`. The web UI uses the same ones.

To play music, run an action, or scan the network, send a POST. A GET only reads, so a link preview or another website can't start music. If you open a play or action link in a browser, Valence answers `405` and plays nothing.

## Taps

| Route | What it does |
|---|---|
| `POST /v1/play/{id}` | Play a scene |
| `POST /v1/actions/{id}` | Run an action |
| `POST /v1/try/{kind}/{source_id}?group=` | Play a playlist, album, or station from the lists, with the default settings of a scene. Without `group`, it plays in the first group of the config. |

When a tap works, Valence answers `204` with an empty body. It sends that answer once the leader plays the new music. If you send `Accept: application/json`, it answers `200` with the [record of the tap](#a-tap).

| Status | When a tap fails |
|---|---|
| `403` | The client's address, the reverse proxy, the host name, or the website isn't allowed |
| `404` | The id, the source, or the group doesn't exist |
| `405` | The request wasn't a POST |
| `409` | Another tap is using one of these rooms, or a room is in a fixed group |
| `422` | The music isn't in the library any more, or a parameter isn't valid |
| `500` | An unexpected error, or added rooms that couldn't be saved. Look up the request id in the log. |
| `502` | A player or Apple Music answered, but didn't do what was asked |
| `503` | No player answered, or the rooms follow a player that doesn't answer |
| `504` | The tap ran out of time |

The body of a failed tap is one line of text. With `Accept: application/json` it is `{"message": "…", "code": 422, "request_id": "…"}`.

## Reads

| Route | What it returns |
|---|---|
| `GET /v1/scenes` | Each scene with its source, and any problems from the last scan and the last read of Apple Music |
| `GET /v1/groups` | Each group as it is now: who leads, who would lead the next scene, what is playing, and what each room is doing |
| `GET /v1/actions` | The actions |
| `GET /v1/config` | The groups, scenes, and actions from the config |
| `GET /v1/rooms` | The known players |
| `GET /v1/sources?kind=&q=` | Playlists, stations, and Recently Added albums. `kind` is `playlist`, `album`, or `station`. `q` searches the names. |
| `GET /v1/runs` | The last 25 taps, newest first |
| `GET /v1/healthz` | `200` with the version. Also answers `HEAD`. |
| `GET /v1/readyz` | `200` when a player is known, otherwise `503`. Also answers `HEAD`. |

`GET /v1/sources` reads the Apple Music lists again when the saved copy is old.

## Fresh reads

These ask the players or Apple Music right away. They play nothing.

| Route | What it does |
|---|---|
| `POST /v1/rooms/scan` | Scan the network, then answer like `GET /v1/rooms` |
| `POST /v1/sources/refresh` | Read the Apple Music lists again, then answer like `GET /v1/sources` |
| `POST /v1/scenes/{id}/check` | [Check](#a-check) whether a scene would play |

## What the answers contain

`/v1/scenes`, `/v1/groups`, `/v1/actions`, and `/v1/runs` answer with a list. The others answer with an object. A text field that has no value is `""`.

### A scene

| Field | Meaning |
|---|---|
| `id`, `name`, `group`, `source`, `shuffle`, `repeat`, `stop_first` | As in the [config](config.md#scenes) |
| `source_name`, `source_image` | The name and cover art in Apple Music |
| `healthy`, `problems` | Whether the scene is ready to play, and what is wrong if it isn't |
| `catalog_loaded` | `false` when Valence couldn't look for the music yet |

### A group

| Field | Meaning |
|---|---|
| `key`, `rooms`, `leaders` | As in the [config](config.md#groups) |
| `extra_rooms` | Rooms that an action added |
| `state` | `right` when the rooms are grouped as they should be, `fallback` when another room leads because the first one isn't available, `wrong` when the next scene has to change the grouping, `fixed` when a room is in a fixed group, `down` when no room can lead |
| `detail` | The reason for the state, in words |
| `leader`, `next_leader` | The room that leads now, and the one that the next scene makes the leader |
| `playing` | Whether the group is playing |
| `now_playing` | `state`, `title`, `subtitle`, `service`, and `image` of the leader's music, or `null` |
| `down` | Rooms that don't answer |
| `members` | For each room its `name`, its `role` (`leads`, `follows`, `elsewhere`, `alone`, or `down`), and a `detail` in words |

### Players and music

`/v1/rooms` answers with `rooms`. Each one has `name`, `ip`, `port`, `model`, `last_seen`, and `missing`, which is `true` when the last scan didn't find the player.

`/v1/sources` answers with these fields:

| Field | Meaning |
|---|---|
| `sources` | Each one has `kind`, `id`, `name`, `subtitle`, `category` (the list that it is in), and `image` |
| `failed_sections` | Lists that couldn't be read. Their entries are from an earlier read. |
| `cut_sections` | Lists with more than 40 pages. Some of their entries are missing. |
| `has_players` | `false` when there was no player to ask |

### A tap

| Field | Meaning |
|---|---|
| `kind`, `target_id`, `name` | `scene`, `action`, or `try`, and what was run |
| `group`, `source_kind` | Where and what a `try` played. Empty for a scene or an action. |
| `request_id`, `started_at`, `duration_ms` | The id in the log, the start time, and how long it took |
| `ok`, `message` | Whether it worked, and one sentence about it |
| `leader` | The room that plays the music |
| `down`, `left_out` | Rooms that didn't answer, and rooms that answered but didn't join |
| `steps` | What Valence did, in order |

### A check

| Field | Meaning |
|---|---|
| `ok`, `problems` | Whether the scene would play, and why not |
| `notes` | Rooms that the scene would leave out |
| `group` | The [group](#a-group) as it is now |

## Headers

Every answer has an `x-request-id` header. The same id is on each log line of that request.

You don't need any special headers to call the API from a script:

```sh
curl -X POST http://192.168.1.5:8785/v1/play/u5575cnu
```
