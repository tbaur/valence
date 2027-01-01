# Security

## Report a problem

Please don't open a public issue. Use [private vulnerability reporting](https://github.com/tbaur/valence/security/advisories/new), and say what you found, how to reproduce it, and what someone could do with it. One person maintains Valence, so an answer can take a few days.

Only the latest release gets security fixes.

## Who can use Valence

BluOS players have no password, so anyone on your network can already play, stop, and regroup them. Valence can't change that. These limits keep Valence from giving access to anyone else:

- By default, Valence only listens on the computer that it runs on. `VALENCE_HOST` changes that.
- It only answers that computer and the networks in `VALENCE_ALLOWED_NETWORKS`.
- Behind a reverse proxy, it checks the address that the proxy sends in `X-Forwarded-For`. It only uses that header if the proxy is in `VALENCE_TRUSTED_PROXIES`. If a trusted proxy sends other forwarding headers without this one, Valence refuses the request. It also refuses every request with forwarding headers from a proxy that isn't in that list.
- The health checks, `/v1/healthz` and `/v1/readyz`, answer any address. They only return the version and whether a player is known.

There is no sign-in. Anyone on an allowed network can play music and read the room names, their addresses, and the last 25 taps. **Don't open Valence to the internet.**

## Requests from other websites

A website that you visit at home could try to reach Valence through your browser. Valence prevents that:

- It refuses a POST that comes from another website. Browsers say where a request comes from in the `Sec-Fetch-Site` or `Origin` header.
- A GET never plays music, changes a group, or scans the network. It can make Valence read the Apple Music lists again, but only when the saved copy is old.
- It refuses a request for a host name that it doesn't know, because a website can point its own name at a computer in your home. Addresses and local names such as `server.local` always work. Any other name must be in `VALENCE_ALLOWED_HOSTS`.
- Other websites can't show Valence in a frame, so they can't trick you into clicking a button in it.

## Calls to players

- Valence only calls private IPv4 addresses, and it only sends commands to players that answered a scan or are in `VALENCE_PLAYERS`.
- It only sends play links that a player listed. The one exception is an album that is no longer in Recently Added. For that, Valence puts the album id from your config into the link format that it saw for another album.
- Every call has a time limit. Valence refuses an answer that is too large, too deeply nested, compressed, or has a DOCTYPE. A scan stops at 256 players. A name or a title from a player is cut at 500 characters.

## What Valence stores

- `state.json` holds room names, addresses, and the last 25 taps. Only the user that runs Valence can read it.
- The log has room names and addresses, so read it before you share it. Links are logged without user names, passwords, or query strings.
- Valence never sees your Apple account, because the players sign in to Apple Music themselves. The web UI loads cover art directly from the music service.

## Dependencies

- Every Python and npm package is pinned to one version and checked against its hash.
- CI checks the packages for known vulnerabilities on every change and once a week. CodeQL scans the code.
- GitHub Actions are pinned to commits, and each workflow gets only the permissions that it needs.
