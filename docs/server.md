# Run it on a server

Valence can run on any computer that stays on. It is one process that serves the web UI and the API on the same port.

## Where the files go

Keep the config and the state outside the checkout. Then you can replace the checkout without losing them, and your room names stay out of the Git folder. Set the paths in `.env` at the root of the checkout, or in the environment of the service:

```sh
VALENCE_CONFIG_PATH=/home/user/valence/config.yaml
VALENCE_STATE_PATH=/home/user/valence/state.json
```

Use full paths. A relative path in `.env` starts at the checkout.

| File | What it holds | Back it up? |
|---|---|---|
| `config.yaml` | Your groups, scenes, and actions | Yes. Your Shortcuts use the ids in it. |
| `.env` | Your settings | Yes |
| `state.json` | Known players, added rooms, the last 25 taps, and the link format for albums | No. Valence writes it, and finds the players again if it's gone. |
| `state.json.lock` | Nothing. It keeps a second Valence from using the same state. | No |

Valence only reads the config when it starts. Before you restart it, run `valence check` to check your edit. To check a draft in another file, run `VALENCE_CONFIG_PATH=draft.yaml valence check`.

## Start it as a service

Run `make install build` once. The service then runs `backend/.venv/bin/valence serve`.

**Linux, with systemd.** Save this as `/etc/systemd/system/valence.service`, with your own user and paths. Then run `sudo systemctl enable --now valence`.

```ini
[Unit]
Description=Valence
After=network-online.target
Wants=network-online.target

[Service]
User=user
ExecStart=/home/user/valence/app/backend/.venv/bin/valence serve
Restart=on-failure
RestartSec=5
# The config or a setting is wrong. Trying again does not help.
RestartPreventExitStatus=2
# Valence can only write to the folder that holds state.json, and not to its own code.
ProtectSystem=strict
ProtectHome=read-only
ReadWritePaths=/home/user/valence
ReadOnlyPaths=/home/user/valence/app
# It needs no other rights, no devices, and only the network.
NoNewPrivileges=true
PrivateTmp=true
PrivateDevices=true
ProtectControlGroups=true
ProtectKernelModules=true
ProtectKernelTunables=true
RestrictSUIDSGID=true
RestrictAddressFamilies=AF_INET AF_INET6 AF_NETLINK AF_UNIX
UMask=0077

[Install]
WantedBy=multi-user.target
```

The lines from `ProtectSystem` on limit what Valence can do on the computer if somebody finds a way to misuse it. `ReadWritePaths` must be the folder that `VALENCE_STATE_PATH` is in, and `ReadOnlyPaths` must be the checkout. Keep the state file outside the checkout, as described above. If Valence can't write to the folder with the state file, it still plays, but it can't save its state, and the log says `state_not_saved`.

**macOS, with launchd.** Save this as `~/Library/LaunchAgents/com.example.valence.plist`, with your own paths. Then run `launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/com.example.valence.plist`. Valence starts when you log in.

```xml
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key><string>com.example.valence</string>
  <key>ProgramArguments</key>
  <array>
    <string>/Users/example/valence/app/backend/.venv/bin/valence</string>
    <string>serve</string>
  </array>
  <key>RunAtLoad</key><true/>
  <key>KeepAlive</key><true/>
  <key>StandardOutPath</key><string>/Users/example/valence/valence.log</string>
  <key>StandardErrorPath</key><string>/Users/example/valence/valence.log</string>
</dict>
</plist>
```

launchd restarts Valence whenever it stops, even when the config is wrong. If the web UI doesn't open, look at the log. The log file keeps growing. From time to time, delete it and restart Valence, because Valence keeps writing to the deleted file until then.

**To restart Valence** after you change the config, run `sudo systemctl restart valence` on Linux, or `launchctl kickstart -k gui/$(id -u)/com.example.valence` on macOS.

macOS may ask whether Valence can find devices on your local network. Allow it, or Valence won't find any players.

