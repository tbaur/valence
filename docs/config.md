# Config reference

The config is one YAML file. Valence reads it when it starts, and doesn't start if something in it is wrong. The error names the line. After you edit the file, run `valence check`, then restart Valence.

- Room names must match the names in the BluOS app exactly. `valence rooms` prints them.
- A key that Valence doesn't know is an error, so a typo is caught when Valence starts.
- YAML reads a value of only digits as a number. If an id, a name, or a room has only digits, put it in quotes.
- The file can be up to 1 MB.

## groups

A group is a set of rooms that play together.

```yaml
groups:
  house:
    leaders: [Zone One, Zone Two]
    rooms: [Zone One, Zone Two, Zone Three, Zone Four]
```

The key, `house` in this example, is the group's name in the web UI and in its address. It can have lowercase letters, digits, and hyphens, up to 40 characters, and it starts with a letter or digit. The web UI shows `group-two` as "Group two".

| Key | Required | Meaning |
|---|---|---|
| `rooms` | yes | The rooms in the group. List at least one, and each room once. A name can have up to 128 characters. |
| `leaders` | no | The rooms that should lead, in order of preference. Each one must also be in `rooms`. |

The leader is the player that plays the music and sends it to the others. Valence uses the first room that answers, in this order: the `leaders`, the other `rooms`, then any rooms that an action added. If a leader was off and comes back, the next scene uses it again.

Each player signs in to Apple Music separately. A player without Apple Music can follow, but a scene can't play if that player leads. To check a player, look for Apple Music in its menu in the BluOS app.

If a room follows a leader that is off, Valence can't move that room, because only the leader can release it. If that is true for every room that answers, the tap fails with `The rooms still follow Zone One, which is not answering.`

## scenes

A scene is a group and the music that it plays.

```yaml
scenes:
  u5575cnu:
    name: Winter Mix
    group: house
    source: { kind: playlist, id: p.AAAAAAAAAAAAA1 }
```

The key is the scene's id, and it is part of the link: `/v1/play/u5575cnu`. `valence new-id` prints a new id, which always has 8 characters. Once a Shortcut uses an id, don't change it or use it for something else.

The easiest way to write a scene is to copy it. The **Sources** page lists your playlists, stations, and Recently Added albums. Copy scene gives you a block like the one above, with a new id.

| Key | Default | Meaning |
|---|---|---|
| `name` | | The name in the web UI and in messages. Up to 80 characters. |
| `group` | | A key under `groups`. |
| `source.kind` | | `playlist`, `album`, or `station`. |
| `source.id` | | The Apple Music id. `valence sources` lists them. It stays the same when you rename a playlist or album. |
| `shuffle` | `true` for a playlist, `false` for an album | `true` or `false`. Stations ignore it. |
| `repeat` | `queue` for a playlist, `off` for an album | `queue`, `track`, or `off`. Stations ignore it. |
| `stop_first` | `never` | Which rooms to stop before the scene starts: `never`, `outside-bluos`, or `always`. `outside-bluos` stops the rooms that play AirPlay, Roon, or an input. |

Valence keeps a copy of the Apple Music lists and renews it every 10 minutes. If a scene's music isn't in the copy, Valence reads the lists again before it says that the music is gone. It does that at most every 30 seconds.

**Albums** are only listed while they are in Recently Added, but an album scene keeps working after that. Valence takes the link of an album that is listed and puts your album's id into it. It has to see one listed album first, and then it remembers the link format.

## actions

An action changes groups or stops players. It doesn't start music.

```yaml
actions:
  gxr2rnxn: { name: Add Zone Five, do: add-rooms, group: house, rooms: [Zone Five] }
  v7u4wibf: { name: Remove Zone Five, do: remove-rooms, group: house, rooms: [Zone Five] }
  s7ejwyev: { name: Stop all, do: stop-all }
  k2m4n6p8: { name: Break all, do: break-all }
```

The link is `/v1/actions/<id>`. An action and a scene can't have the same id.

| `do` | What it does |
|---|---|
| `add-rooms` | Adds rooms to a group. If the group is playing, they join right away. Otherwise they join with the next scene. |
| `remove-rooms` | Takes rooms out of the group and stops them. |
| `stop-all` | Ungroups every player that Valence knows, stops them all, and forgets the added rooms. |
| `break-all` | Ungroups every player and forgets the added rooms. Rooms that followed a leader stop, and all other players keep playing. |

**Added rooms** stay in the group through scene changes and restarts, until you run `remove-rooms`, `stop-all`, or `break-all`. You can't add a room that is already in the group's `rooms`. If one room of the group plays by itself, an added room waits for the next scene.

**When a player doesn't answer:**

- `add-rooms` fails if the group is playing and the room doesn't join. The room stays added, so the next scene includes it.
- `remove-rooms` fails if the room doesn't answer, leave, or stop. A room that was added stays added. If the room isn't in the group, nothing changes and the tap succeeds.
- `stop-all` and `break-all` skip players that don't answer, and list them on the Activity page.

`stop-all` and `break-all` fail, and keep the added rooms, in these cases:

- No player answers.
- A player doesn't stop.
- A room can't leave its group, for example because its leader is off.

**Fixed groups** from the BluOS app stay together. `stop-all` stops them, and `break-all` leaves them alone.

## What stops Valence from starting

- A YAML syntax error, or the same key twice in one place.
- A key that Valence doesn't know, a required key that is missing, or a value that isn't allowed.
- A key that YAML doesn't read as text, such as `on` or `23456789`. Put it in quotes.
- A group with no rooms, or with the same room twice.
- An id that isn't 8 characters long, has a character that `valence new-id` doesn't use, or is used twice.
- A scene or action for a group that doesn't exist.
- A leader that isn't in its group's `rooms`.
- An `add-rooms` or `remove-rooms` action with a room that is already in the group's `rooms`.
