# Bumperline: User Guide

This guide covers every feature, in the order you'll probably meet them. New here? Read [Getting started](#getting-started),
then [Building a channel](#building-a-channel). For a quick overview of what the app does, see the [README](README.md).

**Contents**

- [Getting started](#getting-started)
  - [What you need](#what-you-need)
  - [Install and start](#install-and-start)
  - [Start automatically with Windows](#start-automatically-with-windows)
  - [Connect your media servers](#connect-your-media-servers)
  - [Watch in Jellyfin, Emby or Plex](#watch-in-jellyfin-emby-or-plex)
  - [Find your way around the admin page](#find-your-way-around-the-admin-page)
- [Building a channel](#building-a-channel)
  - [The channel list](#the-channel-list)
  - [The channel editor](#the-channel-editor)
  - [Appearance tab](#appearance-tab)
  - [Scheduling tab](#scheduling-tab)
  - [Balancing shows](#balancing-shows)
  - [Time slots](#time-slots)
  - [Marathons](#marathons)
  - [Programming blocks (advanced)](#programming-blocks-advanced)
  - [The live schedule](#the-live-schedule)
  - [Commercials tab](#commercials-tab)
  - [Bumpers tab](#bumpers-tab)
  - [Music channels](#music-channels)
  - [Sharing a channel](#sharing-a-channel)
  - [Channel recipes](#channel-recipes)
- [YouTube](#youtube)
  - [Smooth YouTube playback](#smooth-youtube-playback)
- [The bumper library](#the-bumper-library)
- [The guide channel](#the-guide-channel)
- [The weather channel](#the-weather-channel)
- [Subtitles](#subtitles)
- [Watching](#watching)
  - [In Jellyfin and other apps](#in-jellyfin-and-other-apps)
  - [In a browser](#in-a-browser)
  - [Picking subtitles and skipping](#picking-subtitles-and-skipping)
  - [Screen off and sleep channels](#screen-off-and-sleep-channels)
  - [Phone remote](#phone-remote)
  - [Casting to a Chromecast](#casting-to-a-chromecast)
  - [TV app for Google TV and Android TV](#tv-app-for-google-tv-and-android-tv)
- [Profiles](#profiles)
  - [Setting up profiles](#setting-up-profiles)
  - [Choosing a profile on the TV](#choosing-a-profile-on-the-tv)
  - [Adding and editing your own profile](#adding-and-editing-your-own-profile)
  - [Kids profiles](#kids-profiles)
  - [The Guest profile](#the-guest-profile)
- [Kids channels and the channel lock](#kids-channels-and-the-channel-lock)
- [Making it yours](#making-it-yours)
  - [Themes](#themes)
  - [Theme builder](#theme-builder)
  - [Fonts](#fonts)
  - [Branding](#branding)
- [Settings reference](#settings-reference)
- [Backup and restore](#backup-and-restore)
- [Performance](#performance)
- [How it works](#how-it-works)
- [Troubleshooting](#troubleshooting)
- [Known limitations](#known-limitations)

---

## Getting started

### What you need

| | |
|---|---|
| **Python 3.10+** (or [Docker](#run-it-in-docker)) | Windows: `winget install Python.Python.3.12`, or get it from python.org (tick "Add to PATH"). Linux: usually already installed. Install `python3-venv` if needed. |
| **ffmpeg** | Found automatically. It looks for **Jellyfin's own ffmpeg** first (`C:\Program Files\Jellyfin\Server\ffmpeg.exe` or `/usr/lib/jellyfin-ffmpeg/ffmpeg`), then for any ffmpeg on your PATH. |
| **Pillow, PyChromecast, yt-dlp, Deno** | Installed automatically by the start script (yt-dlp and Deno are only used for [YouTube](#youtube)). |
| **A Jellyfin API key** | Create one in Jellyfin: **Dashboard → API Keys → +**. |

It's easiest to run it on the same machine as Jellyfin, but it doesn't have to be. By default it streams media
from Jellyfin over HTTP, so it works from any machine that can reach Jellyfin.

### Install and start

**Windows**

1. Copy the project folder to the Jellyfin box, for example `C:\JellyfinBroadcast`.
2. Double-click **`start.bat`**. The first run creates a private Python environment and installs what it needs. Later
   runs only reinstall packages when `requirements.txt` has changed.
3. Open **http://localhost:8420** and go to **Settings**. Enter your Jellyfin URL (`http://localhost:8096`) and the
   API key, then click **Test connection** and **Save settings**.

**Linux**

```bash
./start.sh                       # or: python3 broadcast.py --port 8420 --data ./data
```

To run it as a service, see `scripts/jellyfin-broadcast.service`.

**Command-line options** (both systems): `--port 8420`, `--data <folder>` (where settings and schedules are kept) and
`--host 0.0.0.0`.

### Start automatically with Windows

Run this from an **administrator** PowerShell in the project folder:

```powershell
powershell -ExecutionPolicy Bypass -File scripts\install-windows-startup.ps1
```

It registers a hidden startup task and opens Windows Firewall for devices on your local network, whatever network type
Windows thinks it is. It also removes any firewall "block" rules for Python left over from an earlier "allow this app?"
prompt, because those override every allow rule. At the end it prints the addresses to use from your other devices.
If you skip this, Windows Firewall will ask the first time instead.

- The task starts at boot, before anyone signs in, and restarts the server if it ever quits.
- To stop it by hand, use **End** on the "Bumperline" task in Task Scheduler: that stops the server and all
  its ffmpeg processes. **Run** starts it again.
- After installing it, close any `start.bat` window: only one copy can use port 8420.
- To ride out power cuts, set the PC's BIOS/UEFI option **Restore on AC power loss** (also called *After power
  failure* or *AC back*) to **Power On**, and set Windows **Sleep** to **Never**.
- `-Check` shows whether the server is running and how the firewall is set up (it changes nothing).
- `-AnyAddress` also allows connections from outside your network, for example over a VPN.
- `-Uninstall` removes the task and its firewall rules.
- The task runs as the SYSTEM account. If you use direct media access with network shares, use UNC paths
  (`\\server\share`), not mapped drive letters.

### Run it in Docker

Bumperline comes as a Docker image for regular PCs and servers (amd64) and ARM machines like a Raspberry Pi 4 or 5
(arm64): `ghcr.io/d3isui/bumperline`. It has everything inside: ffmpeg (with hardware encoding support), the YouTube
tools, and Java for building the TV app.

1. Make a folder for it and put [`docker-compose.yml`](docker-compose.yml) from this repository in it.
2. In that file, set `TZ` to your time zone (the guide and schedules run on it).
3. Run `docker compose up -d`, then open **http://&lt;that machine&gt;:8420** and carry on with
   [Connect your media servers](#connect-your-media-servers).

Everything Bumperline keeps is in the `data` folder next to `docker-compose.yml` (the container's `/data`): settings,
channels, logos, backups, the TV app it builds, the app's signing key and the TV app's build tools. Back that folder
up and you can replace the container at will.

**Updating.** Settings → Updates still tells you when there's a new version, but installs it the Docker way: run
`docker compose pull && docker compose up -d` (a tool like Watchtower can do that for you). Building the image
yourself instead? From a copy of the repository: `git pull && docker compose up -d --build`.

**Networking.** The compose file uses host networking (`network_mode: host`). That way the server finds the
Chromecasts on your network, and the addresses it hands to Jellyfin, Plex and your TVs are the machine's own. Docker
on Linux supports it; Docker Desktop on Windows and Mac does from version 4.34, once you turn it on under Settings →
Resources → Network. Without host networking, publish the port instead (`ports: ["8420:8420"]`) and tell the
server its address with `BUMPERLINE_URL=http://<machine's address>:8420` (or **Settings → Server address**):
inside the container it can't see it. Casting then can't find Chromecasts by itself.

**Settings for the container** (`environment:` in the compose file):

| Variable | What it does |
| --- | --- |
| `TZ` | Your time zone, e.g. `America/Chicago`. |
| `BUMPERLINE_URL` | How other devices reach this server, e.g. `http://192.168.1.10:8420`. Not needed with host networking. |
| `BUMPERLINE_PORT` | Another port than 8420. |

**Your data folder's owner.** The container runs as user 1000. If your `data` folder belongs to someone else, either
give it to 1000 (`sudo chown -R 1000:1000 data`) or set `user: "<uid>:<gid>"` in the compose file to its owner. If the
container can't write there, its log says so and how to fix it.

**Media files.** With the usual **stream** media access, nothing else is needed: Bumperline gets everything from
Jellyfin, Emby or Plex over the network. For **direct** media access, mount your media folders into the container
(read-only is fine, e.g. `- /mnt/media:/mnt/media:ro`), ideally at the same paths your media server uses. Otherwise
add path mappings (**Settings → Media access & tools**, see the [Settings reference](#settings-reference)).

**Hardware encoding.** For Intel or AMD graphics (VAAPI, Quick Sync), pass the GPU in with `devices: ["/dev/dri:/dev/dri"]`
and add the host's `video` and `render` groups by number under `group_add` (`getent group video render` shows them).
For NVIDIA (NVENC), install the NVIDIA Container Toolkit and use the `deploy:` block in the compose file. Then pick the
encoder in **Settings → Video encoder**.

**The TV app.** The image has Java, so this server can build the Android TV app. In **Settings → Updates**:

1. Click **Download the build tools** (once: about 90 MB, kept in `data/tools`).
2. Give it a signing key:
   - **Moving from another Bumperline server whose TVs already have the app:** copy `keystore.properties` and its
     `.keystore` file from that server's `android-tv` folder into `data/keys`. TVs only accept updates signed with
     the same key.
   - **New setup, no TV has the app yet:** click **Create a new signing key**.

The server then builds the app and keeps it up to date, as on any other computer.

**Moving an existing install into Docker.** Stop the old server, copy its `data` folder to the new `data` folder
(and the signing key into `data/keys`, as above), then `docker compose up -d`. Remove the old Windows startup task with
`scripts\install-windows-startup.ps1 -Uninstall` so the two don't compete for the port.

**A smaller image.** Building the image yourself with `--build-arg WITH_JDK=0` leaves Java out (about 250 MB less);
that server then can't build the TV app.

### Connect your media servers

Your shows can come from **Jellyfin**, **Emby** and **Plex**: one of them, or several at once. Open **Settings → Media
servers** and fill in the ones you use, then click **Test connection** and **Save settings**:

| Server | What to enter |
| --- | --- |
| **Jellyfin** | Its address (e.g. `http://192.168.1.10:8096`) and an API key from **Dashboard → API Keys → +**. Optionally a user whose library access and parental controls to follow. |
| **Emby** | Its address (e.g. `http://192.168.1.10:8096`) and an API key from **Settings → Advanced → API Keys → New API Key**. Optionally a user. |
| **Plex** | Its address (e.g. `http://192.168.1.10:32400`) and your **Plex token**: in Plex Web open any movie or episode, then **⋯ → Get Info → View XML**; the address that opens ends in `X-Plex-Token=…`, and the token is what comes after the `=`. |

With more than one connected, the source picker on a channel's Scheduling tab has a server menu, and each source shows
which server it's from, so one channel can mix shows from all of them. The menu on the left lists the connected
servers.

<p align="center"><img src="docs/screenshots/admin-media-servers.png" alt="Settings: Jellyfin, Emby and Plex, all connected" width="760"></p>

### Watch in Jellyfin, Emby or Plex

This is the other direction: your channels showing up as live TV inside those apps. The **Connect apps** page shows
these addresses with copy buttons and the steps for each app.

**Jellyfin:**

1. In Jellyfin, go to **Dashboard → Live TV → Tuner Devices → +** and choose **M3U Tuner**. Enter
   `http://<broadcast-server>:8420/iptv/channels.m3u`.
2. Go to **TV Guide Data Providers → +** and choose **XMLTV**. Enter
   `http://<broadcast-server>:8420/iptv/xmltv.xml`. *Optional:* set "Movie categories" to `Movie`.
3. Click **Refresh Guide Data**. Your channels, logos and listings now appear under **Live TV** in every Jellyfin app.

**Emby:** **Settings → Live TV → TV Sources → +**, choose **M3U Tuner** and enter the M3U address above; then under
**Guide Data → +** choose **XmlTV** and enter the XMLTV address. (Emby's Live TV may need Emby Premiere.)

**Plex:** **Settings → Live TV & DVR → Set Up Plex DVR** (needs Plex Pass). If Plex doesn't find the tuner, choose to
enter its address by hand: `http://<broadcast-server>:8420`. On the guide step, choose to use an XMLTV guide and enter
the XMLTV address.

If the app runs on the same machine, `<broadcast-server>` can be `localhost`. If it doesn't, use the machine's LAN
IP. You can pin that address under **Settings → Address Jellyfin uses to reach this app** (Emby and Plex use it too).

### Find your way around the admin page

The admin page is at `http://<broadcast-server>:8420`. The menu down the left side has:

- **Channels**: every channel, with what's on now. This is where you add and edit channels.
- **Guide**: a grid of what's on across all channels.
- **Bumpers**: the [bumper library](#the-bumper-library) and the default bumper music.
- **Profiles**: [who's watching](#profiles): everyone's profile, Kids profiles and the Guest profile.
- **Connect apps**: how to add your channels to Jellyfin, Emby and Plex, the TV app, the phone remote (with a QR code) and
  [other ways to watch](#in-jellyfin-and-other-apps).
- **Appearance**: [themes, fonts and branding](#making-it-yours).
- **Settings**: see the [Settings reference](#settings-reference).
- **Watch TV** opens the [TV page](#in-a-browser), and **Phone remote** opens the [phone remote](#phone-remote).

Above those two buttons, a small status panel shows whether Jellyfin is connected, how many channels are streaming
right now and which video encoder is in use. Under them is the server's version number.

On a phone or a narrow window, the menu folds away: tap **☰** at the top left to open it, and tap outside it (or press
**Esc**) to close it. Every page works on a phone.

Pop-up windows (casting, editing a profile, importing a channel and so on) close with **Esc**, the same as clicking
their **Close** or **Cancel** button. Everything can be reached with the keyboard: **Tab** moves between buttons and
fields, with a highlight showing where you are.

<p align="center"><img src="docs/screenshots/admin-phone.png" alt="The admin page on a phone, with the menu open" width="420"></p>

The version number in the menu is the server's version. After you update the server, an open admin
page reloads itself the next time you change pages, or shows a note asking you to reload if you have unsaved changes.

---

## Building a channel

### The channel list

**Channels** lists every channel with its logo and what's on now. **+ New channel** creates one and opens it in the
editor, and **Import** adds a channel someone [shared](#sharing-a-channel) with you.

Along the top, three tiles sum things up: how many channels are on the air, how many people are watching right now,
and whether every channel is healthy (a channel that's encoding too slowly, or has nothing scheduled, is counted
there). Under them:

- **Find a channel or show**: type to narrow the list by channel number, name, group or what's on now.
- **All / Watching / Music / Kids / Off the air**: show only those channels. The numbers are how many of each.

For each channel:

- **Edit** opens the [channel editor](#the-channel-editor).
- **Watch** opens the channel on the [TV page](#in-a-browser).
- **Cast** sends it to a [Chromecast](#casting-to-a-chromecast).
- **URL** copies the channel's direct stream address, for VLC or any other player.

The **TV Guide** channel (channel 1) exists from the start. You can add a [weather channel](#the-weather-channel) by
setting a new channel's **Type** to **Weather channel**.

### The channel editor

A channel's page is split into four tabs:

- **🎨 Appearance:** name, number, group, theme, sleep timer, subtitles, the channel logo, the clock and the "Up next"
  banner, with a live preview. Restart stream, Log and Delete channel are here too.
- **📅 Scheduling:** what plays, the order, start times, time slots, marathons, the pool breakdown and the live schedule.
- **📢 Commercials:** commercial breaks and compilation splitting.
- **✨ Bumpers:** which bumpers play, where and how often.

Guide and weather channels have **Appearance** and **Guide** / **Weather** tabs instead.

- **One Save button** saves every tab at once. A dot on a tab marks unsaved changes there.
- **Saving is instant.** If the change affects the schedule, the server re-plans it in the background. A note in the
  bottom-left corner says it's working; you can keep editing or leave the page, and a message tells you when it's done.
  The library is only re-read from Jellyfin when the change needs it: what plays, what's excluded, item types, length
  limits, filler, commercial or bumper sources, or a time slot's show. Changes such as order, start times, break
  lengths or slot times re-plan from the items already in hand, usually in well under a second.
- **Re-planning starts after whatever is on now**, so viewers aren't interrupted. Graphics changes (logo, clock,
  banner) reach the stream within seconds, and people who are watching stay connected.
- The page remembers the last tab you used.

### Appearance tab

**Channel card**

- **Name**, **Number** (decimals like 4.1 work) and **Group**. The group is shown in Jellyfin, for example "Kids".
- **Type**: a regular channel, the [guide channel](#the-guide-channel) or a [weather channel](#the-weather-channel).
- **On the air**: untick to take a channel off the lineup without deleting it.
- **🧸 Kids channel**: always watchable, even when the [channel lock](#kids-channels-and-the-channel-lock) is on.
- **🌙 Sleep channel**: turns the screen off by itself after 1–30 minutes. See
  [Screen off and sleep channels](#screen-off-and-sleep-channels).
- **Theme**: on a regular channel, this changes the channel's "Up Next" and standby cards, its "Up next" banner and
  its default clock font. See [Themes](#themes).
- **Restart stream** stops and restarts the channel's encoder. **Log** shows what the channel has been doing, including
  why a file didn't play and which subtitles were picked. **Delete channel** removes it.

**On-screen graphics**

**Preview** renders one frame of what's on now with your logo, clock and banner, so you can check placement. Save
first to preview changes.

- **Channel logo ("bug")**: upload an image (PNG with a transparent background looks best). Pick any of the four
  corners, the size and the opacity. Without an upload, no logo is shown on the video, and a generated number badge is
  used in guides.
- **Clock**: tick **Show the time on screen**, then choose:
  - the corner (top-left by default; if the logo uses the same corner, the clock stacks neatly under it)
  - the format: 12- or 24-hour, with or without AM/PM or seconds
  - the size
  - a **quick style**: Japanese broadcast (rounded gothic with a thick outline), VCR 7-segment, news ticker, teletext,
    neon or subtle
  - or set it yourself: font, colour, clock opacity, the bar behind the time, outline (none, thin or thick) and drop
    shadow. The sample updates as you go.

  The clock uses the Broadcast server's time zone. The 7-segment faces only have digits, so pair them with 24-hour
  time or "no AM/PM".
- **"Up next" banner**: slides in near the end of each program with the next show's title. Set how many seconds before
  the end it appears and how long it stays.

**🎵 Music channel**: see [Music channels](#music-channels).

**Subtitles**: see [Subtitles](#subtitles).

### Scheduling tab

**Programming**

- **What plays on this channel**: mix and match libraries, genres, collections, single series, playlists, tags or
  studios/networks. Pick a type, optionally type to filter, choose an item and click **Add**. With more than one
  [media server](#connect-your-media-servers) connected, first pick the server; each source then shows where it's from
  (**Plex · collection**, **Emby · series**…), and a channel can mix them freely.

<p align="center"><img src="docs/screenshots/mixed-sources.png" alt="One channel with a Plex collection, an Emby show and a Jellyfin library" width="760"></p>
- **Never play**: anything matching these is removed, for example the Horror genre on a kids channel.
- **Item types**: movies, episodes, music videos and home videos. **Include specials (season 0)** is off by default.
- **Shortest item** and **Longest item** in minutes (0 = any), for example a movie channel with "shortest 60".
- **Order**:
  - *Shuffle*: everything plays once before anything repeats, with each show's episodes spread out through the mix.
  - *Rotate shows*: a random show in each slot, with each show's episodes in order, like classic reruns.
  - *In order*: by series, season and episode (or release date), then loops. Playlists keep their own order.
  - *Pure random*: anything can play next.
- **Never play the same show twice in a row** (on by default): another show always airs in between when the channel
  has anything else to play. "In order" then takes turns between shows, each show's episodes still in order. With one
  big show and one tiny one, the tiny one reruns more often to keep them apart.
- **Start times**: back-to-back, or on the quarter hour, half hour or hour. The gaps are filled with your **filler**,
  and whatever's left shows an "Up Next" card.
- **Audio language**: for example, Japanese audio on the anime channel. "Default track" plays each file's default.
- **Even out loudness**: levels each program's volume so loud and quiet shows sit closer together.
- **Filler for the gaps**: short clips (15 minutes or less) used to fill gaps before the next start time:
  commercials, music videos, shorts. **Tip:** a "Commercials" or "Bumpers" library in Jellyfin (Home Videos type works
  well) makes the half-hour padding feel just like real TV.
- **Music under "Up Next" cards**: a file or a folder on the Broadcast server. A folder plays a random track. See
  [Music volume](#music-and-music-volume).

### Balancing shows

A channel plays every episode and movie in its pool once before repeating, so its airtime follows the size of each
show: if one show has 300 episodes and another has 10, the big one gets most of the time. The **📊 What's on this
channel** card shows this as a pie chart. Use **Items**, **Hours**, **Airtime goal** or **Scheduled** to switch what
the chart shows. With balancing on, the card opens on **Airtime goal**, and the other views show a **Goal** column.

- **Even out the shows** is off by default (0%). At 100%, every show gets the same airtime. In between, big shows
  still get more time, just less of a lead.
- Each show also has a **weight** slider, from ×0.25 to ×4, to fine-tune a single show. All movies count as one
  "show", and so do all other clips.
- When balancing gives a small show a lot of airtime, it repeats more often. The table warns you when a show will
  run through all of its episodes in under two days.
- With **Never play the same show twice in a row** on, no show can air more than every other slot, so a goal above
  about 50% can't be met. The card tells you when that happens.

Turn the slider back to Off, or click **Reset balancing**, to return to the original behaviour.

### Time slots

**📅 Time slots → + Add a time slot** puts something on at set times, for example *The Simpsons, Mon–Fri 8–9 PM* or
*a movie every Friday at 8*. Regular programming fills the rest of the day. For each slot you choose:

- **Name** (optional), shown in the list.
- **What plays:** a series, collection, playlist, genre, or anything else you can add to a channel. It doesn't have to
  be part of the channel's regular programming.
- **Repeats:** every week on the days you pick (with **Mon–Fri**, **Weekends** and **Every day** shortcuts), or just
  once on a date. A weekly slot can be limited to a range of dates, such as a holiday season.
- **Plays:** from the start time to the end time, or **one episode or movie** at the start time and then back to
  regular programming. An end time earlier than the start runs past midnight.
- **Order:** **In order** plays the next episode each time, like a real weekly show, and picks up where it left off,
  even after you edit the channel or restart the server. **Shuffle** and **Random** are also available.
- **When it's time to start:**
  - **Start on time** (default): whatever is on before ends early. A shorter show, or the channel's filler and an "Up
    Next" card, fills the gap.
  - **Cut off** whatever is playing.
  - **Wait** for it to finish, so the slot starts late (and keeps its length).
- **If the next one would run past the end:**
  - **End on time** (default): don't start it; filler and an "Up Next" card fill the rest.
  - **Let it finish**, even past the end time.
  - **Cut it off** at the end time.

  The first program of a slot always airs, even if it's longer than the slot.
- **Commercial breaks** during the slot (on by default, using the channel's break settings).
- **Only show this in its time slot**, to take it out of the channel's regular programming.

Click **Done**, then **Save** the channel. Each slot in the list shows what it found in Jellyfin and when it airs next,
with the episodes. For **In order** slots, **Next episode** lets you pick where it continues from (save other changes
first). A slot can be turned off with its checkbox without deleting it. If two slots overlap, the card warns you: the
one that starts first plays and the other is skipped that day. Time slots appear in the schedule, the guide and the EPG
like any other program, marked 📅 on the channel's page.

### Marathons

**🏃 Marathons → + Schedule a marathon** puts one show on back to back. You choose:

- **Which show:** usually a single series. A collection or playlist also works.
- **Day and start time:** up to 7 days ahead.
- **How long:** 1 to 24 hours. The slider shows when it will end.
- **Start with:** the first episode or any episode you pick (each listed with its running time). The marathon plays
  **in order** from there, or **shuffled**. If the show runs out before the marathon ends, it starts over from the
  beginning. The editor tells you when a show is shorter than the marathon.
- **When it's time to start** and **if the last episode would run past the end:** the same choices as time slots.
- **Commercial breaks** during the marathon.

While a marathon is on it takes over the channel, including its time slots. A time slot that's running when the
marathon starts ends there, and slots that would start during it are skipped that day. The Time slots and Marathons
cards both say when this happens. Each marathon in the list shows a countdown (or **● On now**), the episodes it has
planned, and any warnings. The channel's schedule marks marathon programs with 🏃. A channel plans far enough ahead to
include an upcoming marathon, so it's in the guide and the EPG as soon as you save, even if it's further out than
**Days of schedule to plan ahead**. Finished marathons stay in the list until you delete them.

### Programming blocks (advanced)

Most channels never need this: the settings above already make a good channel, and **nothing changes until you use a
block**. Blocks are for when you want exact control over what follows what.

A **block** is a sequence that repeats, made of **segments**. Each segment plays something (any source you can add to a
channel), a number of times or for a number of minutes, in an order you choose. For example:

1. 1 episode of *The Simpsons*, in order
2. 1 station promo, shuffled (an **interstitial**)
3. 2 cartoons from a "Saturday Cartoons" collection, **taking turns** between its shows

and then back to 1. Each show keeps its own place, so the next time round you get the next episode of each.

Open **🧩 Programming blocks** at the bottom of the Scheduling tab (marked **Advanced**). Then:

- **+ New block**, name it, and **+ Add a segment** for each part. **+ Add an interstitial** is a shortcut for promos,
  bumpers and shorts. Use ↑ ↓ to change the order. Under **Something between every program** you can pick promos or
  station IDs to play before every program of the block.
- **Regular programming** at the top of the card: **Standard** (the default) uses the settings on the Programming
  card, exactly as before. Pick a block to make it the channel's regular programming around the clock. The Programming
  card then says so; its sources, order and balancing aren't used while a block is, but start times, filler, audio
  and subtitles still apply.
- **Time slots** can play a block too: in the time slot editor, set **What plays** to the block. Each airing starts
  at the block's first segment, and its shows carry on from where they were last time. With **One… at the start
  time**, the slot plays the block once through.

**Each segment has:**

| Setting | Choices |
|---|---|
| **Kind** | **Program**, or **Interstitial**: a promo, bumper or short. Interstitials get no commercial breaks and the guide folds them into the program before them. |
| **Each time round** | A number of items (1 to 50), or **minutes' worth** (it keeps starting items until that much time has passed). |
| **Order** | **In order** (episode 1, 2, 3…), **Take turns between its shows** (a collection of shows plays one episode of each in turn, each show keeping its own place: lockstep), **Shuffle**, **Random**, or **Exactly the items I pick, in that order**. In order can start at an episode you pick. |
| **When it runs out** | **Start it over by itself**; **Leave it out** until everything else in the block that can run out has, then start the block over from the top; or **Start everything in the block over together**, every show from its first episode, so shows that air side by side stay lined up. |
| **Commercial breaks** | The channel's own break settings, inside these programs. |

**How places are kept.** Segments of the same block with the same sources share their place: *Show A, a promo, Show
A* plays A1, the promo, then A2. Each block keeps its own places, separate from other blocks and from the standard
scheduling. Places are read back from the schedule itself, so skipping a program, changing a setting or restarting the
server never makes a block jump ahead or lose its place. Everything is planned the same way every time: given the same
settings and the same library, a block plays the same sequence (only **Shuffle** and **Random** segments vary).

**Before a time slot.** When a block program wouldn't finish before a time slot starts, the slot's **When it's time to
start** setting decides, as it does for regular programming: wait (the block keeps its place and the gap gets filler
or an Up Next card), cut it off, or let it finish and start the slot late.

![Programming blocks](docs/screenshots/admin-blocks.png)

#### Schedule files (YAML)

**⬇ Export YAML** saves the channel's blocks, its regular programming and the time slots that play blocks as a text
file. **⬆ Import YAML…** reads one back: paste it, open a file, start from the channel's current blocks, or insert an
example. **Check** looks everything up on your media servers and lists any problems with where they are in the file
(`blocks[0].segments[2]`), for example a show that isn't on the server, a typo in a setting's name ("did you mean
`order`?"), a block that doesn't exist, an episode that isn't in the collection, a setting value that isn't supported
or two airings at the same time (a one-off date that overlaps a weekly airing is only a warning: that day, the one that
starts first plays). **Import** is only possible once the file checks out. It replaces the channel's blocks
and the airings from the last imported file; time slots and marathons you made on the channel page stay. Use files to
recreate a historical broadcast day minute by minute, to share a schedule, or to keep it under version control.
JSON works too. [docs/examples/programming-blocks.yaml](docs/examples/programming-blocks.yaml) is the example below as a
file.

![Checking a schedule file](docs/screenshots/admin-blocks-import.png)

```yaml
version: 1
collections:                       # names for what segments play: any channel source
  simpsons: {series: The Simpsons}
  futurama: {series: Futurama}
  promos: {collection: Station Promos}
  cartoons: {collection: Saturday Cartoons}
  # several sources in one:  toons: [{series: Animaniacs}, {series: Tiny Toon Adventures}]
  # exactly that one:        who: {series: Doctor Who, id: "f27c…"}   (also server: emby / plex)
  # YouTube:                 talks: {youtube: "https://www.youtube.com/@channel", limit: 200}

blocks:
  - name: Prime Time
    between: promos                # optional: one of these before every program
    segments:
      - {collection: simpsons, count: 1}
      - {collection: futurama, count: 1, on_end: restart}
  - name: Saturday Morning
    segments:
      - {collection: cartoons, order: rotate, count: 4}
      - {collection: promos, role: interstitial, count: 2}

regular: standard                  # or a block's name: it becomes the regular programming

lineup:                            # airings: a date (once) or days (every week)
  - {days: weekdays, at: "20:00", end: "22:00", block: Prime Time}
  - {days: [Sun], at: "8:00 am", end: "11:00 am", block: Saturday Morning, starts: cut}

days:                              # a whole day: each airing ends where the next one starts
  - date: 1994-09-17
    lineup:
      - {at: "07:00", block: Saturday Morning}
      - {at: "09:00", play: [{collection: simpsons, items: [S02E05, "The Simpsons S01E01"]}]}
      - {at: "10:00", end: "10:30", collection: futurama, order: sequential}
```

| Where | Settings |
|---|---|
| A source | One of `library`, `collection`, `playlist`, `series`, `genre`, `tag`, `studio` with the name, or `youtube` with a link. Optional: `id` (exactly that one, when two share a name), `server` (`jellyfin`, `emby`, `plex`); for YouTube `limit`, `min_minutes`, `max_minutes`. |
| A block | `name`, `segments`, optional `between` (a collection name or sources) and `between_count` (1–5), `id` (export keeps it, so a block keeps its places). |
| A segment | `collection` (a name from `collections:`) or `sources`; `role` (`program`, `interstitial`); `count` (1–50) or `minutes`; `order` (`sequential`, `rotate`, `shuffle`, `random`, `fixed`); `items` (for `fixed`: `S02E05`, `Show Name S02E05`, an episode title or `{id: …}`); `start` (where `sequential` begins); `on_end` (`loop`, `drop`, `restart`); `breaks` (`false` for none); `label`. A segment can also be just a collection's name. |
| An airing | `date` or `days` (`[Mon, Wed]`, `weekdays`, `weekends`, `daily`), `at`, `end` (leave it out for one program, or a block once through), and what plays: `block`, `play` (a list of segments just for this airing) or `collection` (with `order`). Optional: `name`, `starts` (`on_time`, `cut`, `late`), `ends` (`on_time`, `finish`, `cut`), `breaks`, `from_date` / `until_date` for weekly airings. |

Write times in quotes (`"20:00"`, `"8:00 pm"`). An airing can end past midnight (`at: "23:00", end: "01:00"`).

### The live schedule

The **Schedule** card on the Scheduling tab shows the next 24 hours, with the program that's on now highlighted, and
how many items, hours, fillers and commercials the channel has in rotation.

- **⏭ Skip what's on** moves on right away. If a show is on, the whole show is skipped, including its remaining parts
  and breaks, and a new one starts. If an ad or bumper is on, only that clip is skipped and the rest of the break moves
  up. Useful when a file doesn't play right.
- **Rebuild schedule** re-reads the library and reshuffles everything after the program that's on now.
- **Rebuild including now** re-reads the library and starts a fresh schedule this second, replacing what's on too.

Both rebuilds run in the background, like saving.

### Commercials tab

Shows pause every few minutes for spots from your own commercials library, then resume at the exact frame where they
stopped.

1. In Jellyfin, create a library for your commercials. *Home Videos* type works well. Fill it with short clips:
   old ads, station IDs, trailers.
2. On the channel's **Commercials** tab, tick **Interrupt shows with commercial breaks** and pick that library. Then
   set:
   - **Minutes of show between breaks.** About 7–8 feels like a half-hour sitcom. 12–15 feels like a movie channel.
   - **Break length.** Breaks are filled with whole commercials up to this length.
   - **No breaks in the last … minutes**, so the ending isn't interrupted.
   - **Max breaks per show** (0 = no limit), and whether breaks happen **during episodes**, **during movies** or both.
   - **Snap to chapter marks.** If a file has chapters near a break point, for example the act breaks in a TV rip,
     the break moves to that chapter.
   - **Keep logo & clock on commercials.** Off by default: the logo and clock are hidden during breaks, the way
     broadcasters do it.
3. Save. The break plan applies from the next show onward.

The program guide, Jellyfin's guide and the "now playing" info keep listing the show as one block. Every hand-over
between clips costs the stream a moment, so a channel can run a few seconds behind its schedule. Ads, bumpers and a
show's return from a break still always start from their first frame. The channel catches up by dropping a whole
commercial once it's more than about 6 seconds behind, so nothing gets clipped.

**Commercial compilations**

You don't need to cut compilation videos ("80s Commercials, 12 minutes") into separate clips. Put them in the
commercials library as they are. With **Find the separate ads inside long commercial videos** on (the default), every
commercial video longer than 90 seconds (adjustable) is scanned once in the background. The scan looks for the black,
silent frames between ads. When ads are joined by hard cuts instead, it looks for scene changes that land on standard
ad lengths (15, 30, 60 seconds...). Each ad found then plays on its own, straight from the original file. Nothing is
cut or re-encoded.

- Scanning reads the whole file once, one file at a time, at low priority. Expect roughly a tenth to a third of the
  video's length per file, depending on resolution and your CPU. Ads become available as files finish.
- Files with chapter marks at each ad use those instead.
- The Commercials tab lists every compilation and how many ads were found. **Review** shows one picture from the start
  of each ad. Odd lengths are outlined, because those are usually two ads glued together or one ad split in two.
  **Rescan** scans a file again, and **Don't split** plays a file as one piece (only if it's 10 minutes or less).
- Known limit: two ads joined by a hard cut with no pause, in a stretch that is itself a normal ad length (for
  example 30 + 15 = 45 seconds), stay together.

### Bumpers tab

Bumpers are the short text cards between shows and around breaks. Write and edit them in the
[bumper library](#the-bumper-library); turn them on per channel here:

- **Play bumpers**, and where: **Going into a break**, **Coming back from a break**, **Between shows** ("next: …").
  "Going into a break" only applies when commercial breaks are on.
- **Keep logo & clock on bumpers** (off by default).
- **Bumpers around commercial breaks**: every break, or every 2nd, 3rd or 4th break.
- **Text bumpers to use**: tick the ones for this channel. None ticked means all of them.
- **Video bumpers from Jellyfin**: short clips (under 5 minutes) you made yourself, mixed in at any spot.

If you edit a bumper's text, the change shows up the next time it airs. New bumpers are added to the schedule straight
away.

### Music channels

Tick **This is a music channel** on a channel's **Appearance** tab and it shows what's playing, the way music video
channels used to. The channel list marks it **🎵 Music**. Choose what to show:

- **Corner credits**: the artist in large type, then "the song title", then the album with its year and the record
  label, in white with a drop shadow. They fade in a few seconds into each video and come back near its end, like the
  credits on old music video channels. Pick the corner, and choose **The whole time** instead if you'd rather they stay
  up. Untick **Include album, year and record label** for just artist and title.
- **A Now Playing ticker**: a band along the bottom (or top) with a **NOW PLAYING** tag and the song, artist and
  length scrolling past, followed by **UP NEXT** and the next song. With the ticker on, the logo, the clock and the
  subtitles move clear of it, and the "Up next" banner steps aside because the ticker already says what's next.
- **Both** (the default).

<p align="center"><img src="docs/screenshots/music-channel.jpg" alt="Corner credits and the Now Playing ticker" width="760"></p>

The ticker and credits are drawn into the picture in the channel's theme colours and font, so they show everywhere:
Jellyfin, browsers, Chromecasts and the TV app. Only shows and videos get them, not commercials, bumpers or filler.
**Preview** on the Appearance tab shows both on what's playing now.

**Song progress.** A bar that fills up as the song plays, with the time, so you can see how much of the song is
left. It's on by default for music channels; untick **Show how far into the song it is** under **⏱ Song progress**
to turn it off. The options:

| Setting | Choices |
| --- | --- |
| **Show** | A bar with the times · just the bar · just the time |
| **Times** | "1:23 / 3:45" (gone and length) · "1:23" and "-2:22" (gone and left) · "-2:22" (time left) · "1:23" (time gone) |
| **Where** | Along the bottom (above the ticker if it's there) · along the top · in a corner (pick which) · under the corner credits |
| **Length** | Short, medium or long (in a corner or under the credits) |
| **Thickness** | Thin, medium or thick |
| **Colour** | The theme's colour, white, red, green, blue, pink, gold, or your own |
| **Text size** | Small, medium or large |
| **When** | The whole time · with the corner credits · the first 15 seconds and the last 30 · the last 30 seconds |

<p align="center"><img src="docs/screenshots/song-progress.jpg" alt="Song progress: along the bottom, along the top, time only, under the credits" width="760"></p>

Like the ticker, it's drawn into the picture, so every TV, browser, Chromecast and Jellyfin app shows it, and it counts
live as the song plays. The logo, the clock and the corner credits move out of its way; on a channel whose credits or
bar use the bottom-left corner, the "Up next" banner steps aside. The visualizer shows its own bar along the bottom,
with the same times.

**Visualizer.** On a music channel, the menu bar on the TV page and in the TV app has a **Visualizer** button (or press
**V** on a keyboard). It swaps the music video for pictures that dance to the music. Pick one of 33, or **Cycle through
all** to change every 10 seconds to 5 minutes (**Change every** sets how long; press it to step through the times).
**Off** brings the video back.

<p align="center"><img src="docs/screenshots/visualizers.jpg" alt="The music visualizers" width="860"></p>

- **Showpieces** are drawn by the TV's graphics chip, which is what keeps them smooth on TV boxes: Nebula, Aurora,
  Hyperspace, Kaleidoscope, Spiral Waves, Liquid Plasma, Synthwave, Neon Circle, Neon Bars, Fractal Bloom, Galaxy, Lava
  Lamp, Cell Pulse, Moonlit Sea, Double Helix, Event Horizon and Equalizer City.
- **Classics** are drawn the traditional way: Spectrum Bars, LED Equalizer, Oscilloscope, Vectorscope, Starfield,
  Spectrogram, Fire, Digital Rain, VU Meters, Ripples, Flower, Pulsar Ridges, Bubbles, Dot Matrix, Laser Show and Rings.
- **Smooth everywhere:** each visualizer adjusts its resolution as it runs to hold a smooth frame rate on the screen
  it's on, and the TV writes how it's doing into its log (**Settings → Logs**, lines starting "visualizer:"), for
  example "Nebula: 58 fps at 1152x648 (graphics chip)". A device without a graphics chip the page can use only lists
  the classics.

- **Each TV chooses for itself**, and remembers its choice: it comes back whenever that TV tunes to a music
  channel, and steps aside on other channels. Other people watching the same channel keep seeing the video.
- **"Now playing"** fades in at the bottom left whenever a new song starts.
- It's drawn by the TV page or app itself from the sound it's playing, so it costs the server nothing. Chromecasts
  and Jellyfin apps only get the video. (Some browsers want one click or key press before a page may listen to its
  own sound; the visualizer starts moving with the music from then on.)
- Untick **Viewers can switch to a visualizer** in the channel's Music channel settings to hide the button there.

**Where the song details come from:**

- **Jellyfin music videos**: the artists, album, year and studio (used as the record label) from each video's details
  in Jellyfin. Fill these in (or let Jellyfin's metadata fetchers do it) for the fullest credits. A video with no
  artist but a file name like `Artist - Song` is split at the dash.
- **YouTube videos**: YouTube's own music details (artist, song, album, year) when it has them; otherwise the title
  is read as "Artist - Song", with "(Official Video)", "[HD]", "(Lyrics)" and the like left off. A video without a
  dash in its title uses the channel's name as the artist ("Artist - Topic" and "ArtistVEVO" are tidied up).
- **Anything else** (an episode or a movie on a music channel): its title and length.

Video lengths are shown as minutes:seconds. In the guide, music channels are listed in readable half-hour blocks
("Music Videos: Madonna, Prince & 6 more") rather than one sliver per song; see
[How a channel is listed](#the-guide-channel).

### Sharing a channel

Send a channel you've built to someone else, or bring one in that they made.

**Exporting:** in the channel editor, click **⬇ Export channel** (next to **Log**), then **⬇ Download**. You get a
small `.bumperline-channel.json` file to send however you like. It holds everything on the **Appearance** and
**Scheduling** tabs: the name, number, logo, theme (a theme from the theme builder comes along too), clock, banners,
music-channel and subtitle settings, sources, order, start times, balancing, time slots, marathons and programming
blocks. It leaves out
commercial breaks, bumpers and music folders on your computer. Save your changes first: the file is what's saved.

**Importing:** on the **Channels** page, click **⬆ Import channel** and pick the file. Before anything is added you
see what's in it, and you can choose the channel number (if its number is taken, the next free one is suggested).
The channel opens in the editor once it's added, and its schedule is built in the background.

**YouTube vs. Jellyfin:** sharing is made for YouTube channels. YouTube sources (videos, playlists, whole channels)
work on anyone's server. Jellyfin sources (libraries, shows, genres, collections...) point at items on the Jellyfin
server the channel was exported from, so **they only work if you both use the same Jellyfin server**. The file
remembers which Jellyfin server it came from, and the import tells you:

- **Same Jellyfin server** (for example, two of your own Broadcast servers, or a household that shares one): everything
  works as it is.
- **A different Jellyfin server:** the import warns you and offers **Import only the YouTube parts** (time slots and
  marathons with no YouTube sources left are dropped), or **Import everything**, to fix the Jellyfin sources in the
  channel editor afterwards.

Fonts you uploaded yourself don't travel; the channel uses the theme's fonts instead if the other server doesn't have
them.

### Channel recipes

| Channel | Sources | Order | Start times | Extras |
|---|---|---|---|---|
| **Saturday Morning Cartoons** | Genre *Animation*, with Genre *Horror* excluded | Rotate shows | Half hour | Filler: a "Commercials" library of old ads |
| **Japanese TV** | Library *Anime* or Tag *japanese* | Rotate shows | Half hour | Audio language: Japanese |
| **Movie Channel** | Library *Movies* (shortest item 60 min) | Shuffle | On the hour | "Up Next" banner, clock off |
| **Network channel** | Studio *Cartoon Network* or *Fuji TV* | Rotate shows | Half hour | Logo bottom-right at 60% opacity |
| **Prime time** | A mix of shows | Shuffle | Half hour | A [time slot](#time-slots) for one show Mon–Fri 8–9 PM, in order |
| **Sleep channel** | Ambient videos or a calm show | Shuffle | Back-to-back | 🌙 Sleep channel: screen off after 15 minutes |
| **Music video channel** | Library *Music Videos*, or YouTube playlists | Shuffle | Back-to-back | 🎵 Music channel: corner credits and the ticker |

---

## YouTube

Any channel can play YouTube videos alongside (or instead of) your Jellyfin library. They stream from YouTube
through this server (see [Smooth playback](#smooth-youtube-playback) below). Under **Scheduling → What plays on this channel**, pick **▶ YouTube link**
in the type menu, paste a link and click **Add**:

- **A video**: `https://www.youtube.com/watch?v=…` or `https://youtu.be/…`.
- **A playlist**: any link with `list=…` in it.
- **A whole channel**: `https://www.youtube.com/@name` (or a `/channel/…` link). Its videos play oldest first;
  playlists play in their own order.

Before clicking **Add** you can set, for that link:

- **Videos to take**: 500 by default: the newest 500 of a channel, or the first 500 of a playlist. Set any number,
  for example 100, or **0 for every video**. Listing every video of a big channel can take a few minutes, when you add
  it and each time the library is re-read.
- **Skip shorter than** and **Skip longer than** (minutes): leave out Shorts and clips, or hours-long streams and
  compilations. Empty means no limit. These apply after "videos to take": the newest 100, minus any outside the limits.

The app reads the link right away and says how many videos and hours it found, and how many were left out for their
length. Live streams, upcoming premieres, private and deleted videos are always left out. Each YouTube link shows as a
chip with its settings; **click the chip to change them**, then click **Update**. YouTube links work in time slots
and marathons too, and as filler.

**How YouTube videos behave on a channel**

- They're in the guide like any other program: the video's title, with the YouTube channel's name underneath, and its
  thumbnail as the poster.
- Each YouTube channel counts as one "show": **Never play the same show twice in a row** keeps two videos from the
  same creator apart, and [balancing](#balancing-shows) treats each creator as one show.
- **In order** plays them in YouTube's order. Commercial breaks follow the **During episodes** setting.
- YouTube's own ads never play. (Sponsor segments that creators put inside their videos are part of the video, so
  those do.)
- The list of videos is re-read with the rest of the library (**Settings → Re-scan libraries every**), so new uploads
  join the rotation.
- Each video is looked up just before it airs (the upcoming one ahead of time), so it starts like any other program.

**What it needs**: [yt-dlp](https://github.com/yt-dlp/yt-dlp), which talks to YouTube, plus the Deno JavaScript
runtime and yt-dlp's challenge solver. YouTube now requires these to play most videos. All three are installed by
the start scripts. **Settings → YouTube** shows what's installed, and **Update YouTube support** upgrades them in
the background without a restart. YouTube changes things often, and a newer yt-dlp is usually the fix when videos
stop playing.

**Signing in (optional)**

You don't need to sign in to stream YouTube, and YouTube's ads don't play either way. Signing in is useful for:

- age-restricted, members-only and private videos and playlists (including your own private playlists);
- YouTube Premium's higher-bitrate streams;
- when YouTube starts asking to "confirm you're not a bot".

The sign-in works with a **cookies.txt** file:

1. Open a private/incognito window and sign in to youtube.com.
2. Export the cookies with a "cookies.txt" browser extension (for example *Get cookies.txt LOCALLY*).
3. Close that window without signing out. (YouTube changes the cookies of a window that stays open, which can make
   the exported ones stop working.)
4. In **Settings → YouTube**, click **Upload cookies.txt…**, then **Test playback**.

The file is kept in the data folder (`data/youtube/cookies.txt`) and only sent to YouTube. **Remove sign-in** deletes
it. Treat it like a password: anyone with it can use your YouTube account.

**Good to know**

- Streaming through yt-dlp isn't an official YouTube app, so it's outside YouTube's terms of service, and YouTube can
  change things at any time and break it until yt-dlp catches up. yt-dlp's developers warn that accounts used with it
  can, rarely, be flagged; if that worries you, sign in with a secondary account.
- Picture quality follows **Settings → Video → Resolution** (720p by default).
- **If a video can't be played** even after the retries below (removed, region-blocked, needs a sign-in, or YouTube
  keeps refusing it), the channel moves straight on to the next program instead of waiting: everything after it moves up, and the guide updates. Time slots
  and marathons keep their times; if the gap before one is too short for another program, filler or an "Up Next"
  card fills it. After 5 failures in a row the channel shows "Please Stand By" until the next program. The channel's
  **Log** says what went wrong.
- **Subtitles and captions** work on YouTube videos too, under the channel's [Subtitles](#subtitles) settings: the
  uploader's own subtitles, YouTube's auto-generated captions, or a machine translation.

### Smooth YouTube playback

YouTube sometimes refuses a video's stream (an "HTTP 403"), even with a working sign-in and for videos that play fine
in a browser: an address goes stale early, or one of YouTube's players gets turned away for a while. Three things keep
that from skipping videos, all on by default under **Settings → YouTube → Smooth playback**:

- **Stream YouTube through this server.** This server fetches each video from YouTube in pieces of a few megabytes,
  one piece ahead of the picture, the way a browser does. When YouTube refuses a piece, it gets a fresh address for the
  same stream (from another of YouTube's players if needed) and carries on at the same spot, so the picture doesn't
  stop. Only this server's own ffmpeg can use it.
- **Retries before skipping.** A video refused right as it starts is looked up afresh and tried again, twice (the
  second time through another of YouTube's players), within a few seconds. Only then does the channel move on.
- **Download videos to this server.** A video that plays from this server's disk has no address to be refused and
  no connection to drop. **Download videos to this server** has three choices:
  - **When someone keeps watching** (the default). A video streams at first. Once someone has watched it for
    **10 minutes** (you can change this), the rest is downloaded in the background, and as soon as it's there the
    channel moves over to the copy on disk at the same spot (a restart of the picture of about a second, if that).
    While someone is still watching, the next YouTube video is downloaded **5 minutes** before it airs (also
    changeable), so it plays from disk from the start. A channel nobody watches, or that someone only flicks past,
    downloads nothing.
  - **As soon as anyone tunes in** (the way it used to work): the channel's next YouTube videos download as soon as
    anyone opens the channel, even for a few seconds.
  - **Never: always stream.**

  **Download folder** puts the downloads where you like, for example on a fast SSD: write the full path
  (`D:\YouTube`, `/mnt/ssd/youtube`). Blank is the data folder's `cache/youtube`. The page checks that it can write
  there before saving; after a change, the old folder's downloads are removed (only this app's own files, named like
  `dQw4w9WgXcQ-720.mkv`; anything else in that folder stays). Downloads are removed a couple of hours after they've
  played (or after four hours if they weren't needed), never while one is playing, and the folder never grows past
  the **Download folder size limit** (10 GB by default). A video that would take more than half the limit streams
  instead (with 10 GB, about 7 hours at 720p); the channel's log says so once, and a bigger limit lets it download.

  A video playing from disk isn't restarted for being slow: that's this computer's encoder or drive, not YouTube,
  and starting it again only makes it worse. If a downloaded copy won't play at all, it's deleted and the video
  streams instead.

The YouTube card shows how many pieces were relayed, refused and recovered since the server started, and what's
downloading. The channel's **Log** says where each refusal happened ("YouTube refused … (HTTP 403 at 49.5 MB)") and
what was done about it.

---

## The bumper library

Open **Bumpers** in the top menu. The app comes with about 60 built-in bumpers in a deadpan late-night style, to use
as they are, edit or delete. The filter buttons at the top sort them by where they play, weather and time of day. If you
delete built-in ones and want them back, **Restore built-in bumpers** returns them. **+ New bumper** starts a fresh one.

Each bumper is a short sequence of text cards. For each one you set:

- **Where it plays:**
  - *Going into a break*, for example "{show} / will be right back."
  - *Coming back from a break*, for example "and now, / back to {show}."
  - *Before the next show*, for example "next: / {next}."
  - *Anywhere*: random thoughts, station IDs, "it's {time}. you're still up."
- **When it plays** (optional):
  - a time of day: late night, mornings, daytime, evenings, or weekends
  - a kind of weather from your weather channel: raining, snowing, thunderstorms, clear, cloudy, foggy, hot, cold,
    freezing, windy, or nice out
- **Cards:** the text, and how many seconds each card stays on screen. You can also set the beat of black between
  cards.
- **Font:** pick from a gallery that shows each font in your bumper's colours. Your own fonts are included.
- **Look:**
  - background and text colour
  - regular or bold weight
  - size, centred or left alignment
  - all-lowercase, as typed, or ALL CAPS
  - a small corner tag such as `[{channel}]`
  - optionally your own font file and music
- **Live details** in the text: `{show}`, `{episode}`, `{next}`, `{next_time}`, `{channel}`, `{number}`,
  `{station}`, `{time}` and `{day}`.
- **Weather details** from your weather channel's forecast: `{weather}` ("41° and light rain"), `{temp}`,
  `{feels_like}`, `{conditions}`, `{high}`, `{low}`, `{rain_chance}`, `{wind}`, `{humidity}`, `{tomorrow}`,
  `{tomorrow_high}`, `{sunrise}`, `{sunset}`, `{city}`, `{weather_channel}` and `{weather_number}`.

The preview shows each card as you type, and **▶ Play** runs the whole bumper with its timing.

Time-of-day bumpers are only scheduled into their hours. Weather bumpers are checked just before they air. If the
weather doesn't match (a "raining" bumper on a sunny day), or there's no forecast to quote, a different bumper of the
same kind plays instead. With no weather channel set up, weather bumpers are left out entirely.

### Music and music volume

- **Default music for bumpers** (top of the Bumpers page): a file, or a folder for a random track each time. Used by
  every bumper that doesn't pick its own music. If that's not set either, bumpers use the channel's music, or play
  silent. The page tells you how many audio files it found.
- **Match music to the shows' volume** (on by default): music is mastered much louder than TV, so every music track is
  measured once (in the background, at low priority) and turned down to the same loudness as the shows. On channels
  with **Even out loudness** on, music matches that level instead.
- **Music volume**: your own adjustment on top, from -30 to +10 dB. Untick **Match music to the shows' volume** to
  play music as recorded, with only the slider applied.
- These settings cover all background music: bumpers, "Up Next" cards, the guide and the weather channel. Changes
  apply from the next bumper or card.
- Music starts at a random point in the song each time (never in its last minute), so a bed doesn't always open the
  same way.

---

## The guide channel

The guide channel is channel 1 when you first start the app: a live channel with a big clock, a "Now On" spotlight
with poster art, and a smoothly scrolling grid of every channel that's on the air. Its **Guide** tab has:

- **Background music**: a file or a folder of music on the Broadcast server.
- **Scroll speed** and the **clock format**.
- **Listings font** and **Clock & channel numbers font**. Leave either on "Theme default" to follow the
  [theme](#themes).
- **What the guide lists**: every channel with how it's listed (see below). Changes save right away.

**How a channel is listed.** Channels of short videos, music videos especially, would fill the guide with slivers
too narrow to read. Each channel has a **📋 In the guide** setting (on its **Appearance** tab, or all of them at once
in **What the guide lists** above):

| Setting | The guide shows |
| --- | --- |
| **Automatic** (the default) | [Music channels](#music-channels) in blocks, everything else program by program. |
| **Each program** | Every show, movie or video, as before. |
| **One block per half hour (or hour)** | One readable block per half hour, titled **Music Videos** (or a **Block title** you choose) with who's playing underneath: "Madonna, Prince & 6 more". Pick **An hour** or **Two hours** under **Block length** for longer blocks. |
| **Hidden from the guide** | Nothing: the channel is left out of the guide channel and the admin **Guide** page. |

This applies to the guide channel, the admin **Guide** page and the guide Jellyfin gets (where a hidden channel is
listed in blocks instead, so it isn't empty there). The channel's own live schedule, the info banner on the TV and the
music channel's ticker still show each song.

Its **Appearance** tab has the **Theme** (which restyles the whole guide) and the **Corner logo**: what sits in the
top-left corner of the screen.

- **Station logo**: your logo from **Appearance → Branding** (the Bumperline artwork by default).
- **This channel's logo**: the channel logo uploaded just below it (or the generated number badge if there isn't one).
- **A different image…**: upload any picture just for that corner. PNGs with a transparent background look best;
  empty borders are trimmed automatically.
- **Station name as text**, or **Nothing**.

There's a size slider, and a **Recolour** option that paints a one-colour logo in the theme's colour. Changes show up
on screen within a few seconds; uploading a corner image doesn't interrupt anyone watching. The **Channel logo** below
it is what the guide listings, the TV page and app, and Jellyfin's Live TV show for this channel.

#### Header layout

The top of the guide has two parts: the **logo, clock and date**, and the **"Now on" box** that goes through what's on
each channel. By default the logo, clock and date are centred as one block, a thin line separates them from the box,
and the box shows a coloured "Now on" badge, the title, the episode, the times, a progress bar and a wide picture from
the show. Everything is measured by what is actually drawn, so the pieces line up whatever logo, font or theme you use.

<p align="center"><img src="docs/screenshots/guide-header.jpg" alt="The guide header in Bumperline Classic and Desktop '01" width="860"></p>

**Header layout**, under the corner logo, changes all of it. The preview above it redraws as you move things, before
you save:

- **Start from**: one-click layouts: **Centred** (the default), **Classic (left)**, **Big clock**, **Box on the left**
  and **Clock only**. Then fine-tune from there. **Reset layout** goes back to the default.
- **Logo, clock & date**: line them up **centred**, **on the left** or **on the right**; the **column width**; the
  **space between them**; the **clock size**, or no clock; the **date** as "Wednesday, December 2", "Wed, Dec 2",
  "12/02/26" or not at all, and its size. Each of the three, or all three together, can be moved left, right, up and
  down.
- **"Now on" box**: show or hide it, put it **on the left**, the **line** beside it, the **picture** (wide, poster or
  none) and which side it's on, the label as a **coloured badge** or **plain text**, the **progress bar**, how many
  seconds each channel stays, the **space around the box**, and moving it.

Double-click any slider to put just that one back to its default.

The wide picture is the movie's or show's backdrop, or the episode's own still: from Jellyfin and Emby the
**Backdrop** (or **Thumb**) image, from Plex the background art. YouTube videos use their thumbnail. When there's no
wide picture, the poster is shown in its own shape instead.

<p align="center"><img src="docs/screenshots/guide-header-layouts.jpg" alt="Eight header layouts: centred, classic, big clock, box on the left, clock only, right-aligned with a poster, no picture or date, and the station name as text" width="860"></p>

---

## The weather channel

Add a channel and set **Type** to **Weather channel**, then save. It's drawn live like the guide channel and rotates
through these screens (tick the ones you want on its **Weather** tab):

- **Current conditions**: temperature, sky, feels-like, humidity, dew point, wind and gusts, pressure, visibility, UV
  and cloud cover, plus today's high and low and sunrise and sunset.
- **Next 12 hours**: an icon, temperature curve and chance of rain or snow for each hour.
- **7-day forecast**: a box for each day.
- **Local and regional radar**: the last hour of radar looping over a street map, with your location marked. If the
  newest radar picture is more than 40 minutes old, a "Radar delayed" notice says so. Pictures over 3 hours old are
  never shown.
- **Future radar** (US): forecast radar for the next 3 hours, every 30 minutes, from NOAA's HRRR model, clearly
  marked FORECAST. Outside the US this screen is skipped: RainViewer ended its free forecast radar in January 2026.
- **Sun & moon**: sunrise, sunset and daylight for today and tomorrow, peak UV, and the moon's phase.
- **Weather alerts** (US): watches, warnings and advisories from the National Weather Service, shown only when
  something is active. Alerts also lead the crawl.

**Other settings on the Weather tab**

- **Location:** **Automatic** works out where you are from your internet connection. You can also use a **ZIP /
  postal code** (with its 2-letter country code), a **city name**, or **exact coordinates**, and give it the name you
  want shown. Click **📍 Check location & weather** to see what it found.
- **Units:** automatic (°F, mph and inches in the US; °C, km/h and hPa elsewhere) or your choice.
- **Radar maps: how far in or out**: a zoom slider each for the local, regional and future radar, with a live
  "about 90 miles across" reading as you slide. Local radar goes from about 2,800 miles across down to about 45 (at
  720p; higher output resolutions show a little more). Zoomed in closer than the standard local view (about 350 miles),
  the street map keeps getting sharper while the radar picture is enlarged, because the radar services don't offer
  finer detail. After you save, the new maps are fetched straight away and show within a minute.
- **Seconds per screen** and **Radar loop length** (30 minutes to 2 hours).
- **Radar: hide weak echoes** (US). Most nights, and on calm days, the radars run in a sensitive "clear-air" mode and
  pick up bugs, birds, dust and temperature layers. Unfiltered, that shows up as grey-blue static across the map and
  beige rings around each radar site. By default anything below 10 dBZ is left out, which removes the static and keeps
  drizzle and light snow. Lone specks are cleaned up too, and what's left is drawn in the standard NWS colours that
  match the legend. Choose from **Show everything** (the raw radar) up to **Below 20 dBZ** (rain only).
- **Severe weather alerts** (US) on or off.
- **Scrolling crawl** along the bottom (the current conditions and the next few days) and its speed.
- **Background music**: a file or a folder on the Broadcast server.
- **Text font** and **Big numbers & headings font**.

On the **Appearance** tab, the **Theme** restyles the whole channel (colours, fonts, box style, decorations; light
themes get a light map), and the **Corner logo** works like the [guide channel's](#the-guide-channel). **Preview**
can render any of the screens.

**Weather maps need a free CARTO key.** The street maps under the radar come from CARTO. Get a key at
carto.com/basemaps/apikey (leave the website field blank, so it works from your server) and enter it under
**Settings → Weather maps**.

**Where the data comes from:** forecasts from [Open-Meteo](https://open-meteo.com), alerts from the US National
Weather Service, radar and forecast radar from NOAA via the
[Iowa Environmental Mesonet](https://mesonet.agron.iastate.edu) in the US, radar from
[RainViewer](https://www.rainviewer.com) elsewhere, and maps from OpenStreetMap / CARTO. All are free for personal use,
and each is credited on screen. Forecasts refresh every 10 minutes, and alerts and radar every 5. Each radar refresh
only downloads the newest picture, and a failed refresh tries again within 2 minutes. If the internet drops, the
channel keeps showing the last good forecast.

---

## Subtitles

On a channel's **Appearance** tab, the **Subtitles** card has:

- **Show subtitles**:
  - **Off**.
  - **Always, when the show has them**: picks the full subtitle track in your language.
  - **Only when the audio isn't in my language**: for example, an anime channel with Japanese audio gets English
    subtitles, but English-dubbed episodes don't.
  - **Only "forced" subtitles**: just the signs, songs and foreign-language lines that some releases mark as forced.
- **Subtitle language**, **size**, **font** (for plain-text subtitles), and **look**: white with a black outline, or
  on a dark box.

Jellyfin and Emby hand over every subtitle track as a file. Plex hands over subtitle *files* (an `.srt` next to the
video), and picture subtitles inside the video (PGS, VobSub) work as usual, but Plex can't send a *text* subtitle track
that's inside the video file. For those, this server pulls the track out of the video with ffmpeg in the background the
first time it's needed (reading the whole file), so they show from the next time that video plays.

By default only shows and movies get subtitles, not commercials or filler. Styled anime (ASS) subtitles keep their
own fonts and colours; Japanese, Chinese and Korean subtitles automatically use a font that has those characters.

Subtitles are drawn into the picture, so they show everywhere: Jellyfin, browsers, Chromecasts and the TV app. Text
subtitles (SRT, ASS, VTT, including separate files next to the video) are fetched from Jellyfin; Blu-ray (PGS) and DVD
picture subtitles are read straight from the video. Text subtitles are kept for a few days and fetched afresh when
the episode's file or the subtitle track changes in Jellyfin (an upgraded episode, a re-downloaded subtitle). Text subtitles need an ffmpeg with libass; Jellyfin's own ffmpeg
has it. If a show's subtitles ever stop a show from playing, it carries on without them and the channel's Log says so.

Viewers can also pick a different track (or turn subtitles off) for what they're watching with the **Subtitles**
button on the TV: see [Picking subtitles and skipping](#picking-subtitles-and-skipping).

**YouTube videos** use the same settings. YouTube has three kinds of text, and **YouTube videos** on the Subtitles card
chooses which ones may be used:

| Choice | Uses |
| --- | --- |
| **Only subtitles made by the uploader** | Subtitles the video's creator added in your subtitle language. |
| **Also YouTube's auto-generated captions** (the default) | When the uploader added none in your language, YouTube's automatic speech-to-text captions, if the video is spoken in your language. They're shown two lines at a time, rolling up like TV captions. |
| **Also auto-translated captions** | When neither exists in your language, YouTube's machine translation of the video's subtitles or captions. Handy for foreign-language channels; the quality is what you'd expect from a machine. |

**Only when the audio isn't in my language** goes by the video's language on YouTube, and **Only "forced" subtitles**
never applies to YouTube, which has no forced subtitles. Captions are fetched as each video starts and kept in the
data folder's cache. If YouTube refuses to send them, the video plays without them and the channel's Log says why.

**Not seeing subtitles?** Click **Check subtitles on what's on now**. It lists the subtitle tracks Jellyfin reports
(or YouTube has) for the current show and says exactly which one is used, or why none is (wrong language, no forced track, audio
already in your language, no libass in ffmpeg…). Tracks without a language label are used when no track matches your
language. The channel's Log also notes the subtitle decision for every show.

---

## Watching

### In Jellyfin and other apps

- **Jellyfin or Emby Live TV**: once [connected](#watch-in-jellyfin-emby-or-plex), the channels show up under
  **Live TV** in every Jellyfin or Emby app (TV, phone, browser) with a full program guide.
- **Plex or Channels DVR**: add `http://<broadcast-server>:8420` as an HDHomeRun tuner, with the XMLTV guide.
- **Any IPTV player** (VLC, TiviMate, Kodi): open the M3U playlist `http://<broadcast-server>:8420/iptv/channels.m3u`
  and, if it supports one, the XMLTV guide `http://<broadcast-server>:8420/iptv/xmltv.xml`.
- **A single channel**: **Copy stream URL** on the channel list gives its direct address.

A channel only runs ffmpeg while someone watches it, and several viewers of the same channel share one stream.

### Who's watching

When a channel has viewers, its card on the **Channels** page shows a red **● N watching** badge. Click it to see each
connection:

| Shown as | What it is |
| --- | --- |
| **TV page in Chrome on Windows** (or similar) | Someone has `/tv` open in a browser. |
| **TV app (device model)** | The Bumperline app on a Google TV or Android TV device. |
| **Jellyfin (someone is watching in a Jellyfin app)** | The connection comes from your Jellyfin server. Jellyfin pulls the stream for whoever is watching it under Live TV, so the actual device appears in Jellyfin's own **Dashboard → Activity**. |
| **Plex / Channels DVR / Emby** | Those apps' tuners. |
| **An ffmpeg-based player** | Something that uses ffmpeg to read the stream, such as Plex, Emby or a recorder. |
| **Chromecast: Living Room** | A cast session. Chromecasts share one feed. |
| **VLC, Kodi, TiviMate**… | IPTV players, by name where they say it. |

Each row also shows the device's IP address and network name (when your router supplies one), how long it has
been connected, and how much it has received. A red **not receiving for N s** means the device has stopped reading.
The server drops such a connection by itself after 45 seconds. **Disconnect** drops a connection at once; a real
player will usually just reconnect.

### In a browser

Open `http://<broadcast-server>:8420/tv` (or **▶ Watch TV** in the admin page). With [profiles](#profiles) on, it opens on **Who's watching?**, and picking a profile starts the TV. Otherwise, click to turn the TV on. Browsers only play sound after a click or tap, which is why one of the two is needed. Then use
these controls:

- **↑/↓** or **PgUp/PgDn**: change channel
- **+/−**, **[/]** or the mouse wheel: volume (remembered between visits)
- **digits**: jump to a channel number
- **G**: guide
- **I**: info banner
- **S**: [subtitles](#picking-subtitles-and-skipping)
- **V**: [visualizer](#music-channels) (music channels)
- **M**: mute
- **F**: fullscreen
- **C**: cast

Moving the mouse shows the control bar: Ch −/+, Guide, Info, Sound, Screen off, Subtitles, Skip, your profile, the
volume slider, Cast and Full screen.

The **info banner** shows the channel number and logo, what's on with a progress bar between its start and end times,
the time, and what's **up next**. In the **guide**, the channel you're watching is marked **WATCHING** with a bar down
its left edge, the highlighted row has a bright outline, and every show has a small bar showing how far into it the
channel is. On a phone, tap the picture to show it (Guide, Info, Screen off, Subtitles, Skip,
Cast) and swipe up or down to change channel. Playing video in the browser needs Chrome, Edge, Firefox or desktop Safari. iPhones can't play these streams
in a browser, but they can still cast and act as the remote.

If the server restarts, the TV page reconnects by itself and carries on with the same channel.

### Picking subtitles and skipping

The control bar (and the menu bar in the TV app, and the phone remote while casting) has two buttons for what's on:

**Subtitles** lists every subtitle track the show has: Jellyfin's tracks, or for a YouTube video the uploader's
subtitles, YouTube's auto-generated captions and an auto-translation into your subtitle language. Pick one, **Off**,
or **Automatic** to go back to the channel's [Subtitles](#subtitles) setting (the list says what Automatic would pick).
The picture restarts with the new subtitles in a second or two, at the same point in the show. The choice sticks for
that show, so the next episode keeps it (using the closest track: same language, forced or not), until you change it
or nobody's watching the channel any more. Subtitles are drawn into the channel's picture, so everyone watching that
channel at the same time sees the change; the list says so when another TV is tuned in.

**Subtitle timing**, under the list, moves the subtitles when they're early or late: **+1 s** / **+5 s** show them
later (the words come before they're said), **−1 s** / **−5 s** earlier, **Reset** puts them back. The picture restarts
at the same point once you stop pressing. Like the track, it sticks for that show until you change it or nobody's
watching. A subtitle that's off by the same amount all the way through usually belongs to another cut of the episode
(a release with a "previously on", a station intro or a cold open the file doesn't have, or the other way round). If
it's off in Jellyfin's own player too, getting the matching subtitle there fixes it for good.

**Skip** ends the show that's on and starts the next one, like **⏭ Skip what's on** in the admin page. If an ad or a
bumper is playing, it's cut short instead. Press it twice (the first press says what will be skipped), so a stray
click can't waste a skip. How many skips viewers get is set in **Settings → ⏭ Skip button**:

| Setting | What it does |
| --- | --- |
| **As often as they like** (the default) | No limit. |
| **A limited number of times** | **Skips allowed** in any stretch of **hours**. Each skip frees up again that many hours after it was used, so with 3 skips per 2 hours, a skip used at 7:10 PM is back at 9:10 PM. The button shows how many are left; with none left it says when the next one frees up. |
| **No** | The Skip button is hidden. |
| **With profiles on, each profile gets its own skips** | Each [profile](#profiles) has its own count. Untick it to make everyone share one. |

Skipping from the admin page never counts against anyone.

### Screen off and sleep channels

**🌙 Screen off** turns the picture pitch black while the sound keeps playing. It's on the control bar, and also the
last rows of the guide: **Turn the screen off**. That guide row is how you do it in the TV app with the TV remote.
Any button, a click or a tap brings the picture back without changing the channel. Volume keys keep working in the
dark. On a TV, "black" means the panel shows black: an OLED goes fully dark, while an LCD's backlight stays on.

To make a **sleep channel**, set the channel's **🌙 Sleep channel** option to turn the screen off by itself 1–30
minutes after you tune in or last press a button. Screen off isn't available while casting to a Chromecast.

### Phone remote

Open `http://<broadcast-server>:8420/remote` on your phone. The **Connect apps** page in the admin has a QR
code for it, so you can just scan it with the camera. Then pick a TV.

- **Controls:** big channel and volume rockers, a volume slider, mute, a number pad, the guide (tap a show to tune),
  [Subtitles and Skip](#picking-subtitles-and-skipping), and what's on now and next.
- **Controlling a TV that's already playing:** if someone else started casting, choose that TV and the remote takes
  over without restarting the channel.
- **Coming back later:** reopening the page reconnects to the TV you used last.
- **Home screen:** use the browser's **Add to Home screen**, and the remote opens full-screen like an app.

The remote only sends commands, so it uses almost no data and works on any phone, including iPhone.

### Casting to a Chromecast

1. Open `http://<broadcast-server>:8420/tv` on your phone or computer. Then press **C** or tap **Cast**, and pick your
   TV.
2. The page turns into a remote: ▲/▼ change channel, and there are buttons for the guide, volume and **Stop casting**.
   If you reopen the page later, it picks the remote back up.
3. You can also use the **Cast…** button on any channel in the admin page.

Your logo and clock show on the TV because they're part of the video itself.

**How it works:** Chrome's built-in Cast button only works on HTTPS sites. So instead, the Broadcast server finds the
Chromecasts on your network and tells them to play the channel as an HLS stream through Google's standard media
player. No app registration or certificates are needed, and the remote works from any phone, including iPhone.
Turning the channel into an HLS stream doesn't re-encode the video, so it adds almost no load. It stops by itself
about 25 seconds after the TV stops watching.

**If the TV shows a grey screen with a Cast icon:** the TV page's cast panel says why, in plain words.

- *"The TV never requested the stream…"*: the TV can't reach this computer. On Windows, run
  `powershell -ExecutionPolicy Bypass -File scripts\open-firewall.ps1` from an administrator PowerShell. It works
  whether Windows has your network set to Private or Public, and it clears out old firewall rules that block Python.
- *A Cast error code* (for example 315): the TV reached the stream but rejected it. `broadcast.log` has the details.
  You can also try **Settings → Chromecast → Stream format**.

**Good to know:**

- The TV must be able to reach the Broadcast server. If the address shown under **Settings → Chromecast** is wrong,
  set **Address Jellyfin uses to reach this app** to the server's LAN IP.
- If no TVs show up, check that the TV is on the same network. On Windows, also check that the firewall allows
  discovery: the startup script adds that rule for you. As a fallback, you can type the Chromecast's IP address
  under **Settings → Chromecast**.
- The TV plays a few seconds behind live, so its buffer never runs dry. Channels that are already being watched
  start almost instantly, because the server keeps the last ~20 seconds of each running channel in memory.
- If `broadcast.log` says a channel *"is only encoding at 0.8x real time"*, the computer can't encode fast enough.
  Viewers will buffer no matter what. Pick a faster preset, 720p, or your GPU under **Settings → Video**.
- Changing channels takes a few seconds on a Chromecast. That's how long it takes the Chromecast to start a new
  stream. When you flip through channels quickly, the TV only loads the one you stop on.
- **Stuck picture:** the server checks each TV every few seconds. If a picture that was playing freezes or buffers
  for 25 seconds, the player stops with an error, or it never starts within about a minute, it reloads the channel on
  the TV by itself (up to 5 times in a row; after that the remote shows what to check). It only watches while the Cast
  player is open on the TV: press Home or Back on the TV and it leaves the TV alone. You can also tap **Picture stuck?
  Restart the stream on the TV** on the remote. To turn the automatic restart off, untick it under
  **Settings → Chromecast**.
- Jellyfin's own apps may also be able to cast these channels with their Cast button, because to Jellyfin they're
  regular Live TV channels.

### TV app for Google TV and Android TV

The TV app (called **Bumperline** unless you build it with your own branding) runs on a Google TV Streamer, Chromecast
with Google TV, Nvidia Shield or any Android TV. It's the full TV page, driven by the TV remote:

| Button | Does |
|---|---|
| ▲ / ▼ (or CH + / CH −) | Change channel |
| OK (or Menu) | Open the menu bar: Guide, Info, Sound, Screen off, Visualizer (music channels), Subtitles, Skip and your profile. ◀ ▶ move along it, OK presses a button, Back closes it |
| Guide | Open the guide; in the guide, ▲▼ pick and OK watches |
| CC (captions) | [Pick subtitles](#picking-subtitles-and-skipping) |
| ◀ | Back to the last channel |
| ▶ (or Info) | What's on now and next |
| Back | Close the menu bar, guide or lock screen; press again to leave the app |
| Numbers (TV remotes) | Type a channel number |

The OK button's menu bar comes from the server, so it works in any version of the app; the Menu and CC buttons need app version 1.4 or later (rebuild and reinstall the app to get it). Locked channels show a code pad you can work with the D-pad. The app finds the server on your network by itself the
first time; to switch servers, open the guide and scroll to **Switch server**. If the server restarts, the app
reconnects by itself.

**Installing it:** open `http://<broadcast-server>:8420/app` for step-by-step instructions (the short version:
install **Downloader** from the TV's Play Store, allow it to install apps, and type
`http://<broadcast-server>:8420/app.apk`). Android may ask you to confirm installing an app from outside the Play Store
("unknown sources"); that's normal for any sideloaded app.

**Building the app file:** the app's source is in `android-tv/`. Either open that folder in **Android Studio** and
choose **Build → Build APK(s)**, or on Linux/macOS with a Java JDK installed run
`bash android-tv/get-tools-and-build.sh` (it downloads the build tools once and writes `web/app/Bumperline.apk`).
On Windows (or anywhere), with a Java JDK installed:

```
python android-tv\build.py --get-tools
python android-tv\build.py --brand http://localhost:8420
```

The first line downloads the build tools once and checks each against its known checksum. The second builds the app
with your station's branding. Or let the server do both: **Settings → Updates → Download the build tools**, then
**Rebuild the TV app now**. Copy
the result to `web/app/Bumperline.apk` and the `/app` page offers it for download. The app has no third-party code:
one Java file that finds the server and shows its TV page. It targets current Android (API 35), so Android doesn't
warn that it was "built for an older version of Android", and it has an adaptive launcher icon (with a themed version
for Android 13+) plus a TV banner.

**Your branding in the app:** the app's name, icon, icon background and TV banner come from a *branding kit*.
Either build straight from your server:

```bash
bash android-tv/get-tools-and-build.sh --brand http://<broadcast-server>:8420
```

or download the kit (**Appearance → Branding → ⬇ TV app branding kit**) and use `--brand tv-app-branding.zip`. A kit
unzipped into `android-tv/branding/` is picked up automatically. For Android Studio builds, run
`python android-tv/build.py --brand <kit> --apply` once to write the branding into `android-tv/res/`.

**Signing:** installing a newly built app over the old one keeps its settings, because every build is signed with your
own key. `build.py` creates it on the first build (`android-tv/release.keystore`, password in
`android-tv/keystore.properties`). Both stay on your computer and are never committed, so back them up: an update
signed with a different key won't install over the old app. Android Studio users: run
`python android-tv/build.py --keystore-only` once to create the key.

**Updates:** from app version 1.5 on, the app keeps itself up to date from your server. When the server has a newer
`Bumperline.apk` than the app on the TV, the TV shows **TV app update** a few seconds after it starts playing: press
**Update now** and Android shows its own install screen, where you press **Install** (Android always asks; apps can't
update themselves silently). **Later** asks again in three days. The first time, Android may first ask you to allow the
app to install apps: allow it, press Back, and choose **Update now** again. Apps older than 1.5 can't install updates:
they show where to get the new version once, and you install it with Downloader as before. After that, updates come to
the TV by themselves. See [Updates](#updates) for how the server gets the new app.

**Why not a Chromecast app?** A real Cast receiver app needs a paid Google developer registration and an HTTPS
website, and even then Google's Cast player doesn't pass the remote's channel buttons along. Google TV devices are
Android TV devices, so a regular TV app is the way to get the remote working.

---

## Profiles

Profiles work like the **Who's watching?** screen on YouTube or Netflix. Everyone in the house gets their own
profile with a picture, an optional PIN or password, and their own list of channels. Profiles apply to the TV page,
the phone remote and the TV app. Jellyfin, Plex and IPTV apps don't use them, because Jellyfin has its own users.

<p align="center"><img src="docs/screenshots/tv-profiles.jpg" alt="Who's watching?" width="760"></p>

### Setting up profiles

Open **Profiles** in the admin page.

1. Tick **Show Who's watching? on the TV page and in the TV app**. Until you do, nothing changes for anyone.
2. Click **+ Add profile** for each person, or let them add their own from the TV (see below). For each one, choose:
   - **Name** and **Picture**: one of the built-in characters, a picture from the shared list, or one you upload for
     this profile alone.
   - **Type**: **Everyone**, or **Kids** (see [Kids profiles](#kids-profiles)).
   - **Lock**: **No lock**, a **PIN** of 4 to 8 digits (easy with a TV remote), or a **Password**.
   - **Channels this profile can see**: untick a channel to hide it from this profile. **Show all** and **Hide all**
     help with long lists.

The other settings on the page:

| Setting | What it does |
| --- | --- |
| **Ask every time the TV is turned on** | On (the default): every time the TV page or TV app starts, it asks who's watching, and a locked profile asks for its code again. Off: each TV remembers who used it last and goes straight to the channels. |
| **Let people add their own profiles from the TV** | Shows **Add profile** on the Who's watching? screen. Turn it off to keep the list to the profiles you set up. |

**Pictures to choose from** is the list everyone picks from when they set up a profile: 15 built-in characters plus
any pictures you upload there. Removing a picture from the list doesn't take it away from profiles already using it.

On each profile, **Sign out on all TVs** sends every TV using that profile back to Who's watching?. You can also
set a new PIN or password for any profile without knowing the old one, which is how you rescue a forgotten code.

### Choosing a profile on the TV

When the TV page or the TV app starts, it shows **Who's watching?** straight away (no "Turn on the TV" button: choosing a profile turns it on). The controls for that device are listed along the bottom. Pick a profile with the mouse, a tap, or the
remote's arrows and **OK**. A profile with a 🔒 asks for its PIN (number pad on screen, or type it) or its password.
Five wrong tries in a row lock that profile on that device for a minute.

To switch profiles later, open the guide and select your picture at the top (in the TV app, it's the row under the
channels; on the phone remote, the picture next to the TV name). That opens a menu with **Switch profile**, **Edit
profile** and **Back to TV**. Each profile remembers its own last channel.

What a profile can't see is gone for it: the guide, channel up/down and typed channel numbers skip those channels,
and the server refuses to play or cast them to that profile.

### Adding and editing your own profile

If the admin allows it, **Add profile** on Who's watching? sets up a new profile right there: a name, a picture,
**Everyone** or **Kids**, and an optional PIN or password. In a browser or on a phone you can also upload your own
picture with the **+** at the end of the pictures (the TV app has no file picker, so it offers the built-in ones).

**Edit profile** in the profile menu changes your name, picture and lock, and lets you hide or show channels. To change
or remove a PIN or password, you need the current one. Profiles you added from the TV can be deleted there too.
Profiles the admin set up can only be deleted in the admin page.

### Kids profiles

A Kids profile only ever sees channels marked as **🧸 Kids channel** (in each channel's Appearance tab). On top of that,
it can hide Kids channels it doesn't want.

A Kids profile's PIN or password works the other way round: anyone can *open* the profile, but **leaving** it needs
the code. So a TV left on a Kids profile stays there. It's also how the device starts up next time, even with
**Ask every time** on. And if its sign-in ever goes away, the TV goes straight back into the Kids profile. To leave,
choose **Switch profile** and enter the code. If the code is forgotten, set a new one (or **No lock**) for that
profile in the admin page.

Profiles and the [channel lock](#kids-channels-and-the-channel-lock) work side by side: with both on, a channel has
to be on your profile *and* be unlocked.

### The Guest profile

**Guest** is always last on Who's watching? and never needs a PIN or password, for visitors or anyone who doesn't want
a profile. Edit it in the admin page to:

- **Hide channels from Guest**: untick them under **Channels this profile can see**.
- Change its name or picture.
- Turn it off: untick **Offer a Guest profile**. TVs that were on Guest go back to Who's watching?.

## Kids channels and the channel lock

1. Edit each channel that's fine for kids and tick **🧸 Kids channel**. The TV Guide channel is always available.
2. In **Settings → Channel lock**, choose a 4–8 digit code and tick **Lock every channel that isn't marked as a Kids
   channel**. Set how long one code entry unlocks a device for (60 minutes by default).

With the lock on:

- **Locked channels ask for the code.** Tuning to any non-kids channel on the TV page or the phone remote shows a lock
  screen with a number pad. You can also type the code on a keyboard.
- **The code unlocks that one device** for the time you chose. The guide has a **🔒 Lock** button to lock it again
  early.
- **🧸 Go to a kids channel** jumps to the next channel that's allowed.
- **Casting is covered too.** Casting a locked channel to a TV asks for the code on the phone first.
- **The settings are locked.** Changing anything in the admin page, including turning the lock off or changing the
  code, asks for the code, unless you've set an admin password.
- **The server enforces all of this**, so typing a stream address into a browser doesn't get around it. Five wrong
  codes in a row trigger a one-minute cool-down.

**Jellyfin:** Jellyfin can't ask for a code, so the playlist this app gives Jellyfin carries a private key that plays
every channel. After you first turn on the lock, click **Refresh Guide Data** in Jellyfin so it picks up the new
links. If kids use the Jellyfin app too, tick **Also hide locked channels from Jellyfin**, and Jellyfin will only
list the kids channels (refresh its guide after changing this). It's meant to keep kids out, not to stand up to a
determined adult on your network: anyone who finds the Jellyfin playlist address can use those links.

---

## Making it yours

### Themes

There are 23 built-in station themes: Bumperline Classic, Retro Cable, Groovy '70s, Sleek Futuristic, Art Deco, Corporate
Memphis, Synthwave, Teletext, Tokyo Broadcast, Frutiger Aero, Green Phosphor, Atomic Age, 8-Bit Arcade, Streamline,
Newsroom, Saturday Morning, TV Listings, Neon Diner, Desktop '95, Desktop '01, Desktop '09, Horizon 2040 and Planet Expedition '94. Each one restyles the guide channel, the weather
channel, the "Up Next" and standby cards, the "Up next" banner, the admin page, the TV page and the phone remote.

Newer ones:

| Theme | The look |
| --- | --- |
| **Streamline** | A modern streaming app: near-black, soft violet light, rounded cards and clean Outfit type |
| **Newsroom** | A network news desk: navy and red, lower-third stripes, condensed Oswald headlines |
| **Saturday Morning** | A cartoon block: sky blue, candy-coloured boxes with fat black outlines, halftone dots and zaps |
| **TV Listings** | The weekly TV magazine: cream newsprint, black rules and a bold serif (light theme) |
| **Neon Diner** | Late night at the diner: pink and mint neon, a checkerboard floor and script lettering |
| **Desktop '95** | A mid-'90s computer: teal wallpaper, grey bevelled windows and navy title bars (light theme) |
| **Desktop '01** | The early-2000s desktop: a rolling green hill under a bright blue sky, rounded blue title bars, cream windows and a big green button (light theme) |
| **Desktop '09** | The late-2000s desktop: deep blue wallpaper with swooshes of light, see-through glass panels and title bars, glossy buttons and a red close button |

<p align="center"><img src="docs/screenshots/themes-new.jpg" alt="The guide channel in Streamline, Newsroom, Saturday Morning, TV Listings, Neon Diner and Desktop '95" width="860"></p>

<p align="center"><img src="docs/screenshots/themes-desktop.jpg" alt="Desktop '01 (top) and Desktop '09 (bottom): the guide channel and an Up Next card" width="860"><br>
<img src="docs/screenshots/themes-desktop-admin.jpg" alt="The admin page in Desktop '01 and Desktop '09" width="860"><br>
<sub><b>Desktop '01</b> and <b>Desktop '09</b>: the guide, an "Up Next" card and the admin page.</sub></p>

**Horizon 2040** is broadcast from the future: deep-space navy with streams of electric-blue light, frosted glass
everywhere (the "Now on" box, Up Next cards and the weather panels show the light behind them, blurred, with a glowing
edge), pale glass listings, a glossy time bar and a luminous green signal colour for badges, progress and buttons. The
admin page, TV page and remote turn to glass too: see-through cards and menus, glowing buttons and focus rings.

<p align="center"><img src="docs/screenshots/theme-horizon2040.jpg" alt="Horizon 2040: the guide, an Up Next card, the weather channel and the admin page" width="860"></p>

**Planet Expedition '94** is a 16-bit sci-fi adventure: an alien cavern of purple pixel rock lit by glowing crystals,
a map grid of explored rooms, a row of energy tanks over the clock and a hatch door glowing on the Up Next cards.
Listings sit in bevelled steel-blue menu frames, the clock and headings use a pixel font, and on the pages every
progress bar fills with energy tanks.

<p align="center"><img src="docs/screenshots/theme-expedition94.jpg" alt="Planet Expedition '94: the guide, an Up Next card, the admin page and the TV page" width="860"></p>

Open **Appearance** in the admin page. Click a theme to preview it: the admin page restyles itself immediately, and
you see a guide channel frame and an "Up Next" card in that theme. Click **Save** to apply it. A running guide
channel switches to the new look within a few seconds, with no restart.

**One channel, different theme:** open the channel and pick a **Theme** on its Appearance tab. On a regular channel, it
changes that channel's Up Next and standby cards, its Up Next banner and its default clock font. On the guide or
weather channel, it changes the whole channel.

#### Finishes

Every theme has a finish, which sets how polished it looks on air and on the pages:

| Finish | What it does | Themes |
| --- | --- | --- |
| **Sheen** | Light from above on programme boxes and panels, a glossy time bar with lit edges, soft shadows, glowing badges, progress bars and buttons, ambient light in the theme's colours behind the pages, cards that lift when you point at them | Bumperline Classic, Groovy '70s, Sleek Futuristic, Synthwave, Frutiger Aero, Streamline, Newsroom, Neon Diner, Desktop '01, Desktop '09 |
| **Foil** | A metallic sheen in the accent colour: gold time bar, gold frames, gold headings and buttons | Art Deco |
| **Glass** | Frosted glass that shows what's behind it, blurred, with glowing edges | Horizon 2040 |
| **Matte** | Depth and soft shadows without gloss or glow, for flat-design looks | Corporate Memphis, Tokyo Broadcast, Atomic Age, Saturday Morning, Planet Expedition '94 |
| **Flat** | Exactly as drawn, because the era didn't have any of the above | Retro Cable, Teletext, Green Phosphor, 8-Bit Arcade, TV Listings, Desktop '95 |

Animations such as the card lift follow your system's **reduce motion** setting, and see-through panels turn solid
when it asks for less transparency.

<p align="center"><img src="docs/screenshots/polish-admin.jpg" alt="The admin page in Bumperline Classic (sheen) and Art Deco (foil)" width="760"></p>

### Theme builder

On **Appearance**, click **Create a theme** (or **Copy & customise** on any theme). You can change:

- **Colours** for every part of the guide channel (background, header, channel column, up to four alternating
  programme-box colours, time bar, spotlight, "now" line), the text and highlight colours, and the admin/TV page
  colours.
- **Fonts** for the pages, headings, guide listings, guide clock and the on-screen clock.
- **Style**: the shape of the programme boxes (flat, bevelled, rounded, cut corners, art deco double frame, chunky,
  glossy, pixel…), a header decoration from any built-in theme, corner rounding, spacing, neon glow, scanlines, ALL
  CAPS, genre-coloured boxes, light or dark, the logo's colour, and how the admin/TV pages look.
- **Finish**: how polished it all looks (see below), and **soft shadows** under panels.

The guide and "Up Next" previews redraw a moment after each change, and the admin page restyles itself live. Click
**Save & use for the station** to put it on air, or **Save** to keep it for later. Your themes appear alongside the
built-in ones everywhere, including each channel's **Theme** menu. A running guide channel picks up edits to the
theme it's showing within a few seconds. Deleting a theme sends anything that used it back to the station theme.

### Fonts

29 fonts are bundled, and you can add your own.

- **Your own fonts:** drop `.ttf` or `.otf` files into the `fonts` folder inside the data folder (the Appearance page
  shows the exact path), then reload the page. They're listed under "Your fonts" in every font menu.
- **Admin page, TV page and remote font:** under **Appearance → Fonts**.
- **Clock:** on a channel's Appearance tab, under **On-screen graphics → Clock**.
- **Guide and weather channels:** their own font menus on the Guide / Weather tab.
- **Bumpers:** each bumper's **Look** card has a **Font** gallery.
- **Subtitles:** a font menu on the Subtitles card.
- **Video text fonts:** **Settings → Media access & tools** sets the regular, bold and Japanese/CJK fonts used for text
  drawn into the video.

Japanese titles are always readable. If a font has no Japanese characters, those titles switch to a Japanese-capable
font (the bundled Maru Gothic if Windows doesn't have one).

### Branding

Out of the box everything says **Bumperline** / **Bumperline**. To make it your own
station, open **Appearance → Branding**:

- **Station name** and **short name.** The full name appears on the guide, in bumpers' `{station}`, on the admin page,
  and as the tuner name in Jellyfin. The short name is used for the app name, page titles and phone home-screen icons.
- **Wide logo**: the guide header, the TV page start screen and the welcome screen.
- **Small logo**: the admin header, the corner of Up Next / Stand By cards, the weather header and the remote. If you
  upload only one logo, it's used for both.
- **App icon**: the browser tab, phone home-screen icons and the TV app. It's optional. Without one, the icon is
  made from the small logo on your **brand colour**.
- **Recolour the logos to match each theme**: right for one-colour logos on a transparent background (like the
  Bumperline artwork). Untick it for full-colour logos so they keep their own colours.
- **⬇ TV app branding kit**: everything the [TV app](#tv-app-for-google-tv-and-android-tv) build needs to carry your
  name and icons.

Changes show up right away, including on the guide and weather channels while they're on the air. **Back to the
Bumperline default** removes your logos and name. Uploaded files live in `data/brand/`; the Bumperline originals in
`web/brand/` are never changed.

---

## Settings reference

**Media servers**

- **Jellyfin**: **URL** and **API key**, with **Test connection**, and **Browse library as user**: which Jellyfin
  user's view of the library to use (for example, to respect that user's library access).
- **Emby**: the same three, for Emby.
- **Plex**: **URL** and **Plex token**, with **Test connection** (it lists the libraries it can see).
- Leave a server's fields empty to not use it. See [Connect your media servers](#connect-your-media-servers).

**Station**

- **Address Jellyfin uses to reach this app**: the LAN address put into the M3U playlist, the guide and Chromecast
  streams. Set it if the automatic one is wrong.
- **Admin password** (optional): protects the admin page.
- **Days of schedule to plan ahead** (3 by default). Upcoming [marathons](#marathons) are always planned, even beyond
  this.
- **Guide data hours (XMLTV)**: how far ahead Jellyfin's guide gets listings.
- **Re-scan libraries every (hours)**: how often each channel's list of items is refreshed from Jellyfin. The refresh
  runs in the background; channels keep playing from the last list meanwhile.
- **Stop a channel after nobody watches for (s)**: how long an unwatched channel keeps encoding before it stops.

**Video**

- **Resolution**, **Frame rate**, **Video bitrate** and **Audio bitrate**.
- **Encoder**: CPU (libx264) works everywhere. Graphics cards: **NVIDIA (NVENC)** on Windows and Linux, **AMD or
  Intel graphics on Linux (VAAPI)**, **AMD (AMF)** on Windows, **Intel Quick Sync (QSV)**, or **Apple VideoToolbox** on
  a Mac. **🔍 Find encoders that work here** tries each one this computer might have and offers a **Use this** button
  for the ones that work (then click **Save settings**). If the chosen encoder can't start, channels use the CPU
  and a warning here says why.
- **Graphics device (Linux VAAPI)**: **Automatic** picks the AMD graphics if the computer has them, else Intel. On a
  computer with both a processor's built-in graphics and a graphics card, choose the one you want from the list.
- **Speed preset**: faster presets use less CPU.
- **Deinterlace old TV recordings** and **Convert HDR to SDR** (tone mapping).

**Media access & tools**

- **How to read media**: **Stream from Jellyfin** (works anywhere) or **Read files directly** (same machine or a
  shared drive; faster).
- **Path mappings for direct mode**, one per line, `Jellyfin path => local path`, for when the paths Jellyfin reports
  differ from how this machine sees the files.
- **ffmpeg path**: leave empty to find it automatically.
- **Font**, **Bold font** and **Japanese/CJK font** for text drawn into the video.

**🔒 Channel lock (kids mode)**: see [Kids channels and the channel lock](#kids-channels-and-the-channel-lock).

**⏭ Skip button**: whether viewers can skip, and how often. See [Picking subtitles and
skipping](#picking-subtitles-and-skipping).

**Chromecast**

- **Chromecast IP addresses** (optional): for TVs that aren't found automatically.
- **Stream format for Chromecast**: try another one if a TV rejects the stream.
- **Restart the stream automatically if a TV's picture freezes or gets stuck loading** (on by default).

**🌤 Weather maps**: the **CARTO map key** for the street maps under the radar.

**▶ YouTube**: what's installed for [YouTube](#youtube), **Upload cookies.txt…** / **Remove sign-in**, **Test
playback**, **Update YouTube support**, and [Smooth playback](#smooth-youtube-playback): streaming through this server,
downloading the next video, and the download folder's size limit.

**🗄 Backup & restore**: see [Backup and restore](#backup-and-restore).

**🧹 Maintenance: ↻ Restart server** stops every channel, stream and Chromecast connection and starts the server
fresh, like closing and reopening it. It takes about 10 seconds; the page reconnects by itself, browser viewers
reconnect, and Chromecasts that were casting are put back on the same channel. It works however you start the server
(start.bat, the Windows startup task, start.sh or systemd), because `broadcast.py` restarts itself.

---

## Backup and restore

**Settings → 🗄 Backup & restore** keeps everything you've set up safe, and moves it to another computer.

**What's in a backup:** settings, channels (sources, time slots, marathons, balancing...), bumpers, themes, profiles
and their pictures, channel logos, branding artwork, uploaded fonts, the YouTube sign-in, the results of splitting
commercial compilations, and each channel's current schedule. **What isn't:** your videos and music, which stay in
Jellyfin and on disk (a backup only points at them), and caches and logs, which rebuild themselves.

**Making one**

- **⬇ Download a backup** saves a zip to your computer.
- **Save a backup on this server** keeps one in the server's `data/backups` folder.
- **Include passwords and keys** (on by default) puts the Jellyfin API key, the admin password, the map key and the
  YouTube sign-in in the backup, so a restore on a new computer works straight away. Keep such a file somewhere safe.
  Untick it to leave them out; restoring that backup then keeps the passwords and keys the server already has.

**Automatic backups** run **every day** (the default) or **every week**, and the last 7 (or however many you choose)
are kept. **Also copy them to this folder** puts a copy on another drive or a NAS share as well, for example
`D:\Backups\Bumperline` or `\\NAS\backups`, keeping the same number there. If one fails, the backups list says why.

**Restoring**

- Click **Restore** next to a backup in **Backups on this server**, or **⬆ Restore from a file…** to upload one. The
  file is checked first, and you see when it was made, from which computer, with which version, and what's in it.
- **Restore and restart** saves a backup of how things are right now (listed as **Before a restore**, so you can go
  back), then restarts the server with the backup's files. It takes about 10 seconds, and the admin page reloads when
  it's back.
- The library lists, posters and title cards are fetched and drawn again after a restore; that's automatic.

**Moving to a new computer:** install the app on the new computer, download a backup on the old one (with passwords
and keys), then restore it on the new one. If the new computer reads files from different paths (direct media
access) or has its music in another folder, update those paths in Settings and the channel settings afterwards. If
Jellyfin ran on the old computer, the backup's Jellyfin address is `http://localhost:8096`; on the new computer,
change **Settings → Jellyfin URL** to the old computer's address (for example `http://192.168.1.20:8096`) and click
**Test connection**.

---

## Updates

The server keeps itself up to date from the project on GitHub. **Settings → Updates** shows the version you're
running, the newest version with what's new in it, and when it last checked (every six hours). When a new version is
out, the menu on the left shows **Version … is ready**.

**Which versions:** *Every new version* (the default) follows the project's `main` branch: each version pushed there is
offered, and the notes are its change descriptions. The download is exactly the commit that was checked.
*Published releases only* waits for a release to be published on GitHub, for a slower, hand-picked pace.

| When there's a new version | What happens |
| --- | --- |
| **Tell me; I'll install it** (the default) | You see it and its notes; **Install … now** installs it |
| **Install it by itself** | It installs at the hour you pick (4 AM unless you change it), once nobody is watching |
| **Don't check** | The server never looks for updates |

**Installing** takes about half a minute:

1. The server downloads the new version and checks it: it must be the version it says it is, and every Python file must
   work with your Python. A bad download is refused, and nothing changes.
2. It backs up your settings (a backup marked *before an update*, under **Backup & restore**).
3. It keeps a copy of the files it's about to replace, for **Roll back**.
4. It writes the new files over the old ones, and installs new Python packages if the new version needs any.
5. It restarts (about 10 seconds). Anyone watching sees a short interruption, and browsers reconnect by themselves.

Your data folder (settings, channels, schedules, backups), the Python environment, the TV app you built and its signing
key are never touched. Files a release no longer has are removed, but only files an earlier update put there.

**Roll back to …** puts back the version that was running before the last update and restarts. Only the most recent
update can be rolled back.

**A git checkout** (a copy made with `git clone`) is updated with `git pull --ff-only` instead, unless you've changed
files yourself; then you're asked to update it yourself.

**Get updates from** is for a fork: put its GitHub `owner/repo` there. Updates come from its `main` branch (or its
latest release, with *Published releases only*).

### The TV app

**Settings → Updates → TV app** shows the version of the app built on this server and the version in the source.
When an update brings a newer app, the server rebuilds `web/app/Bumperline.apk` by itself, with your branding, if this
computer can build it. The card lists anything missing:

- **A Java JDK.** Any current one works (17, 21, 25, 27…), from adoptium.net, Oracle or Microsoft. The server finds it
  even if you installed it while the server was running: besides its own PATH, it checks JAVA_HOME, the current PATH
  in the Windows registry and the usual install folders. The card shows which one it found.
- **The build tools.** **Download the build tools** fetches them (about 90 MB, once) into `.cache\bumperline-tools` in
  the home folder of the account the server runs as. Each file is checked against its known checksum.
- **The app's signing key.** `android-tv/keystore.properties` and its `.keystore` file (or
  the fixed key file that versions before 1.14 made). An app signed with a different key won't install over the one on your TVs, so if you built the app
  on another computer, copy those files from there.

**Rebuild the TV app now** builds it on demand. Once the card has nothing missing, later versions build themselves.

The TVs then offer the new app (see [TV app updates](#tv-app-for-google-tv-and-android-tv)). Untick **Offer the newer
app on the TVs** to stop that.

---

## Performance

- **Encoding only happens when someone watches.** Each watched channel runs one ffmpeg encode, shared by all of its
  viewers. Idle channels cost nothing. A modern quad-core CPU handles a few 720p channels with libx264 at the
  `veryfast` preset.
- **Use your GPU** if you have one: **Settings → Video → Encoder**: NVENC (NVIDIA), QSV (Intel) or AMF (AMD) on
  Windows, and NVENC (NVIDIA) or VAAPI (AMD and Intel) on Linux. **🔍 Find encoders that work here** tells you which
  ones this computer has.
- **⚡ Tune for this computer** (**Settings → Video**) does the choosing for you. Say how many channels are usually
  watched at the same time and click it. It notes the processor, memory and graphics cards, finds the encoders that
  work, and times each one doing a channel's real work (scaling a 1080p picture, the logo and clock, the sound) at 720p
  and 1080p with a few speed presets (on NVIDIA, ultrafast and superfast are the same setting). It measures two things:
  how fast one channel runs by itself (part of every channel runs on a single core, so that sets a limit however many
  cores there are) and how much of the processor one channel keeps busy (which decides how many fit side by side).
  With a graphics-card encoder it also tries decoding on the card. Then it runs the best candidate that many times at once to check it keeps up,
  and suggests the encoder, resolution, preset and bitrate that look best with room to spare: sharper first, a
  graphics card over the processor when both manage, then the better-looking preset. **Use these settings** fills
  them in; **Save settings** switches. It takes one to three minutes; run it while nobody's watching, because channels
  being watched slow the tests. **All test results** shows every speed (1× just keeps up) and how many channels each
  setting should manage. The estimate leaves room for heavier shows (4K, HEVC, HDR) and for Jellyfin itself. GeForce
  cards encode at most 8 streams at once for the whole computer, Jellyfin's own transcoding included.

  ![Tune for this computer](docs/screenshots/settings-tune.png)
- **Decode the video on the graphics card too** (**Settings → Video**, with any graphics-card encoder): the card reads
  the video as well as writing it, so the processor only scales it and draws the logo, clock and subtitles. That
  leaves room for more channels. NVIDIA uses NVDEC; on Windows, AMD and Intel cards use DirectX video decoding
  (D3D11VA); on Linux, VAAPI; on a Mac, VideoToolbox. It's checked when channels start; if the card can't (no driver,
  a backup restored on another computer), the processor decodes as before. Only video every card of that kind
  handles goes to it (H.264, HEVC, VP9, MPEG-2 and, depending on the card, VC-1 and VP8); AV1 and anything unusual
  stay with the processor, and a program the card still can't decode is restarted straight away with the processor
  decoding it. YouTube videos are decoded by the processor.
- **AMD on Windows (AMF)** uses the speed preset too: up to **veryfast** is AMF's *speed* setting, **faster** and
  **fast** are *balanced*, **medium** is *quality*. The tuner tries all three.
- **Less work on every channel, whatever the encoder**: a source with more frames per second than the channel (a 60 fps
  video on a 30 fps channel) drops the extra frames before scaling and drawing, which roughly halves that work; HDR
  video is shrunk before it's tone-mapped, about a quarter of the work for a 4K film; and the logo is prepared once
  instead of for every frame.
- **Bitrates** it suggests (and good starting points by hand): 480p 1,800 kbps, 720p 3,500, 1080p 6,500 at 30 fps;
  about one and a half times that at 50 or 60 fps; about 15% more for a graphics-card encoder, which needs a little
  more for the same picture.
- **AMD graphics on Linux** work through VAAPI with the open-source Mesa drivers that come with most distributions.
  If VAAPI isn't offered or doesn't work, install your distribution's Mesa VA-API driver (for example
  `libva-mesa-driver` on Arch, `mesa-va-drivers` on Debian/Ubuntu), and make sure the user that runs the server is in
  the `render` group (`sudo usermod -aG render $USER`, then log out and back in).
- **Direct file access** (**Settings → Media access**) is faster than streaming from Jellyfin when both apps run on
  the same box. Add path mappings if the paths Jellyfin reports differ from how this machine sees the files.
- **Saving is instant**: see [The channel editor](#the-channel-editor).
- **Startup doesn't wait for Jellyfin.** Each channel's last library list is kept on disk and used straight away, and
  a fresh copy is fetched in the background (at most two channels at a time) when it's older than **Re-scan libraries
  every (hours)**. Admin and TV pages never wait for a library query; they show what's planned so far. The music
  loudness check starts two minutes after startup. `start.bat` and `start.sh` only run `pip install` when
  `requirements.txt` has changed.

---

## How it works

```
Jellyfin library ──► scheduler ──► persistent timeline per channel (3 days ahead, saved in data/state)
                                      │
viewer tunes in ──► session: one ffmpeg per program (seeks to the right spot, scales, logo + clock overlays)
                                      │   pieces are stitched into one continuous MPEG-TS stream
                                      ▼
                       /stream/<channel>.ts ──► Jellyfin Live TV, VLC, browser TV page
                       /iptv/xmltv.xml      ──► Jellyfin's program guide
```

- Schedules are planned ahead and saved, so the guide is always accurate and tuning in drops you into the middle of
  whatever is "on". When the library changes, only the future schedule is affected.
- If a program can't be played (a broken or missing file, a YouTube error), the channel moves straight on to the next
  program, and everything after it moves up (time slots and marathons keep their times). After 5 failures in a row
  it shows a "Please Stand By" colour-bars card until the next program instead. Details go to that channel's **Log**.
- Everything the app stores is in the `data` folder: settings, channels, schedules (`data/state`), cached library
  lists, logos, fonts and branding. Delete `data/state` to throw away all schedules.

---

## Troubleshooting

- **"⚠ … can't start on this computer" under Settings → Video** (or "Cannot load libcuda.so.1" in the log): the
  hardware encoder chosen there doesn't work on this computer, often after restoring a backup from another machine.
  Channels keep playing on the CPU (libx264) meanwhile. Pick an encoder this computer has: **CPU**, **VAAPI** for
  Intel or AMD graphics on Linux, or **NVIDIA (NVENC)** once the NVIDIA driver is installed (on Linux, the package
  that provides `libcuda.so.1`, e.g. `nvidia-utils`).
- **"ffmpeg not found"**: set the path in Settings, for example `C:\Program Files\Jellyfin\Server\ffmpeg.exe`.
- **Other devices can't reach the server** (but it works on the server itself): Windows Firewall. Run
  `powershell -ExecutionPolicy Bypass -File scripts\open-firewall.ps1` from an administrator PowerShell, or re-run the
  startup installer. Add `-Check` to the installer to see the current state.
- **"certificate verify failed" / "certificate has expired"** (weather, maps): Python's list of trusted certificates
  is out of step with Windows'. This happens most when the server runs from the startup task. The app checks
  certificates the way Windows does (the `truststore` package) and falls back to Mozilla's list (`certifi`). Both are
  installed by `start.bat`, and by `install-windows-startup.ps1` each time you run it.
- **Weather not updating**: the Weather tab's **📍 Check location & weather** shows the last error for the forecast,
  alerts and radar.
- **A weather screen is missing**: **Weather alerts** only shows while an alert is active, and **Future radar** is
  skipped outside the US or while the forecast radar service sends no images. **📍 Check location & weather** says
  which.
- **Jellyfin can't load the M3U or the guide**: from the Jellyfin machine, check that
  `http://<broadcast-server>:8420/iptv/channels.m3u` opens in a browser. If it doesn't, check the firewall and the
  "Address Jellyfin uses" setting.
- **Channel stuck on "Please Stand By"**: open the channel's **Log**. The usual causes are a wrong API key, a path
  mapping problem in direct mode, or an unsupported encoder choice.
- **A program doesn't play right**: **⏭ Skip what's on**, or **Rebuild including now**, on the channel's Scheduling tab.
- **Japanese titles show boxes**: this shouldn't happen any more, because the bundled Maru Gothic font covers Japanese.
  For Chinese or Korean titles, set a CJK font in Settings. On Windows, Yu Gothic, Meiryo or Malgun Gothic are found
  automatically. On Linux, install `fonts-noto-cjk`.
- **"No matching distribution found for PyChromecast"**: your Python is older than the newest PyChromecast
  supports. The app works with PyChromecast 13.1 on Python 3.8–3.10, and `start.bat` installs that automatically.
  If pip still fails, the app starts without casting. Installing Python 3.12 (`winget install Python.Python.3.12`)
  and deleting the `.venv` folder gets you the newest version.
- **YouTube videos stop playing**, or "Please Stand By" on YouTube programs: **Settings → YouTube → Update YouTube
  support**, then **Test playback**. If it asks you to confirm you're not a bot, or the video is private,
  age-restricted or members-only, [sign in](#youtube). The channel's Log has the exact message.
- **A channel says someone is watching, but nobody is**: click the **● watching** badge to see who. The usual
  suspects:
  - **Jellyfin**: a Jellyfin app (often a TV left on Live TV, or a recording) is still playing it. Stop it there.
  - **TV app**: the TV was put to standby while on the channel. Versions of the app before 1.3 kept playing in
    standby, so rebuild and reinstall the app.
  - **A forgotten browser tab** with `/tv` open.
  Anything that stops reading is let go after 45 seconds by itself. A device that hangs up while the channel is
  stalled is noticed within a few seconds, and a TV that reconnects replaces its old connection, so one TV no longer
  shows up as dozens of viewers after a stall.
- **A channel buffers, then plays again by itself; "↻ Stalled and restarted itself" on its card**: the program's
  source stopped sending for 10 seconds, or a YouTube video only trickled in, so the channel started the program
  again where the schedule is, with fresh YouTube links. That's what restarting the channel by hand did. A program
  whose source drops out for good partway (for example YouTube links expiring during a very long video) is picked
  up the same way instead of showing "Please Stand By" for the rest of it. After 4 restarts in 30 minutes it stops
  trying and says so in the channel's Log, because then the cause isn't a passing hiccup: check **Encoding at only
  …× real time** on the card (the computer can't keep up), or the YouTube steps below. Messages such as `[tls] Unable
  to read from socket` in the Log are YouTube's servers closing a long download, which ffmpeg reconnects by itself.
- **Clock shows the wrong time**: the clock uses the Broadcast machine's time zone.
- **Something went wrong after a change**: restore last night's automatic backup (**Settings → 🗄 Backup &
  restore**), or the **Before a restore** one if a restore was the change.
- **Forgot a profile's PIN or password**: in the admin page, **Profiles → Edit**, type a new one (or choose
  **No lock**) and save. The admin doesn't need the old code.
- **A TV is stuck on a Kids profile**: that's on purpose. Choose **Switch profile** and enter the profile's code,
  or remove the code in the admin page.
- **Profile pictures can't be uploaded in the TV app**: the TV app has no file picker. Upload on a phone or computer
  (TV page or admin page), or add the picture to **Pictures to choose from**.
- **The admin page looks out of date after an update**: reload it once (Ctrl+F5). From 1.19.2 on, it reloads itself.

## Known limitations

- The browser TV page can't play on iPhone. Use Jellyfin's Live TV there, or cast from the iPhone.
- Hardware encoders depend on your drivers and ffmpeg build. If one fails, switch back to CPU.
- Screen off isn't available while casting to a Chromecast.
- Future radar and severe weather alerts are US-only.
- Plex: text subtitle tracks inside a video show from the second time it plays (see [Subtitles](#subtitles)). Music
  videos stored as extras in Plex music libraries aren't offered as sources; put them in a movie or "other videos"
  library. Libraries are read as the account the Plex token belongs to.
- Profiles hide channels on the TV page, the phone remote and the TV app. The guide *channel* is one picture shared by
  everyone, so it still lists every channel. Jellyfin, Plex and IPTV apps don't use profiles.
- Profiles keep channels out of sight; they aren't security against someone on your network who knows the stream
  addresses. Use the [channel lock](#kids-channels-and-the-channel-lock) for that.
