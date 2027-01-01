# Making the Shortcuts

You make two kinds of Shortcut. The first one is shared, and you only make it once. It shows a notification when a tap fails. Then you make a small Shortcut for each scene or action.

The **Shortcuts** page in Valence shows the same steps with your own links in them. Open Valence at the computer's network address. If you open it at `127.0.0.1`, the links won't work on a phone.

## The shared Shortcut

Name it `Valence: Capture Notification`.

```
Receive  (any input)
Count  Characters  in  Shortcut Input
If  Count  is greater than  0
    Show Notification  Shortcut Input
End If
```

When a tap works, Valence answers with nothing, so no notification shows. When a tap fails, Valence answers with one line of text, and this Shortcut shows it.

## One Shortcut for each scene or action

```
Get Contents of URL  <the link>   Method: POST
Run Shortcut  Valence: Capture Notification
```

1. In Valence, open Playlists, Albums, Stations, or Grouping, and copy the link with the button with two squares next to the scene or action.
2. In Shortcuts, make a new Shortcut and add **Get Contents of URL**. Paste the link, tap **Show More**, and set the method to **POST**. Leave the headers and the request body empty.
3. Add **Run Shortcut** and pick `Valence: Capture Notification`. It gets the answer as its input.
4. Give the Shortcut a name. Siri and the Home Screen use that name.

The first time you run it, iOS asks whether Shortcuts may connect to that address. Allow it.

For the next scene, duplicate the Shortcut and change the link and the name.

**To use an NFC tag,** open Automation in Shortcuts, make a new automation that starts with **NFC**, and scan the tag. Pick your Shortcut, and let it run without asking.

## What happens when you run it

If the tap works, the music starts and no notification shows.

If it fails, you get a notification with one line, such as `Winter Mix is no longer in your library.` The Activity page in Valence shows the steps of the last 25 taps.

If a room is off, the tap still works. Valence plays in the other rooms and lists the missing one on the Activity page.

To see what a failed tap looks like, change the id at the end of the link and run the Shortcut. The notification says that the link is not in the Valence config, and nothing plays.

The links only work on your home network, so a tap over cellular fails and plays nothing.

## If the notification says something else

| The notification | What to do |
|---|---|
| This link plays only when a Shortcut sends it a POST… | Set Method to POST in Get Contents of URL. |
| Not found | Part of the link is missing. Copy it again from Valence. |
| This shortcut's link is not in the Valence config. | Copy the link again from Valence. |
| Valence only answers on your home network. | Connect to your home network. If you use a VPN into it, add the VPN's range to VALENCE_ALLOWED_NETWORKS. |
| Valence ignored this request because it came from another website. | Run the link from the Shortcut, not from a web page. |
| Valence does not know this address. Add its name to VALENCE_ALLOWED_HOSTS and restart. | Add the name in the link to that setting, or use the computer's address in the link. |
| Valence does not know this reverse proxy. Add its address to VALENCE_TRUSTED_PROXIES and restart. | Add the address of the computer that the proxy runs on to that setting. |
| *Nothing shows when a tap fails* | In the shared Shortcut, make sure that Count reads Shortcut Input. |

## Ids

The link in a Shortcut ends with the id of the scene, so don't change that id. You can rename the scene, or rename the playlist or album in Apple Music, and the Shortcut still works. To play different music from the same Shortcut, change the scene's `source` in the config and keep the id.
