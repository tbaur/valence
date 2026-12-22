# Contributing

Bug reports, ideas, and pull requests are welcome. Please follow the [Code of Conduct](CODE_OF_CONDUCT.md).

- **To report a bug,** open an [issue](https://github.com/tbaur/valence/issues/new/choose). For a security problem, follow [SECURITY.md](SECURITY.md) instead.
- **Before a large change,** open an issue first, so we can agree on it before you do the work.
- **Don't post details of your own network.** Replace room names, addresses, MAC addresses, and link ids in issues, tests, and examples. Use placeholders such as `Zone One`, `192.168.1.x`, `02:00:00:00:00:01`, and `example.com`.

## Set up

You need Python 3.13 or newer, Node.js 24 or newer, `make`, and Git. You don't need any players.

```sh
git clone https://github.com/tbaur/valence.git
cd valence
make dev
make check
```

The backend tests use simulated players, which are in `backend/tests/fakes.py`. A comment that starts with "Seen live" describes something that a real player did, so keep that behavior when you change the simulation.

To work on the web UI, run `make run-api` and `make run-ui` in two terminals, and open http://127.0.0.1:8786. `make run-api` scans your real network for players.

| Command | What it does |
|---|---|
| `make install` | Install what Valence needs to run |
| `make dev` | Also install the development tools |
| `make format` | Format the code |
| `make lint` | Run Ruff and mypy, then ESLint, Prettier, and tsc |
| `make test` | Run both test suites and check their coverage |
| `make check` | Lint, test, and build. CI runs the same, plus the dependency audits. |
| `make audit-backend` | Check the Python packages for known vulnerabilities |
| `make lock` | Update the pinned Python packages |
| `make serve` | Build the web UI and run Valence |
| `make clean` | Remove build output and caches |

Run `make` to list all of them.

## Where things are

| Path | What it holds |
|---|---|
| `backend/app/api/` | Routes, and the checks on who can call them |
| `backend/app/play/` | What happens on a tap: reading rooms, picking the leader, grouping, playing |
| `backend/app/apple_music/` | Reading the Apple Music lists through a player |
| `backend/app/bluos/` | Calls to players, and parsing their answers |
| `backend/app/discovery/` | Finding players on the network |
| `backend/app/config/`, `state.py`, `settings.py` | The config file, the state file, and the `VALENCE_` settings |
| `frontend/src/components/` | The pages and their parts |
| `frontend/src/store/`, `hooks/`, `lib/`, `api/` | Data, React hooks, helpers, and the API client |

## What a change needs

- One change per pull request.
- Tests for new behavior. For a bug fix, a test that failed before the fix.
- A passing `make check`. Type checking is strict in both Python and TypeScript. If you have to silence a checker, do it on one line, name the rule, and say why.
- A POST for anything that plays, scans, or changes something. A GET only reads.
- Messages that say in one plain sentence what happened.
- Comments that explain why the code does something. Leave out what the code already says.
- The license header at the top of each new source file. Copy it from the file next to it.

### Keep the docs in sync

Update the document in the same pull request:

| When you change | Update |
|---|---|
| A config key | [docs/config.md](docs/config.md) and [examples/config.example.yaml](examples/config.example.yaml) |
| A `VALENCE_` setting | [docs/server.md](docs/server.md) and [.env.example](.env.example) |
| A route or its answer | [docs/api.md](docs/api.md) |
| A `valence` command | [docs/server.md](docs/server.md) |
| The Shortcut steps, or a message about a link | [docs/shortcuts.md](docs/shortcuts.md) and the Shortcuts page |
| Who can call Valence, or what it logs or stores | [SECURITY.md](SECURITY.md) |
| What a tap does, or what Valence needs to run | [README.md](README.md) |

`backend/tests/test_docs.py` fails when a setting, route, command, config key, or link message is missing from its document.

## The pull request title

Write the title as a [Conventional Commit](https://www.conventionalcommits.org), for example `fix: keep a room that answered in the group`. It becomes the release note, so write it for someone who runs Valence. The first word decides the next version, as [RELEASING.md](RELEASING.md) explains.

By contributing, you agree that your contribution is licensed under the [Apache License 2.0](LICENSE).
