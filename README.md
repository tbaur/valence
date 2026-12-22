# Valence

[![Tests](https://github.com/tbaur/valence/actions/workflows/test.yml/badge.svg?branch=main)](https://github.com/tbaur/valence/actions/workflows/test.yml?query=branch%3Amain)
[![CodeQL](https://github.com/tbaur/valence/actions/workflows/codeql.yml/badge.svg?branch=main)](https://github.com/tbaur/valence/actions/workflows/codeql.yml?query=branch%3Amain)
[![Release](https://img.shields.io/github/v/release/tbaur/valence)](https://github.com/tbaur/valence/releases/latest)
[![License](https://img.shields.io/badge/license-Apache%202.0-blue.svg)](LICENSE)
[![Python](https://img.shields.io/badge/python-3.13%2B-blue.svg)](https://www.python.org/downloads/)
[![Node](https://img.shields.io/badge/node-24%2B-green.svg)](https://nodejs.org/)
[![TypeScript](https://img.shields.io/badge/TypeScript-strict-blue.svg)](https://www.typescriptlang.org/)
[![mypy](https://img.shields.io/badge/mypy-strict-blue.svg)](https://mypy-lang.org/)

Play Apple Music on a group of BluOS players with one tap on your iPhone.

**Why Valence?** You can build this with Shortcuts alone, but it's painful. Each Shortcut has to call every player, group the rooms, start the right music, and cope with a player that's off. That takes dozens of steps, and you do it again for every playlist. With Valence, your Shortcut calls one link.

You describe a scene in a config file: which rooms, and which playlist, album, or station. A room is a player, under the name that it has in the BluOS app. Each scene gets a link, and an Apple Shortcut calls that link. When you run the Shortcut, Valence groups the rooms and starts the music. You can run it from the Home Screen, with Siri, or from an NFC tag. These documents call each run a tap, however you start it.

![The Valence web UI for a group: what is playing, which player is the primary, which players follow it, and the scenes for that group](docs/images/group.png)

## What it does

- **Plays scenes.** Each scene has its own link, so you can make a Shortcut for each one.
- **Keeps going when a player is off.** If the player that should lead the group doesn't answer, the next one leads. Other rooms that don't answer are left out, and the rest play.
- **Tells you when a tap fails.** Valence waits for the music to start before it answers. If it can't start the music, your phone shows a notification that says why.
- **Changes groups without playing anything.** Actions stop all players, ungroup them, or add and remove rooms.
- **Has a web UI.** You can see what is playing, look through the last 25 taps, try a playlist before you make it a scene, and copy the links for your Shortcuts.

Valence runs on your own network, and its config is one YAML file. It needs no database, Valence account, or cloud service.

## What you need

- BluOS players, such as Bluesound or NAD. Sign in to Apple Music on each player that may lead a group.
- A computer that stays on, on the same network as the players, with macOS or Linux
- Python 3.13 or newer, Node.js 24 or newer, `make`, and Git
- An iPhone, iPad, or Mac with the Shortcuts app

## Set it up

**1. Install Valence and list your rooms.**

```sh
git clone https://github.com/tbaur/valence.git
cd valence
make install
backend/.venv/bin/valence rooms
```

If your Python has another name, use `make install PYTHON=python3.14`. If no players are listed, see [Troubleshooting](docs/troubleshooting.md#no-players-are-found).

**2. Write the config.** Start from the example.

```sh
cp examples/config.example.yaml config.yaml
```

Replace the room names with your own, spelled exactly as `valence rooms` prints them. The music in the example is made up, so delete the example scenes but keep the `scenes:` line. The actions are optional, so delete the ones that you don't want. Then check the file:

```sh
backend/.venv/bin/valence check
```

**3. Open it to your network.** By default, Valence only answers the computer that it runs on. To use it from your phone, copy `.env.example` to `.env` and set these two values. Use the range of your own network, which is often `192.168.1.0/24`.

```sh
VALENCE_HOST=0.0.0.0
VALENCE_ALLOWED_NETWORKS=192.168.1.0/24
```

Start Valence, and open `http://<the computer's address>:8785` on any device at home.

```sh
make serve
```

**4. Make a scene.** On the **Sources** page, press Play to try a playlist, then press the button with two squares to copy it as a scene. Paste what you copied under `scenes:` in the config, and restart Valence.

**5. Make the Shortcut.** The **Shortcuts** page shows the steps with your own links in them. You can also read them in [docs/shortcuts.md](docs/shortcuts.md).

`make serve` stops when you close the terminal. To keep Valence running, see [Run it on a server](docs/server.md).

## What happens on a tap

1. Valence looks for the music in its saved copy of the Apple Music lists. If it isn't there, Valence reads the lists again.
2. It asks every room in the group what it is doing. Rooms that don't answer are left out.
3. It picks the leader, which is the first room that answers. It tries the group's `leaders` first, then the other rooms.
4. It groups the rooms. If a room doesn't join, Valence tries that room once more.
5. It starts the music and waits until the leader plays it. If that doesn't happen within 10 seconds, Valence tries the next leader.

When the music plays, Valence answers `204 No Content`. When a tap fails, it answers with an error status and one line of text, such as `Winter Mix is no longer in your library.` Valence refuses a tap while another tap is using one of the same rooms.

BluOS calls the player that leads a group the primary, and the others secondaries. The web UI uses those words. The config, the API, the log, and the messages of a tap say leader and follower.

## Limits

- **Apple Music only.** Valence can't start music from other services. They still work in the BluOS app.
- **No changes to fixed groups.** The BluOS API has no documented commands for fixed groups, so a scene fails if one of its rooms is in one. Stereo pairs and home theater groups haven't been tested.
- **IPv4 home networks only.** Players must have a private IPv4 address. If they are on another subnet, list their addresses in `VALENCE_PLAYERS`.

## Docs

- [Shortcuts](docs/shortcuts.md) — making the Shortcuts, step by step
- [Server](docs/server.md) — running as a service, HTTPS, settings, upgrades, the `valence` command
- [Troubleshooting](docs/troubleshooting.md) — what to do when something doesn't work
- [Changelog](CHANGELOG.md) — released history (generated by release-please)
- [Security](SECURITY.md)
- [Code of Conduct](CODE_OF_CONDUCT.md)
- [Releasing](RELEASING.md)
- [Contributing](CONTRIBUTING.md)

## Security

BluOS players have no password, so anyone on your network can already control them. Valence has no sign-in either. It only answers the networks that you allow, and it refuses requests that other websites send through your browser. Don't open it to the internet. That would be the same as putting your BluOS players on the internet. [SECURITY.md](SECURITY.md) has the details.

## Trademarks

Valence is an independent project. It is not affiliated with or endorsed by Lenbrook, Bluesound, NAD, or Apple. BluOS, Bluesound, and NAD are trademarks of Lenbrook Industries Limited. Apple, Apple Music, iPhone, and Siri are trademarks of Apple Inc.

## License

Copyright 2026 tbaur

Licensed under the Apache License, Version 2.0. See [LICENSE](LICENSE) file for details.
