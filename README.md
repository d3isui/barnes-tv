<p align="center"><picture>
  <source media="(prefers-color-scheme: dark)" srcset="web/brand/wordmark.png">
  <img src="docs/wordmark-light-mode.png" alt="Bumperline" width="460">
</picture></p>

# Bumperline 📺

**Turn your YouTube vids and Jellyfin/Emby/Plex library into 24/7 cable TV.**

Bumperline runs next to Jellyfin, Emby or Plex (or all three at once) and turns your
movies and shows into real, always-on TV channels: Saturday morning cartoons, a sitcom channel, Japanese TV, a movie channel, whatever you like.
Every channel has a real schedule, so when you tune in you land in the middle of whatever is "on", complete with
commercial breaks, station bumpers, a channel logo in the corner and a scrolling guide channel like the old cable boxes.

Watch in **Jellyfin's, Emby's or Plex's Live TV**, in a **browser**, on a **Chromecast** with your phone as the
remote, or with the **Google TV / Android TV app** and your TV remote. It runs on **Windows and Linux** and can use the
ffmpeg that already comes with Jellyfin.

<p align="center"><b><a href="GUIDE.md">📖 Read the User Guide</a></b> · <a href="#quick-start">Quick start</a> · <a href="#screenshots">Screenshots</a></p>

---

## Highlights

**📅 Real TV scheduling**
- Unlimited channels built from any mix of libraries, genres, collections, shows, playlists, tags or networks, with
  anything you want left out.
- **Jellyfin, Emby and Plex**: connect one or all three, and mix shows from all of them on the same channel.
- **YouTube too**: add a video, a playlist or a whole YouTube channel to any channel. It streams straight from
  YouTube, with no downloads and no YouTube ads.
- Shuffle, classic reruns, in order or pure random, and the same show never airs twice in a row.
- Programs start on the hour or half hour if you like, with filler and "Up Next" cards in the gaps.
- **Time slots** put a show on at set times ("The Simpsons, weeknights at 8"), picking up with the next episode.
- **Marathons** run one show back to back for up to 24 hours.
- **Programming blocks** (optional, advanced): repeating sequences like "1 episode of one show, a promo, 2 cartoons",
  shows rotating in lockstep, and whole broadcast days written as YAML files you can import, export and keep in git.
- **Airtime balancing** keeps a 300-episode show from drowning out a 10-episode one, with a pie chart of what each
  channel is made of.

**📢 Commercials and bumpers**
- Shows pause for commercial breaks from your own ad library and pick up at the exact frame they left off, snapping to
  chapter marks for natural act breaks.
- Drop in hour-long commercial compilations as they are: the separate ads are found automatically.
- 60+ built-in bumpers in a deadpan late-night style ("and now, back to {show}."), some that quote the local weather,
  plus your own text or video bumpers.

**📺 On screen**
- A channel logo ("bug") and a clock in any corner, with one-click styles from Japanese broadcast to VCR 7-segment.
- An "Up next" banner, burned-in subtitles, per-channel audio language and loudness leveling.
- A **guide channel** with a scrolling grid of every channel and a "Now On" spotlight.
- A **weather channel** with current conditions, forecasts, radar loops you can zoom in or out, future radar and
  severe weather alerts.
- Sleep channels that turn the screen black while the sound plays on.
- **Music channels** with music-video-style corner credits (artist, "title", album, label) and a Now Playing / Up Next ticker.
- 33 music visualizers: 17 GPU showpieces (nebula, aurora, hyperspace, event horizon, fractal bloom…) and 16 classics (spectrum bars, VU meters, fire…), smooth on TV boxes, switchable on each TV, with auto-cycle.

**📡 Watch anywhere**
- Jellyfin and Emby Live TV with a full program guide (M3U + XMLTV), or HDHomeRun emulation for Plex and Channels DVR.
- A browser TV with channel surfing, a guide and static between channels.
- Chromecast casting with a phone remote, and a TV app for Google TV / Android TV.
- **Profiles** with a "Who's watching?" screen: pictures, PINs or passwords, hidden channels, Kids profiles and a Guest profile.
- A channel lock with kids channels that stay watchable.

**🎨 Make it yours**
- 19 station themes, from Retro Cable to Synthwave to Newsroom and Saturday Morning, plus a theme builder.
- 29 bundled fonts, or bring your own.
- Rebrand the whole station with your own name and logos, all the way into the TV app.
- Share channels as a file: export one, and anyone can import it (YouTube channels work on any server).
- One-click backups (daily or weekly, optionally to a NAS) and restore, to undo a change or move to a new computer.
- Updates itself from GitHub (with one-click roll back), and keeps the TV app up to date on every TV.