When you stop Valence, it waits up to 10 seconds for a running tap. If the config or a setting is wrong, or another Valence uses the same state file, it says so and exits with code 2. If it can't start for another reason, such as a port that is in use, it exits with code 1.

## Who can reach it

| Who should reach it | What to set |
|---|---|
| Only this computer | Nothing. This is the default. |
| Every device at home, over `http` | `VALENCE_HOST=0.0.0.0` and `VALENCE_ALLOWED_NETWORKS` |
| Devices at home, over HTTPS and with a name | `VALENCE_ALLOWED_NETWORKS`, `VALENCE_ALLOWED_HOSTS`, and a reverse proxy. Keep the default `VALENCE_HOST`. |

You can always open Valence by its address, such as `192.168.1.5`, or by a local name, such as `server`, `server.local`, or `server.lan`. Any other name must be in `VALENCE_ALLOWED_HOSTS`, or Valence answers 403. [SECURITY.md](../SECURITY.md) explains why.

### Behind nginx

```nginx
server {
    listen 443 ssl;
    server_name valence.example.com;
    # ssl_certificate and ssl_certificate_key go here.

    allow 192.168.1.0/24;
    deny all;

    location / {
        proxy_pass http://127.0.0.1:8785;
        proxy_set_header Host $http_host;
        proxy_set_header X-Forwarded-For $remote_addr;
        proxy_read_timeout 150s;
    }
}
```

```sh
VALENCE_ALLOWED_NETWORKS=192.168.1.0/24
VALENCE_ALLOWED_HOSTS=valence.example.com
```

- **Send `X-Forwarded-For`.** Valence checks that address against `VALENCE_ALLOWED_NETWORKS`. If the proxy sends no forwarding headers at all, every request seems to come from the proxy, and Valence allows it. If it sends other forwarding headers but not `X-Forwarded-For`, Valence refuses the request.
- **If the proxy runs on another machine,** put its address in `VALENCE_TRUSTED_PROXIES`, and set `VALENCE_HOST` so that the proxy can reach Valence. Your value replaces the default `127.0.0.1`, so list both if you need both. If the proxy sends forwarding headers and isn't in the list, Valence answers 403 and says so.
- **Keep the read timeout longer than a tap.** A tap can take 20 seconds to read Apple Music, and then up to `VALENCE_RUN_DEADLINE_SECONDS`.
- **Listen on IPv4 only.** Valence doesn't accept IPv6 clients, so don't add an IPv6 `listen` line.

## Settings

Every setting is optional. Set it in the environment or in `.env` at the root of the checkout. If it's in both, the environment wins. If a name starts with `VALENCE_` but isn't a setting, Valence says so when it starts, and ignores it. [.env.example](../.env.example) has all of them, ready to copy.

