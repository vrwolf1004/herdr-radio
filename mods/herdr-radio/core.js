// Pure helpers for herdr-radio: PowerShell text for mpv, station and genre cleaning, station stepping and the dial
// needle position. No herdr calls and no drawing here; main.js keeps the screen and herdr's exec and readTextFile.

// PowerShell single-quoted literal: double any embedded single quote.
export const psQuote = (s) => "'" + String(s).replace(/'/g, "''") + "'";

// Kills mpv processes started by this mod (matched by the title marker in their command line).
export function stopScript(title) {
  return "Get-CimInstance Win32_Process | Where-Object { $_.Name -eq 'mpv.exe' -and $_.CommandLine -like '*" + title + "*' } | " +
    "ForEach-Object { Stop-Process -Id $_.ProcessId -Force }";
}

// Detached mpv, audio only, no console window. exePaths are tried in order.
export function startScript(url, exePaths, title) {
  const pick = "$exe = $null; " + exePaths.map((p) => "if (-not $exe -and (Test-Path " + psQuote(p) + ")) { $exe = " + psQuote(p) + " }").join("; ") +
    "; if (-not $exe) { throw 'mpv.exe not found' }; ";
  return pick +
    "Start-Process -WindowStyle Hidden -FilePath $exe -ArgumentList @('--no-video','--no-terminal','--really-quiet','" +
    title + "'," + psQuote(url) + ")";
}

// Stations with a name and a url; the rest are dropped.
export const cleanStations = (list) => list.filter((s) => s && s.name && s.url);

// Genres with a name and at least one station; the rest are dropped.
export function normalizeGenres(list) {
  return (Array.isArray(list) ? list : [])
    .filter((g) => g && typeof g.name === "string" && Array.isArray(g.stations))
    .map((g) => ({ name: g.name, stations: cleanStations(g.stations) }))
    .filter((g) => g.stations.length);
}

// Index after stepping delta (+1 next, -1 previous) through length stations; wraps around. index null means none picked yet.
export const stepIndex = (index, delta, length) => ((index ?? -1) + delta + length) % length;

// Position of the needle on a dial of span pixels for station index among count stations; 0 when nothing is picked.
export const needlePosition = (index, count, span) => (count > 1 && index != null ? (index / (count - 1)) * span : 0);