**⚡ Runs light**
- A channel only encodes while someone watches, and viewers share one stream.
- Hardware encoding with NVENC, QSV, AMF, VAAPI or VideoToolbox, or CPU encoding anywhere.
- Saving changes is instant, and startup never waits on your library.

---

## Screenshots

<p align="center"><img src="docs/screenshots/guide-channel.jpg" alt="The scrolling guide channel" width="860"><br>
<sub><b>The guide channel</b>: a scrolling, cable-style listing of every channel with a "now on" spotlight.</sub></p>

| | |
|---|---|
| <img src="docs/screenshots/tv-watching.jpg" alt="Watching a channel"><br><sub><b>Watching</b> in a browser or the TV app: channel bug, clock and the now/next banner.</sub> | <img src="docs/screenshots/tv-guide.jpg" alt="The on-screen guide"><br><sub><b>The on-screen guide</b>: what's on now and next on every channel, driven by the TV remote.</sub> |
| <img src="docs/screenshots/weather-radar.jpg" alt="Weather channel radar"><br><sub><b>The weather channel</b>: local radar looping over a street map, with a crawl along the bottom.</sub> | <img src="docs/screenshots/weather-forecast.jpg" alt="Weather channel 7-day forecast"><br><sub>Current conditions, the next 12 hours, a 7-day forecast, sun &amp; moon and weather alerts.</sub> |
| <img src="docs/screenshots/weather-future-radar.jpg" alt="Future radar"><br><sub><b>Future radar</b> (US): the next three hours of forecast radar.</sub> | <img src="docs/screenshots/upnext-and-bumper.jpg" alt="Up Next card and a bumper"><br><sub><b>"Up Next" cards and bumpers</b> between shows and around commercial breaks.</sub> |

<p align="center"><img src="docs/screenshots/themes.jpg" alt="Eight of the built-in themes" width="860"><br>
<img src="docs/screenshots/themes-new.jpg" alt="Six more themes: Streamline, Newsroom, Saturday Morning, TV Listings, Neon Diner and Desktop '95" width="860"><br>
<img src="docs/screenshots/themes-desktop.jpg" alt="Desktop '01 and Desktop '09" width="860"><br>
<img src="docs/screenshots/theme-horizon2040.jpg" alt="Horizon 2040" width="860"><br>
<img src="docs/screenshots/theme-expedition94.jpg" alt="Planet Expedition '94" width="860"><br>
<sub><b>Themes</b>: the same guide in 18 of the 23 built-in looks. Or build your own.</sub></p>

**Admin page**

| | |
|---|---|
| <img src="docs/screenshots/admin-channels.png" alt="Channel list"><br><sub>Every channel at a glance, with what's on now, who's watching and a search.</sub> | <img src="docs/screenshots/admin-channel.png" alt="Channel editor"><br><sub>Editing a channel: Appearance, Scheduling, Commercials and Bumpers tabs, with a live preview.</sub> |
| <img src="docs/screenshots/admin-commercials.png" alt="Commercial compilation review"><br><sub>Long commercial compilations are split into separate ads automatically.</sub> | <img src="docs/screenshots/admin-bumpers.png" alt="Bumper library"><br><sub>60+ built-in bumpers, including ones that quote the weather.</sub> |
| <img src="docs/screenshots/tv-profiles.jpg" alt="Who's watching?"><br><sub><b>Profiles</b>: everyone picks who's watching, with their own channels, PIN and picture.</sub> | <img src="docs/screenshots/admin-profiles.png" alt="Profiles admin page"><br><sub>Set up profiles, Kids profiles and the Guest profile in the admin page.</sub> |
| <img src="docs/screenshots/admin-branding.png" alt="Branding"><br><sub>Rebrand everything with your own station name and logos.</sub> | <img src="docs/screenshots/admin-balance.png" alt="Channel pool breakdown"><br><sub>What each channel is made of, with optional airtime balancing per show.</sub> |
| <img src="docs/screenshots/admin-timeslots.png" alt="Time slots"><br><sub>Time slots: a show at set times, picking up with the next episode.</sub> | <img src="docs/screenshots/admin-marathons.png" alt="Marathons"><br><sub>Marathons: one show back to back for up to 24 hours.</sub> |

<sub>Screenshots use a demo library of made-up shows. The demo's weather map is a simplified drawing, not real map tiles.</sub>

