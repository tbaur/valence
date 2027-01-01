# Troubleshooting

Start with `valence check --live`. It asks every player and Apple Music whether each scene would play, and says what is wrong. The **Activity** page shows the steps of the last 25 taps.

## No players are found

Run `valence rooms` to see which players Valence can find. If it lists none, check these:

- **The network.** Valence finds players with broadcasts, which don't leave the subnet. If the players are on another subnet or VLAN, list their addresses in `VALENCE_PLAYERS`. The BluOS app shows them under Help, Diagnostics.
- **The firewall.** The computer must accept UDP port 11430, and be able to reach TCP port 11000 on the players. Players with several zones also use ports 11010, 11020, and so on.
- **macOS.** Open System Settings, Privacy & Security, Local Network, and allow the app that starts Valence, such as Terminal.
- **A container.** Broadcasts don't reach a container that has its own network. Use host networking, or set `VALENCE_PLAYERS`.
- **A VPN.** A VPN on the computer can send traffic for your home network somewhere else. Turn it off to test.

While no player answers, Valence looks again every 30 seconds.

## One room is missing

- The name in the config must match the name in the BluOS app exactly. `valence rooms` prints the names.
- `(missing)` means that the last scan didn't find the player. Check that it has power. Until it's back, Valence leaves it out and plays the rest.
- If two players have the same name, Valence can't tell which one you mean. Rename one in the BluOS app.
- Valence forgets a player that isn't in the config after 30 days without an answer, or sooner if it knows more than 256 players.

## The web UI does not open

| What you see | What to do |
|---|---|
| The browser can't connect | By default, Valence only listens on its own computer. Set `VALENCE_HOST`. See [Who can reach it](server.md#who-can-reach-it). |
| `Valence only answers on your home network.` | Add your device's network to `VALENCE_ALLOWED_NETWORKS`. If you use a reverse proxy, check that it sends `X-Forwarded-For`. |
| `Valence does not know this address.` | Add the name in the address bar to `VALENCE_ALLOWED_HOSTS`, and restart Valence. |
| `Valence does not know this reverse proxy.` | Add the address of the computer that the proxy runs on to `VALENCE_TRUSTED_PROXIES`, and restart Valence. |
| `The web UI is not built.` | Run `make build`, then reload the page. |
| `Valence was updated. Reload this page.` | The page was open during an upgrade. Reload it. |

## A tap fails

The notification and the Activity page show the message.

| Message | What it means |
|---|---|
| `… is no longer in your library.` | The playlist was deleted, or its id in the config is wrong. Copy it again from the Sources page. |
| `Valence could not read Apple Music from the players.` | None of the players could list the music. Open Apple Music in the BluOS app on a leader, and sign in again if it asks. |
| `… is not in the part of the list that was read.` | Valence reads up to 40 pages of a list. Your list has more than 40 pages, and the music wasn't in the part that it read. |
| `… did not start playing.` | The music didn't start on the leader, or on the next one that Valence tried. Try the same music in the BluOS app. |
| `No room in the group answered.` | Every room in the group is off, or the addresses changed. Press Find players on the group's page. |
| `The rooms still follow …, which is not answering.` | Only the player that leads a group can release the others, and it doesn't answer. Turn it back on, or restart the players that follow it. |
| `… is in a fixed group.` | Release the group in the BluOS app. |
| `Another tap is using one of these rooms.` | Wait for the first tap to finish. |
| `… did not leave its group.` | The player that leads the group didn't release this room, or the room was slow to leave. Check that the leading player is on, then try again. |
| `… did not stop.` | Valence told the player to stop twice, and it still plays or doesn't answer. Stop it in the BluOS app. |
| `Valence ran out of time talking to the players.` | The players answer slowly. Check the Wi-Fi signal of the rooms that are listed in the steps of that tap. |

For messages about the link itself, see [docs/shortcuts.md](shortcuts.md#if-the-notification-says-something-else).

## Taps are slow

The first tap after a room goes off can take about 10 seconds longer, because Valence looks for the room again. After that, each tap waits up to 3 seconds for it. If a room will be off for a long time, take it out of the group in the config. Players also need a few seconds to join a group, so a tap that changes the grouping takes longer than one that doesn't.

## Ask for help

Open an [issue](https://github.com/tbaur/valence/issues/new/choose) with the version, the player models, and the log lines of one failed tap. [The log](server.md#the-log) explains how to find them. Replace room names, addresses, and link ids before you post.
