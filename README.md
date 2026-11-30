# Wiggy Oats Uploader

A small command-line tool that uploads and schedules videos on **my own YouTube channels**. It is a private,
single-user tool: it runs on my own computer, has no website or users, and only ever signs in to channels I own.

It uses the YouTube Data API v3 through one Google Cloud project, with a Desktop OAuth client and Python's
standard library only (no third-party packages).

## What it does

| Command | YouTube API calls | Purpose |
|---|---|---|
| `yt.py auth <name>` | OAuth 2.0 (PKCE, loopback) | one-time sign-in to one of my channels; refresh token saved locally |
| `yt.py upload <name> <video.mp4> <meta.json>` | `videos.insert` (resumable), `playlistItems.insert` | upload a finished video (Private, Unlisted, or Private + scheduled `publishAt`) and add it to that channel's playlist |
| `yt.py schedule <name> <id> "2026-12-05 18:00"` | `videos.list`, `videos.update` | set or clear the publish time of a Private video |
| `yt.py nextslot <name> "Sat 18:00"` | `channels.list`, `playlistItems.list`, `videos.list` | find the next release day with nothing else going public |
| `yt.py thumb <name> <id> <image>` | `thumbnails.set` | set a custom thumbnail |
| `yt.py list <name>` / `whoami <name>` | `channels.list`, `playlistItems.list`, `videos.list` | check my own uploads and which channel a token belongs to |
| `yt.py delete <name> <id>` | `videos.delete` | remove my own video (used when replacing a re-edited upload) |

Each channel's description footer and playlist come from a local `channels.json` (see `channels.example.json`).

## Typical day

Finished videos are rendered on my PC. A scheduled job calls `yt.py upload` for each one: about 5 to 10 uploads a day
across my channels (an explainer series uploaded as Unlisted, plus weekly scheduled episodes). Each upload costs
1,600 quota units, so the default 10,000 units a day allows only about 6.

## Data and privacy

See the [privacy policy](https://wiggyoats.github.io/wiggy-uploader/privacy.html) and [terms of service](https://wiggyoats.github.io/wiggy-uploader/terms.html). In short: tokens and all data
stay on my computer, nothing is shared, and access can be revoked at any time from
https://myaccount.google.com/permissions.

## Diagrams

- [Architecture](docs/architecture.png)
- [Upload flow](docs/upload-flow.png)

## Licence

MIT
