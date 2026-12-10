// herdr-app view for herdr-radio: pick a station to play it with mpv, stop, see status.
// Stations come from the plugin's config.json (APPDATA), else config.example.json in this repo.

import { View, div, svg } from "gpui-kit";
import { v_flex, h_flex } from "gpui-base";
import { exec, readTextFile, theme, props, openOverlay } from "herdr";

// Ctrl+Q and ✕ ask before closing this window (the shipped confirm mod runs the close on Enter). Esc only closes the channel list.
function svgOf(path, size, color) {
  return div().text_color(color).flex().items_center().justify_center().child(svg(path).size(size));
}

const askClose = () => openOverlay({ mod: "confirm", kind: "dialog", props: { title: "Close this window?", detail: "Enter closes it. Esc keeps it open.", command: { name: "overlay.close", args: { id: props().overlay } } } });

// Where the herdr-radio repo is cloned. Change this to your own path.
const ROOT = "C:/work/app/herdr-radio";
const MPV_PATHS = ["C:\\Program Files\\MPV Player\\mpv.exe", "C:\\Program Files\\mpv\\mpv.exe"];
const TITLE = "--title=herdr-radio";

// PowerShell single-quoted literal: double any embedded single quote.
const q = (s) => "'" + String(s).replace(/'/g, "''") + "'";

function ps(script) {
  return exec("powershell", ["-NoProfile", "-WindowStyle", "Hidden", "-Command", script], { timeout: 15000 });
}

// Kills mpv processes started by this mod (matched by the title marker in their command line).
const STOP_SCRIPT =
  "Get-CimInstance Win32_Process | Where-Object { $_.Name -eq 'mpv.exe' -and $_.CommandLine -like '*" + TITLE + "*' } | " +
  "ForEach-Object { Stop-Process -Id $_.ProcessId -Force }";

// Detached mpv, audio only, no console window.
function startScript(url) {
  const pick = "$exe = $null; " + MPV_PATHS.map((p) => "if (-not $exe -and (Test-Path " + q(p) + ")) { $exe = " + q(p) + " }").join("; ") +
    "; if (-not $exe) { throw 'mpv.exe not found' }; ";
  return pick +
    "Start-Process -WindowStyle Hidden -FilePath $exe -ArgumentList @('--no-video','--no-terminal','--really-quiet','" +
    TITLE + "'," + q(url) + ")";
}

export default class RadioView extends View {
  init(_props, cx) {
    this.handle = cx.focus_handle();
    this.stations = [];
    this.chOpen = false; // channel picker shown over this panel
    this.genres = [];
    this.genre = null;
    this.playing = null; // name of the station this view started, or null
    this.status = "loading stations…";
    cx.spawn(async (cx) => {
      this.genres = await loadGenres();
      this.pickGenre(this.genres[0]);
      this.status = this.stations.length ? "stopped" : "no stations in config.json";
      cx.notify();
    });
  }

  play(station, cx) {
    this.status = "starting " + station.name + "…";
    cx.notify();
    cx.spawn(async (cx) => {
      const r = await ps(STOP_SCRIPT + "; " + startScript(station.url)).catch((e) => ({ stderr: String(e) }));
      const err = (r.stderr ?? "").trim();
      this.playing = err ? null : station.name;
      this.status = err ? "error: " + err.split("\n")[0] : "playing: " + station.name;
      cx.notify();
    });
  }

  stop(cx) {
    cx.spawn(async (cx) => {
      await ps(STOP_SCRIPT).catch(() => null);
      this.playing = null;
      this.status = "stopped";
      cx.notify();
    });
  }

  pickGenre(genre) {
    this.genre = genre ? genre.name : null;
    this.stations = genre ? genre.stations : [];
    this.index = undefined;
  }

  step(delta, cx) {
    if (!this.stations.length) return;
    this.index = ((this.index ?? -1) + delta + this.stations.length) % this.stations.length;
    this.play(this.stations[this.index], cx);
  }

  render(cx) {
    // Vintage radio look (orca-radio design A): wood cabinet, brass rings, cream dial, red needle, amber lamp.
    const C = { wood: "#5a3a22", woodDark: "#3e2614", brass: "#c9a25a", brassDark: "#b8924a", cream: "#f3e6c4",
      needle: "#b3261e", amber: "#ffb24a", ink: "#2b1a0e", bakelite: "#2a1c12" };
    const on = this.playing != null;
    const name = on ? this.playing : (this.status.startsWith("error") ? "error" : "— no station —");
    const btn = (label, id, onClick, active) => div().id(id).w(52).h(52).rounded(26).flex().items_center().justify_center()
      .border(3).border_color(active ? C.amber : C.brass).bg(C.bakelite).text_color(C.cream).text_size(16)
      .shadow_md().on_click(onClick).child(label);
    const scale = Array.from({ length: 19 }, (_, i) => div().w(1).h(i % 3 === 0 ? 14 : 8).bg(C.ink).opacity(0.7));
    // Needle moves along the dial to the current channel's position (left when stopped).
    const span = 440;
    const pos = this.stations.length > 1 && this.index != null ? (this.index / (this.stations.length - 1)) * span : 0;
    const needle = div().id("herdr-radio-needle").absolute().top(40).left(pos + 14).w(2).h(56).rounded(1)
      .bg(C.needle).opacity(on ? 1 : 0.55).shadow_md();
    const closeBtn = () => div().id("herdr-radio-close").size(26).flex().items_center().justify_center().rounded(7)
      .border(1).border_color(C.brassDark).bg(C.woodDark).hover((el) => el.bg(C.brassDark)).cursor_pointer()
      .on_click(() => askClose()).tooltip("Close")
      .child(svgOf("icons/lucide/x.svg", 13, C.cream));
    const card = v_flex()
      .id("herdr-radio").relative()
      .track_focus(this.handle)
      .on_key_down((e) => { if (e.key === "escape" && this.chOpen) return (this.chOpen = false, cx.notify()); if (e.keystroke === "ctrl-q") return askClose(); })
      .w(360).p(12).gap(12).rounded(14).bg(C.wood).text_size(12).shadow_md()
      .child(h_flex().items_center().justify_between()
        .child(div().text_color(C.brass).font_bold().text_size(13).child("HERDR"))
        .child(h_flex().gap(8).items_center()
          .child(div().text_color(C.cream).text_size(11).child("Radio"))
          .child(closeBtn())))
      .child(v_flex().relative().p(12).gap(8).rounded(10).bg(C.cream).border(3).border_color(C.brassDark)
        .child(h_flex().justify_between().items_center()
          .child(div().text_color(C.ink).text_size(10).font_bold().child("88 · 108 MHz"))
          .child(div().px(8).h(18).rounded(9).flex().items_center().text_size(10).font_bold()
            .bg(on ? C.amber : C.ink + "22").text_color(on ? C.ink : C.ink + "88")
            .child("ON AIR")))
        .child(h_flex().h(28).items_end().justify_between().children(scale))
        .child(div().text_color(C.ink).font_bold().text_size(14).truncate().child(name))
        .child(div().text_color(C.ink).opacity(0.7).text_size(10).truncate().child(this.status))
        .child(needle))
      .child(v_flex().p(10).gap(10).rounded(10).bg(C.woodDark).border(1).border_color(C.brassDark)
        .child(div().h(14).rounded(4).bg(C.ink).opacity(0.6))
        .child(h_flex().gap(14).justify_center()
          .child(btn("◀◀", "herdr-radio-prev", (_e, cx) => this.step(-1, cx), false))
          .child(btn("▶", "herdr-radio-play", (_e, cx) => this.stations.length && this.play(this.stations[this.index ?? 0], cx), on))
          .child(btn("■", "herdr-radio-stop", (_e, cx) => this.stop(cx), false))
          .child(btn("▶▶", "herdr-radio-next", (_e, cx) => this.step(1, cx), false))))
      .child(h_flex().id("herdr-radio-channels-open").px(12).h(34).items_center().justify_between().rounded(8)
        .bg(C.woodDark).border(1).border_color(C.brassDark).on_click((_e, cx) => { this.chOpen = true; cx.notify(); })
        .child(div().text_color(C.brass).text_size(11).font_bold().child("CHANNELS"))
        .child(div().text_color(C.cream).text_size(11).child(`${this.genre ?? "—"} · ${this.stations.length} ▸`)))
      .children(this.chOpen ? [
        div().id("herdr-radio-channels-scrim").absolute().inset_0().bg(C.ink + "99").rounded(0)
          .on_click((_e, cx) => { this.chOpen = false; cx.notify(); })
          .child(v_flex().id("herdr-radio-channels").absolute().top(40).left(20).right(20).bottom(20)
            .p(12).gap(8).rounded(12).bg(C.wood).border(2).border_color(C.brass)
            .on_click((_e, cx) => cx.stop_propagation())
            .child(h_flex().justify_between().items_center()
              .child(div().text_color(C.brass).font_bold().text_size(13).child("CHANNELS"))
              .child(div().id("herdr-radio-channels-close").px(8).h(24).rounded(6).flex().items_center()
                .bg(C.woodDark).text_color(C.cream).on_click((_e, cx) => { this.chOpen = false; cx.notify(); }).child("✕")))
            .child(h_flex().gap(6).flex_wrap().children(this.genres.map((g) => {
              const active = g.name === this.genre;
              return div().id("herdr-radio-genre-" + g.name).px(10).h(26).rounded(13).flex().items_center()
                .text_size(11).bg(active ? C.amber : C.woodDark).text_color(active ? C.ink : C.cream)
                .on_click((_e, cx) => { this.pickGenre(g); cx.notify(); }).child(g.name);
            })))
            .child(div().flex_1().min_h(0).overflow_y_scroll().rounded(10).bg(C.woodDark).p(6)
              .child(v_flex().gap(2).children(this.stations.map((s, i) => {
                const active = this.playing === s.name;
                return h_flex().px(10).h(34).gap(10).items_center().rounded(6)
                  .bg(active ? C.amber + "33" : C.woodDark)
                  .id("herdr-radio-station-" + i)
                  .on_click((_e, cx) => { this.index = i; this.chOpen = false; this.play(s, cx); })
                  .child(div().size(8).rounded(4).bg(active ? C.amber : C.brass))
                  .child(div().flex_1().min_w(0).text_color(active ? C.amber : C.cream).child(s.name));
              })))))
      ] : []);
    // Fixed-size card, centred in whatever pane the mod is shown in.
    return v_flex().size_full().items_center().justify_center().bg(theme().popover).child(card);
  }
}

// config.json from the plugin's config dir (%APPDATA%\herdr\plugins\config\herdr-radio), else the example in this repo.
async function loadStations() {
  const appdata = (await ps("$env:APPDATA").catch(() => ({ stdout: "" }))).stdout.trim();
  const candidates = [
    appdata && appdata + "\\herdr\\plugins\\config\\herdr-radio\\config.json",
    ROOT + "/config.json",
    ROOT + "/config.example.json",
  ].filter(Boolean);
  for (const path of candidates) {
    const text = await readTextFile(path).catch(() => null);
    if (text == null) continue;
    try {
      const list = JSON.parse(text.replace(/^\uFEFF/, "")).stations;
      if (Array.isArray(list)) return list.filter((s) => s && s.name && s.url);
    } catch { /* malformed file: try the next one */ }
  }
  return [];
}

// Genres for the panel: config.json "genres" (APPDATA), else the plugin's src/genres.json. Falls back to the flat station list.
async function loadGenres() {
  const appdata = (await ps("$env:APPDATA").catch(() => ({ stdout: "" }))).stdout.trim();
  const candidates = [
    appdata && appdata + "\\herdr\\plugins\\config\\herdr-radio\\config.json",
    ROOT + "/src/genres.json",
  ].filter(Boolean);
  for (const path of candidates) {
    const text = await readTextFile(path).catch(() => null);
    if (text == null) continue;
    try {
      const list = JSON.parse(text.replace(/^﻿/, "")).genres;
      const genres = (Array.isArray(list) ? list : [])
        .filter((g) => g && typeof g.name === "string" && Array.isArray(g.stations))
        .map((g) => ({ name: g.name, stations: g.stations.filter((s) => s && s.name && s.url) }))
        .filter((g) => g.stations.length);
      if (genres.length) return genres;
    } catch { /* malformed file: try the next one */ }
  }
  const flat = await loadStations();
  return flat.length ? [{ name: "Stations", stations: flat }] : [];
}