| Setting | Default | What it does |
|---|---|---|
| `VALENCE_HOST` | `127.0.0.1` | The address to listen on. `0.0.0.0` means every IPv4 address of this computer. |
| `VALENCE_PORT` | `8785` | The port to listen on. From 1 to 65535. |
| `VALENCE_LOG_LEVEL` | `INFO` | `DEBUG` also logs every GET request. |
| `VALENCE_CONFIG_PATH` | `config.yaml` in the checkout | Your config. |
| `VALENCE_STATE_PATH` | `state.json` in the checkout | The state file. |
| `VALENCE_STATIC_DIR` | `frontend/dist` in the checkout | The built web UI. |
| `VALENCE_ALLOWED_NETWORKS` | empty | The networks that can use Valence, as IPv4 ranges with commas between them. The computer itself always can, at `127.0.0.1`. |
| `VALENCE_ALLOWED_HOSTS` | empty | The public names that you open Valence with, with commas between them. Leave out `https://` and the port. |
| `VALENCE_TRUSTED_PROXIES` | `127.0.0.1` | The proxies that Valence accepts `X-Forwarded-For` from. |
| `VALENCE_PLAYERS` | empty | Players that a scan can't find, for example on another subnet. Write `10.0.0.10` or `10.0.0.10:11010`, with commas between them. |
| `VALENCE_DEVICE_TIMEOUT` | `3` | Seconds to wait for one call to a player. A page of an Apple Music list can take 10. From 0.5 to 30. |
| `VALENCE_RUN_DEADLINE_SECONDS` | `65` | The most seconds that a tap can take, not counting the time to read Apple Music. From 5 to 120. |
| `VALENCE_PLAY_CONFIRM_SECONDS` | `10` | Seconds to wait for a leader to start the music before Valence tries the next one. From 0.5 to 20. |
| `VALENCE_SYNC_SETTLE_SECONDS` | `6` | Seconds to wait for a room to join or leave a group. From 0.1 to 13. |
| `VALENCE_DISCOVERY_TIMEOUT` | `3` | Seconds that a network scan takes. From 1 to 30. |
| `VALENCE_SCAN_INTERVAL_SECONDS` | `600` | Seconds between background scans. From 30 to 86400. |
| `VALENCE_CATALOG_TTL_SECONDS` | `600` | How old the saved Apple Music lists can get, in seconds, before Valence reads them again. From 0 to 86400. |
| `VALENCE_MAX_XML_SIZE` | `2097152` | The largest answer that Valence accepts from a player, in bytes. From 1024 to 10485760. |
| `VALENCE_MAX_XML_DEPTH` | `20` | The deepest nesting that it accepts in an answer. From 2 to 100. |
| `VALENCE_MAX_XML_ELEMENTS` | `20000` | The most elements that it accepts in an answer. From 100 to 200000. |

`VALENCE_RUN_DEADLINE_SECONDS` must be long enough to try two leaders. If you raise the times for a leader or a room, you may have to raise it too. Valence doesn't start with a value that is too low, and it tells you the lowest one that works.

## Health checks

| Route | Answer |
|---|---|
| `GET /v1/healthz` | 200 while Valence runs, with the version |
| `GET /v1/readyz` | 200 when at least one player is known, 503 before that |

Both also answer `HEAD`. They work from any address and under any name, so a monitor in a container can use them. They don't call the players.

## The log

Valence writes one JSON object per line to standard output. Every request has an id, which is on each of its log lines and in the `x-request-id` header. The Activity page shows the id of each tap. To see one request:

```sh
journalctl -u valence -o cat | grep '"request_id": "4f1d2c3b5a69"'
```

The `run_done` line sums up a tap: the outcome, the message, the leader, and the rooms that didn't answer or join. The log has room names and addresses in it, so read it before you share it.

## Upgrade and go back

```sh
git fetch --tags
git checkout v2.1.0     # the release you want
make install build
backend/.venv/bin/valence check
```

Then restart the service. To go back, do the same with the older tag. The [changelog](../CHANGELOG.md) lists the changes in each release. If a change is marked as breaking, you have to do something, and it says what.

An older version may not be able to read a newer state file. It then renames that file to `state.json.unreadable` and finds the players again. You have to add rooms again if an action had added them.

## The `valence` command

The command is `backend/.venv/bin/valence`. To type just `valence`, link to it from a folder on your `PATH`.

| Command | What it does |
|---|---|
| `valence` or `valence serve` | Run the service |
| `valence check` | Check the config file |
| `valence check --live` | Also ask every player and Apple Music whether each scene would play. It plays nothing. A room that is off is listed, and doesn't make the check fail. |
| `valence rooms` | Scan the network and list the players. Works without a config. |
| `valence sources [--kind playlist\|album\|station]` | List the music that the players can see |
| `valence new-id` | Print a new id for a scene or action |
| `valence play <id>` / `valence action <id>` | Run a scene or an action, like a tap |

Add `-v` before the command to see the log. The exit code is 0 when the command worked, 1 when a player, a tap, or a list failed, and 2 when the config or a setting is wrong. Ctrl-C gives 130.

You can use these while the service runs. `play` and `action` hand the work to the running service, and the other commands only read.