---

## Quick start

You need **Python 3.10+**, a **Jellyfin or Emby API key** or a **Plex token** (see
[Connect your media servers](GUIDE.md#connect-your-media-servers)) and ffmpeg, which is found automatically
(Jellyfin's own copy is used if it's there).

1. Get the project onto your media server's machine (download the ZIP from GitHub, or `git clone`).
2. Start it: double-click **`start.bat`** on Windows, or run **`./start.sh`** on Linux. The first run sets everything
   up.
3. Open **http://localhost:8420**, go to **Settings → Media servers**, enter your Jellyfin, Emby and/or Plex address
   and key, and click **Test connection** and **Save settings**.
4. Optional: add your channels to Jellyfin's, Emby's or Plex's Live TV with the steps on the app's **Connect apps**
   page.
5. Back in the app, click **+ New channel**, pick what plays, and save. Tune in at `http://localhost:8420/tv`, from
   the TV app, or from your media server's Live TV.

**Docker instead?** Put [`docker-compose.yml`](docker-compose.yml) in a folder, set your time zone in it, and run
`docker compose up -d` (images for amd64 and arm64: `ghcr.io/d3isui/bumperline`). See
[Run it in Docker](GUIDE.md#run-it-in-docker).

Want it to start with Windows, survive power cuts, or reach your other devices through the firewall? The
**[User Guide](GUIDE.md#getting-started)** walks through all of it.

## Where to next

| I want to… | Read |
|---|---|
| Install it and connect Jellyfin, Emby or Plex | [Getting started](GUIDE.md#getting-started) |
| Build channels: sources, order, start times | [Building a channel](GUIDE.md#building-a-channel) |
| Put a show on at set times, or run a marathon | [Time slots](GUIDE.md#time-slots) · [Marathons](GUIDE.md#marathons) |
| Program exact sequences, or recreate a broadcast day from a file | [Programming blocks](GUIDE.md#programming-blocks-advanced) |
| Add YouTube videos, playlists or channels | [YouTube](GUIDE.md#youtube) |
| Add commercial breaks and bumpers | [Commercials tab](GUIDE.md#commercials-tab) · [The bumper library](GUIDE.md#the-bumper-library) |
| Set up the guide or weather channel | [Guide channel](GUIDE.md#the-guide-channel) · [Weather channel](GUIDE.md#the-weather-channel) |
| Watch on a TV, phone or Chromecast | [Watching](GUIDE.md#watching) |
| Give everyone their own profile | [Profiles](GUIDE.md#profiles) |
| Lock channels for the kids | [Kids channels and the channel lock](GUIDE.md#kids-channels-and-the-channel-lock) |
| Change the look, fonts or branding | [Making it yours](GUIDE.md#making-it-yours) |
| Share a channel, or add one someone made | [Sharing a channel](GUIDE.md#sharing-a-channel) |
| Back up, restore or move to a new computer | [Backup and restore](GUIDE.md#backup-and-restore) |
| Look up a setting | [Settings reference](GUIDE.md#settings-reference) |
| Fix a problem | [Troubleshooting](GUIDE.md#troubleshooting) |

## Credits

The Bumperline logo's lettering uses [DT Risya](https://www.fontspace.com/dt-risya-font-f143103) by Dryy.type
(freeware). The logo itself is an image in `web/brand`, so the font isn't bundled.

The bundled fonts in `web/fonts` are under the SIL Open Font License, except Luckiest Guy (Apache-2.0); the licence
files are in `web/fonts/licenses`: M PLUS Rounded 1c, DSEG, Inter, Bebas Neue, Orbitron, Rajdhani, Audiowide, Monoton,
VT323, Share Tech Mono, Press Start 2P, DotGothic16, Limelight, Poiret One, Josefin Sans, Atomic Age, Shrikhand,
Righteous, Fredoka, Rubik, Nunito, Outfit, Libre Franklin, Oswald, Playfair Display, Pacifico, Bungee, Courier Prime
and Luckiest Guy.

The browser player uses [mpegts.js](https://github.com/xqq/mpegts.js) (Apache-2.0), and the QR codes use
[qrcode-generator](https://github.com/kazuhikoarase/qrcode-generator) (MIT), both bundled in `web/vendor`. The US radar
colour palette comes from the [Iowa Environmental Mesonet](https://github.com/akrherz/iem) (MIT).

## License

MIT: see [LICENSE](LICENSE). Bundled fonts and libraries keep their own licenses (above).
