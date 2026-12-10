# herdr-radio

Open the palette and run `herdr-radio: open` to play internet radio stations from a small radio set in a popup. Pick a station, press play, and the audio plays through mpv with no window. Stop, previous and next are on the set. The stations are grouped by genre in a CHANNELS list.

![herdr-radio](preview.png)

## What you see

A popup, 360 px wide and 370 px high, centered over the window. It looks like a wooden radio.

- **Top bar**: "HERDR" in brass on the left, "Radio" in cream on the right.
- **Dial**: a cream panel with a gold frame. At the top left, "88 · 108 MHz"; at the top right, an "ON AIR" pill that is grey when nothing plays. A row of tick marks runs across it with a red needle. Under the tick marks, the station name in bold (`— no station —` when nothing is chosen, `error` when playback failed), and below it the status line in small grey text: `stopped`, `starting <station>…`, `playing: <station>`, `error: <message>`, or `no stations in config.json` when the list is empty.
- **Transport**: a dark panel with four round brass buttons in a row: `◀◀` (previous), `▶` (play), `■` (stop), `▶▶` (next). The play button is highlighted while a station plays.
- **Channels bar** (bottom): "CHANNELS" in brass on the left, the current genre and a small arrow on the right. Pressing it opens the channel list.
- **Channel list** (opens over the set): one block per genre with its name in brass and a ✕ to close; each station is a row with its name in cream, and the row that is playing has an amber background with dark text.
- **Colors**: wood brown background, cream dial, brass rings and text; the "ON AIR" pill and the playing button turn amber while a station plays.

## How it behaves

- **Opening**: reads the genre list and station list (see Built from). The set starts stopped with "— no station —".
- **Play**: starts the chosen station (or the current one) with mpv, audio only, in the background. The status shows `starting <station>…`, then `playing: <station>`.
- **Stop**: ends the mpv process this mod started. It finds it by a title marker, so other mpv windows are not touched.
- **Previous / next**: move to the station before or after the current one in the list, and play it.
- **Channels**: pick a station in a genre to play it; ✕ closes the list.
- **Escape**: closes the channel list if it is open; otherwise does nothing. Ctrl+Q and ✕ ask before closing the window.
- **Errors**: if mpv is missing or fails to start, the status shows `error: <message>` and the dial reads `error`.

## Built from

- **mod.json**: `place: "none"`, `overlay: { kind: "popup", width: 360, height: 370 }`, one palette entry: title `herdr-radio: open`, command `mod.open`, args `{ "name": "herdr-radio" }`, words `herdr-radio herdr-radio`.
- **main.js** imports `View`, `div` from `gpui-kit`; `v_flex`, `h_flex` from `gpui-base`; `exec`, `readTextFile`, `theme`, `props`, `openOverlay` from `herdr`.
- **Station data**: genres from `config.json` in `%APPDATA%\herdr\plugins\config\herdr-radio\` (key `genres`), else `src/genres.json` in the plugin repo, else a flat list of stations from `config.json` / `config.example.json` (key `stations`). Each station has a `name` and a `url`.
- **ROOT**: a constant at the top of `main.js`, `const ROOT = "C:/work/app/herdr-radio";`. Change it to the folder where you cloned the herdr-radio repo.
- **Playback**: `exec("powershell", …)` starts `mpv.exe` detached, audio only, no console window, with the title `--title=herdr-radio`. The mpv path is looked up in `C:\Program Files\MPV Player\mpv.exe` and `C:\Program Files\mpv\mpv.exe`.
- **Stop**: `exec("powershell", …)` lists mpv processes with that title and stops them.
- **Key**: `on_key_down`: Esc closes the channel list if it is open; `e.keystroke === "ctrl-q"` asks before closing the window.
- **Art**: no images; the dial, ticks and buttons are `div()` shapes with rounded corners, borders and shadows from the colors above.
- **Shipped mods used**: none.

## Install

herdr-app reads mods from `%USERPROFILE%\.config\herdr-app\mods\<name>\`. The installed folder must be a junction to this repo's `mods/herdr-radio`, so edits land in the repo:

```powershell
New-Item -ItemType Junction -Path "$env:USERPROFILE\.config\herdr-app\mods\herdr-radio" -Target "C:\work\app\herdr-radio\mods\herdr-radio"
```

Check: `herdr-app check mods/herdr-radio` (from the repo root) must print `check passed`.

## Watch out

- **The mod plays audio and runs programs.** It starts `mpv` and `powershell` on this PC and reads `config.json` in `%APPDATA%` plus the plugin folder. Tell the person this before adding it.
- **mpv must be installed** at one of the two paths above. Installs elsewhere (for example through a package manager) are not found. ffplay is not used by this mod.
- **Windows only as written**: the paths and the PowerShell commands are Windows-specific.
- **Stations are streams**: a station that is offline shows `error: …`; the list does not check streams in advance.
- **Keep the clone path in step**: `ROOT` must point at the plugin repo; the station fallback and genres come from there.
- **Build check**: `herdr-app check <mod folder>` must pass before the mod is used.

## Done when

- `herdr-app check` on the mod folder passes.
- Opening the popup shows the set with "— no station —" and the CHANNELS bar.
- Pressing play on a station shows `playing: <station>`, lights "ON AIR" amber, and you hear the stream through mpv.
- Pressing stop ends the sound, and the status returns to `stopped`.
- With no stations in the config, the status reads `no stations in config.json`.
- Previous and next move to the neighbouring station and play it.
- The channel list opens from CHANNELS, lists the genres, and picking a station plays it.
- With mpv missing, pressing play shows `error` and nothing crashes.
- Escape closes the channel list. It never closes the window; Ctrl+Q and ✕ ask first.
