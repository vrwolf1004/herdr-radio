#!/usr/bin/env python3
"""herdr-radio: Radio Browser 방송국을 검색하거나 config.json 의 방송국을 화면 없이 재생한다.

동작 방식
  - 공용 "herdr-dock" workspace 에 pane 하나를 두고 가짜 agent(radio)로 등록한다.
    dock 이 없으면 만들고, 이미 있으면(다른 플러그인이 만든 경우) pane 을 나눠 들어간다.
  - 그 pane 에서 host 루프가 돈다. 재생 상태(방송 이름, 재생 중/정지)를 $rd_now, $rd_state 토큰으로 사이드바에 올린다.
  - 재생은 detached mpv 프로세스다. pane 을 닫아도 재생은 이어진다.

명령
  ensure   dock 과 host 를 확인하고 없으면 띄운다 (startup / event hook)
  host     dock pane 안에서 도는 루프. 사이드바 토큰 갱신
  start    마지막 방송(없으면 config.json 첫 방송)을 재생한다
  stop     재생을 멈춘다 (host 는 그대로 두고 상태만 정지로 바뀐다)
  menu     검색 또는 config.json 목록에서 골라 재생하는 pane
  status   재생 상태를 출력한다
"""

import argparse
import json
import os
import re
import shutil
import signal
import subprocess
import tempfile
import sys
import threading
import time
import unicodedata
import urllib.parse
import urllib.request

# 이 파일을 직접 실행해도 core, extend 패키지를 찾도록 src 폴더를 import 경로에 넣는다.
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

def _grid_src():
    """링크된 herdr-dock-grid 의 src 폴더. herdr_api 를 import 하기 전이라 herdr plugin list 를 직접 읽는다."""
    herdr = os.environ.get("HERDR_BIN_PATH") or "herdr"
    try:
        with tempfile.TemporaryFile() as out:  # 파이프를 쓰면 자식 프로세스가 잡고 있어 제한 시간이 안 지켜진다
            subprocess.run([herdr, "plugin", "list"], stdin=subprocess.DEVNULL, stdout=out, stderr=subprocess.DEVNULL, timeout=10)
            out.seek(0)
            listing = out.read().decode("utf-8", errors="replace")
    except (OSError, subprocess.TimeoutExpired):
        return None
    for line in listing.splitlines():
        match = re.match(r"^- herdr-dock-grid \(.*\) enabled \[local:(.+)\]$", line.strip())
        if match:
            return os.path.join(match.group(1), "src")
    return None


grid_src = _grid_src()
if grid_src is None:
    sys.exit("herdr-dock-grid 가 링크되어 있지 않습니다. 먼저 herdr plugin link <herdr-dock-grid 경로> 를 실행하세요.")
for folder in (grid_src, *(os.path.join(grid_src, name) for name in ("core", "extend", "dockgrid_core", "dockgrid_extend"))):
    if os.path.isdir(folder):
        sys.path.insert(0, folder)
import dock_layout as dock
import herdr_api
RADIO_KEY = "herdr-radio"
from core import i18n
from core import search as core_search
from core import stations as core_stations
from core import texts as core_texts

# Windows 에서 콘솔 프로그램(powershell, tasklist, taskkill)이 터미널 창을 띄우지 않게 한다.
NO_WINDOW = {"creationflags": subprocess.CREATE_NO_WINDOW} if os.name == "nt" else {}

PLUGIN_ID = "herdr-radio"
SOURCE = f"plugin:{PLUGIN_ID}"
# feedbag 과 같은 공용 dock 을 쓴다. 맨 아래 고정은 feedbag 이 하고, 여기서는 자기 블록만 관리한다.
DOCK_LABEL = "herdr-dock"
# 도크 블록이 3개일 때 빈 4번째 칸에 띄우는 소개 pane 의 이름 (정의는 herdr-dock-grid 의 dockgrid_extend/intro.py 에 있다)
INTRO_LABEL = "herdr-dock-intro"
# 소개 상자는 herdr-dock-grid 의 공용 파일 하나만 쓴다 (plugin 마다 복사하지 않는다).
INTRO_SCRIPT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "intro.py")
AGENT_ID = "radio"
DISPLAY_AGENT = "radio"

TICK_SECONDS = 1
LAYOUT_EVERY_TICKS = 5        # 맨 아래 위치 확인, agent 재등록, 재생 상태 확인 주기
HEARTBEAT_STALE_SECONDS = 10
TOKEN_TTL_MS = 15_000
NAME_WIDTH = 14               # 사이드바에 올릴 방송 이름 길이
ANIMATION_SECONDS = 0.5       # 메뉴 카세트 애니메이션 프레임 간격 (짧으면 깜박임이 심하다)
# 메뉴 패널 테마. t 키로 순서대로 바꾼다. 빈 문자열은 터미널 기본색이다.
THEMES = {
    "phosphor": "\x1b[38;2;51;255;51m",  # 형광 녹색 #33FF33
    "amber": "\x1b[38;2;255;176;0m",     # 호박색 #FFB000
    "default": "",
}
DEFAULT_THEME = "phosphor"
HELP_CHOICE = "\x00help"  # Ctrl+H 가 입력 줄 맨 앞에서 눌렸을 때 read_line_animated 가 돌려주는 값
ESC_CHOICE = "\x1b"  # Esc: 떠 있는 도움말을 닫는다
QUIT_CHOICE = "\x11"  # Ctrl+Q: 종료를 묻고, y 면 끝낸다
PLAYING_POLL_SECONDS = 1      # 메뉴가 재생 여부를 다시 확인하는 간격

API_HOSTS = [
    "de1.api.radio-browser.info",
    "nl1.api.radio-browser.info",
    "at1.api.radio-browser.info",
]
PLUGIN_VERSION = "0.7.7"  # herdr-plugin.toml 의 version 과 같아야 한다 (tests/test_user_agent.py 가 확인한다)
USER_AGENT = f"herdr-radio/{PLUGIN_VERSION}"


# ---------------------------------------------------------------- 경로 / 상태 파일


def state_dir_path():
    path = os.environ.get("HERDR_PLUGIN_STATE_DIR")
    if path:
        return path
    base = os.environ.get("LOCALAPPDATA") if herdr_api.IS_WINDOWS else os.path.expanduser("~/.local/state")
    return os.path.join(base or os.path.expanduser("~"), "herdr", "plugins", PLUGIN_ID)


def config_dir_path():
    """herdr 가 주는 설정 폴더. 없으면 herdr 기본 위치(plugins/config/herdr-radio)를 본다."""
    path = os.environ.get("HERDR_PLUGIN_CONFIG_DIR")
    if path:
        return path
    base = os.environ.get("APPDATA") if herdr_api.IS_WINDOWS else os.path.expanduser("~/.config")
    return os.path.join(base or os.path.expanduser("~"), "herdr", "plugins", "config", PLUGIN_ID)


class State:
    """state dir 안의 작은 파일들. host 와 액션이 서로 다른 프로세스라 파일로 주고받는다."""

    def __init__(self, directory):
        self.directory = directory
        os.makedirs(directory, exist_ok=True)

    def path(self, name):
        return os.path.join(self.directory, name)

    def read(self, name):
        try:
            with open(self.path(name), encoding="utf-8") as file:
                return file.read().strip() or None
        except OSError:
            return None

    def write(self, name, value):
        # 임시 파일에 쓰고 바꿔 끼운다. 중간에 멈춰도 읽는 쪽은 예전 값이나 새 값 중 하나만 본다.
        target = self.path(name)
        temp = target + ".tmp"
        with open(temp, "w", encoding="utf-8") as file:
            file.write(value)
        os.replace(temp, target)

    def remove(self, name):
        try:
            os.remove(self.path(name))
        except OSError:
            pass

    def touch_heartbeat(self):
        try:
            self.write("heartbeat", str(time.time()))
        except PermissionError:
            pass  # 다른 프로세스가 heartbeat 를 읽는 중이면 교체가 막힌다. 다음 틱에 다시 쓴다

    def host_alive(self):
        beat = self.read("heartbeat")
        try:
            return beat is not None and time.time() - float(beat) < HEARTBEAT_STALE_SECONDS
        except ValueError:
            return False


# ---------------------------------------------------------------- 설정 / 방송 목록


def read_config():
    path = os.path.join(config_dir_path(), "config.json")
    try:
        with open(path, encoding="utf-8") as file:
            data = json.load(file)
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def load_stations():
    """config.json 의 stations 를 읽는다. 항목은 {"name": ..., "url": ...} 이다."""
    # 형식이 틀린 부분(목록이 아닌 stations, 문자열 항목 등)은 건너뛰고 나머지만 쓴다.
    return core_stations.clean_stations(read_config().get("stations"))


# 이 파일은 extend 안에 있으므로 src 폴더는 두 단계 위다.
SRC_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
GENRES_PATH = os.path.join(SRC_DIR, "genres.json")


def load_genres():
    """장르별 추천 방송 목록. config.json 에 "genres" 가 있으면 그것을, 없으면 src/genres.json 을 쓴다.
    항목은 {"name": 장르 이름, "stations": [...]} 이고, 방송이 하나도 없는 장르는 뺀다."""
    genres = read_config().get("genres")
    if not isinstance(genres, list):
        try:
            with open(GENRES_PATH, encoding="utf-8") as file:
                genres = json.load(file).get("genres")
        except (OSError, ValueError, AttributeError):
            genres = []
    return core_stations.normalize_genres(genres)


# ---------------------------------------------------------------- Radio Browser


def write_host_log(line):
    """오류 원문을 상태 폴더의 host.log 에 한 줄 덧붙인다 (플레이어 오류와 같은 파일). 기록에 실패해도 화면 동작은 막지 않는다."""
    try:
        os.makedirs(state_dir_path(), exist_ok=True)
        with open(os.path.join(state_dir_path(), "host.log"), "a", encoding="utf-8") as file:
            file.write(time.strftime("%Y-%m-%d %H:%M:%S ") + line.replace("\n", " ") + "\n")
    except OSError:
        pass


last_good_host = None  # 마지막으로 응답한 호스트. 메모리에만 두고, 프로그램을 다시 켜면 처음 순서로 돌아간다.


def host_order():
    """마지막으로 성공한 호스트를 먼저 두고, 나머지는 API_HOSTS 순서를 그대로 쓴다."""
    return core_search.host_order(last_good_host, API_HOSTS)


def api_get(path, params):
    global last_good_host
    query = urllib.parse.urlencode(params)
    last_error = None
    # 공개 서버 중 하나가 죽어 있을 수 있으므로 순서대로 시도한다 (동시에 여러 개에 요청하지 않는다).
    for host in host_order():
        req = urllib.request.Request(
            f"https://{host}{path}?{query}", headers={"User-Agent": USER_AGENT}
        )
        try:
            with urllib.request.urlopen(req, timeout=10) as resp:
                result = json.load(resp)
        except (OSError, ValueError) as error:  # ValueError: 응답이 JSON 이 아닐 때
            last_error = error
            continue
        last_good_host = host
        return result
    # 화면에는 짧은 문구만 보이고, 예외 원문은 상태 폴더의 host.log 에 한 줄 남긴다.
    write_host_log(f"radio-browser search failed: {last_error}")
    raise RuntimeError(i18n.t("error.radio_browser"))


def search(keyword, limit=10):
    stations = api_get("/json/stations/search", core_search.search_params(keyword, limit))
    return core_search.parse_results(stations)


SEARCH_CACHE_SECONDS = 600  # 같은 키워드는 10분 동안 저장된 결과를 쓴다
SEARCH_CACHE_FILE = "search-cache.json"


def cached_search(state_dir, keyword, limit=10):
    """검색 결과를 상태 폴더에 저장해 두고, 같은 키워드는 SEARCH_CACHE_SECONDS 안에서 다시 쓴다."""
    path = os.path.join(state_dir, SEARCH_CACHE_FILE)
    try:
        with open(path, encoding="utf-8") as file:
            cache = json.load(file)
    except (OSError, ValueError):
        cache = {}
    now = time.time()
    key = core_search.cache_key(keyword, limit)
    entry = cache.get(key) if isinstance(cache, dict) else None
    if core_search.is_fresh(entry, now, SEARCH_CACHE_SECONDS):
        return entry.get("results", [])
    results = search(keyword, limit)
    # 기간이 지난 항목은 같이 지워서 파일이 계속 커지지 않게 한다.
    cache = core_search.prune(cache, now, SEARCH_CACHE_SECONDS)
    cache[key] = {"at": now, "results": results}
    try:
        with open(path, "w", encoding="utf-8") as file:
            json.dump(cache, file, ensure_ascii=False)
    except OSError:
        pass  # 저장하지 못해도 검색 결과는 보여 준다
    return results


# ---------------------------------------------------------------- 재생


# herdr 가 띄운 프로세스는 PATH 를 바꾸기 전 환경을 물려받을 수 있으므로 알려진 설치 위치도 본다.
KNOWN_PLAYER_PATHS = [
    r"C:\Program Files\MPV Player\mpv.exe",
    r"C:\Program Files\mpv\mpv.exe",
]


def find_player():
    for exe in ("mpv", "ffplay"):
        path = shutil.which(exe)
        if path:
            return exe, path
    for path in KNOWN_PLAYER_PATHS:
        if os.path.exists(path):
            return "mpv", path
    return None, None


PLAYER_MARKER = "herdr-radio"  # 플레이어 창 제목. 명령줄에 들어가서 프로세스를 찾는 표식이 된다.
PLAYER_TITLE_ARG = f"--title={PLAYER_MARKER}"  # mpv 인자 형식 (host 명령줄에는 없다)


# Unix: 실행 파일 이름(mpv, ffplay)으로 시작하고 마커 인자가 있는 명령줄만 맞춘다.
# 예전의 `pgrep -f herdr-radio` 는 host 명령줄의 경로까지 맞춰 다른 프로세스를 재생 중으로 오인했다.
PLAYER_PATTERNS = (
    rf"(^|/)mpv( .*)? {re.escape(PLAYER_TITLE_ARG)}( |$)",
    rf"(^|/)ffplay( .*)? -window_title {re.escape(PLAYER_MARKER)}( |$)",
)
PROCESS_QUERY_SECONDS = 5  # 외부 명령이 멈춰도 루프가 막히지 않도록 제한 시간을 둔다


def _query(args):
    """외부 명령의 표준 출력. 실패하거나 제한 시간을 넘기면 빈 문자열."""
    try:
        completed = subprocess.run(args, capture_output=True, text=True, timeout=PROCESS_QUERY_SECONDS,
                                   **NO_WINDOW)
    except (OSError, subprocess.SubprocessError):
        return ""
    return completed.stdout


def player_pids():
    """이 플러그인이 띄운 플레이어 프로세스 pid 목록.

    pid 파일은 상태 폴더가 어긋나면 사라질 수 있으므로, 명령줄의 마커로 직접 찾는다.
    """
    # 플레이어 인자에만 있는 표식으로 찾는다. host 명령줄의 "herdr-radio" 경로와는 겹치지 않는다.
    if os.name == "nt":
        script = (
            "Get-CimInstance Win32_Process -Filter \"Name='mpv.exe' OR Name='ffplay.exe'\" | "
            f"Where-Object {{ $_.CommandLine -like '*{PLAYER_TITLE_ARG}*' -or $_.CommandLine -like '*-window_title {PLAYER_MARKER}*' }} | "
            "ForEach-Object { $_.ProcessId }"
        )
        out = _query(["powershell", "-NoProfile", "-Command", script])
        return [int(line) for line in out.split() if line.isdigit()]
    found = []
    for pattern in PLAYER_PATTERNS:
        out = _query(["pgrep", "-f", pattern])
        found += [int(line) for line in out.split() if line.isdigit()]
    return [pid for pid in set(found) if pid != os.getpid()]


def process_alive(pid):
    """pid 프로세스가 살아 있는지. Windows 는 API 로 확인해서 PowerShell 을 띄우지 않는다."""
    if os.name == "nt":
        import ctypes
        from ctypes import wintypes

        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.OpenProcess.restype = wintypes.HANDLE
        kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
        kernel32.GetExitCodeProcess.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
        kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
        handle = kernel32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
        if not handle:
            return False
        try:
            code = wintypes.DWORD()
            if not kernel32.GetExitCodeProcess(handle, ctypes.byref(code)):
                return False
            return code.value == 259  # STILL_ACTIVE
        finally:
            kernel32.CloseHandle(handle)
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


# 무거운 프로세스 검색 결과를 잠깐 기억한다. 검색은 pid 파일이 없을 때만 한다.
_scan_cache = {"at": 0.0, "playing": False}
SCAN_INTERVAL_SECONDS = 30


def is_playing(state):
    raw = state.read("player.pid")
    if raw and raw.isdigit():
        if process_alive(int(raw)):
            return True
        state.remove("player.pid")  # 끝난 플레이어의 기록은 지운다
        if state.read("last_end") == "playing":
            state.write("last_end", "failed")  # 정지 없이 끝났다 = 스트림 끊김이나 연결 실패
    now = time.time()
    if now - _scan_cache["at"] < SCAN_INTERVAL_SECONDS:
        return _scan_cache["playing"]
    _scan_cache.update(at=now, playing=bool(player_pids()))
    return _scan_cache["playing"]


def stop(state):
    _scan_cache.update(at=0.0, playing=False)  # 정지 직후 예전 결과가 남지 않게 한다
    state.write("last_end", "stopped")
    pids = set(player_pids())
    raw = state.read("player.pid")
    if raw and raw.isdigit():
        pids.add(int(raw))
    state.remove("player.pid")
    for pid in pids:
        if os.name == "nt":
            # /T 로 자식 프로세스까지 함께 끝낸다.
            subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], capture_output=True, **NO_WINDOW)
        else:
            try:
                os.kill(pid, signal.SIGTERM)
            except OSError:
                pass
    return bool(pids)


def ipc_address(state):
    """mpv IPC 주소. Windows 는 이름 있는 파이프, 그 밖은 상태 폴더의 소켓 파일."""
    if os.name == "nt":
        return r"\\.\pipe\herdr-radio-mpv"
    return state.path("mpv.sock")


MPV_REPLY_SECONDS = 2  # Unix 소켓과 Windows 파이프가 같이 쓰는 응답 대기 시간


def read_line_with_timeout(pipe, seconds):
    """Windows 파이프는 시간 제한을 걸 수 없어 스레드에서 한 줄을 읽는다. 시간이 지나면 None (읽던 스레드는 남는다)."""
    result = {}

    def read():
        try:
            result["line"] = pipe.readline()
        except OSError:
            pass

    reader = threading.Thread(target=read, daemon=True)
    reader.start()
    reader.join(seconds)
    return None if reader.is_alive() else result.get("line")


def send_mpv(state, command):
    """mpv 에 JSON 명령을 보내고 응답을 돌려준다. 실행 중인 mpv 가 없거나 응답이 늦으면 None."""
    message = (json.dumps({"command": command}) + "\n").encode("utf-8")
    address = ipc_address(state)
    try:
        if os.name == "nt":
            with open(address, "r+b", buffering=0) as pipe:
                pipe.write(message)
                line = read_line_with_timeout(pipe, MPV_REPLY_SECONDS)
                return None if line is None else json.loads(line.decode("utf-8") or "{}")
        import socket
        client = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        client.settimeout(MPV_REPLY_SECONDS)
        try:
            client.connect(address)
            client.sendall(message)
            return json.loads(client.makefile("rb").readline().decode("utf-8") or "{}")
        finally:
            client.close()
    except (OSError, ValueError):
        return None


def cmd_volume(args, delta):
    """재생 중인 mpv 의 볼륨을 delta 만큼 바꾼다."""
    state = State(args.state)
    response = send_mpv(state, ["add", "volume", delta])
    if response is None or response.get("error") not in (None, "success"):
        print(i18n.t("msg.volume_fail"))
        return 1
    level = send_mpv(state, ["get_property", "volume"])
    if level and level.get("data") is not None:
        print(i18n.t("msg.volume", level=int(level['data'])))
    return 0


def cmd_volume_up(args):
    return cmd_volume(args, 5)


def cmd_volume_down(args):
    return cmd_volume(args, -5)


def play(state, station):
    # 이전 재생이 있으면 먼저 끊는다.
    stop(state)
    name, path = find_player()
    if not path:
        raise RuntimeError(i18n.t("error.no_player"))
    if name == "mpv":
        # network-timeout: 연결이 실패하면 몇 초 뒤 종료해서 실패를 감지할 수 있게 한다
        # input-ipc-server: 볼륨 같은 명령을 소켓으로 받는다 (mpv 전용)
        args = [path, "--no-video", "--no-terminal", "--really-quiet", "--network-timeout=5",
                f"--input-ipc-server={ipc_address(state)}", PLAYER_TITLE_ARG, station["url"]]
    else:
        args = [path, "-nodisp", "-loglevel", "quiet", "-window_title", PLAYER_MARKER, station["url"]]

    kwargs = {}
    if os.name == "nt":
        # 콘솔 pane 을 닫아도 재생이 이어지도록 분리한다.
        # DETACHED_PROCESS 만 쓰면 콘솔 프로그램인 재생기가 콘솔 창을 새로 띄운다. CREATE_NO_WINDOW 로 막는다.
        kwargs["creationflags"] = subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP
    else:
        kwargs["start_new_session"] = True

    proc = subprocess.Popen(
        args,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        **kwargs,
    )
    state.write("player.pid", str(proc.pid))
    # 마지막 방송을 기억해 두면 start 액션이 같은 방송을 다시 튼다.
    state.write("station.json", json.dumps({"name": station["name"], "url": station["url"]}, ensure_ascii=False))
    state.write("last_end", "playing")
    return proc.pid


def last_station(state):
    raw = state.read("station.json")
    if raw:
        try:
            return json.loads(raw)
        except ValueError:
            pass
    stations = load_stations() or [s for g in load_genres() for s in g["stations"]]
    return stations[0] if stations else None


# ---------------------------------------------------------------- dock workspace / pane


def workspace_panes(workspace_id):
    panes = herdr_api.cli("pane", "list").get("panes", [])
    return [p for p in panes if p["workspace_id"] == workspace_id]


def ensure_intro(workspace_id, new_pane, cwd):
    """도크 블록이 3개이고 소개 칸이 없으면 빈 4번째 칸에 소개 문구를 띄운다. 이미 있으면 아무것도 하지 않는다."""
    agent_panes = {a["pane_id"] for a in herdr_api.cli("agent", "list").get("agents", [])}
    panes = workspace_panes(workspace_id)
    if any(p.get("label") == INTRO_LABEL for p in panes):
        return
    blocks = [p for p in panes if p["pane_id"] in agent_panes or p["pane_id"] == new_pane]
    if len(blocks) != 3:
        return
    if any(not p.get("label") and not p.get("tokens") and p["pane_id"] not in agent_panes and p["pane_id"] != new_pane
           for p in panes):
        return  # 빈 칸이 이미 있으면 그 칸은 나중 블록이 쓴다
    pane_id = dock.grid_split(blocks[0]["pane_id"], cwd)
    herdr_api.cli("pane", "rename", pane_id, INTRO_LABEL)
    herdr_api.cli("pane", "run", pane_id, sys.executable, "-X", "utf8", INTRO_SCRIPT)


def ensure_workspace(state):
    """공용 dock workspace 와 그 안의 radio pane 을 확보한다. 자리 배정과 정리는 herdr-dock-grid 공용 모듈이 한다."""
    workspace_id, pane_id = dock.ensure_dock_pane(RADIO_KEY, state.directory)
    state.write("workspace.id", workspace_id)
    panes = workspace_panes(workspace_id)
    if any(p["pane_id"] == pane_id and p.get("label") == INTRO_LABEL for p in panes):
        herdr_api.cli("pane", "rename", pane_id, "--clear")  # 소개 칸을 블록이 쓰므로 이름을 지운다
    state.write("pane.id", pane_id)
    ensure_intro(workspace_id, pane_id, state.directory)
    return workspace_id, pane_id


def keep_at_bottom(workspace_id):
    workspaces = herdr_api.request("workspace.list", {}).get("workspaces", [])
    ids = [w["workspace_id"] for w in workspaces]
    if workspace_id not in ids:
        return
    if ids[-1] != workspace_id:
        herdr_api.try_request("workspace.move", {"workspace_id": workspace_id, "insert_index": len(ids)})


# ---------------------------------------------------------------- host (dock pane 안)


def short_name(name):
    name = name.strip() or "?"
    return name if len(name) <= NAME_WIDTH else name[: NAME_WIDTH - 1] + "…"


def pane_alive(pane_id):
    """pane 이 아직 herdr 에 있는지. 닫힌 pane 의 heartbeat 가 몇 초 남아 있어도 블록은 다시 띄워야 한다."""
    if not pane_id:
        return False
    return herdr_api.cli("pane", "get", pane_id, check=False) is not None


def cmd_ensure(args):
    state = State(args.state)
    if state.host_alive() and pane_alive(state.read("pane.id")):
        return 0
    _, pane_id = ensure_workspace(state)
    # dock pane 에는 방송국 목록(menu)을 띄운다. menu 가 host 도 겸한다 (pane 안의 프로세스여야 agent 등록이 유지된다).
    herdr_api.cli("pane", "run", pane_id, *menu_command(args.state, args.config, pane_id))
    return 0


def menu_command(state_dir, config_dir, pane_id):
    script = os.path.abspath(__file__)  # 메뉴 프로세스는 이 진입점(src/extend/radio.py)으로 띄운다 (bat 과 매니페스트의 실행 경로)
    command = [sys.executable, "-X", "utf8", script, "menu", "--state", state_dir, "--pane", pane_id]
    if config_dir:
        command += ["--config", config_dir]
    return command


class Host:
    """메인 루프(1초)는 heartbeat 와 토큰 갱신만 한다.
    재생 확인과 agent 등록(socket 대기, PowerShell)은 느릴 수 있어서 워커 스레드가 맡는다.
    워커가 멈춰도 토큰은 마지막 값으로 계속 나간다."""

    def __init__(self, args):
        self.state = State(args.state)
        self.pane_id = args.pane
        self.workspace_id = self.state.read("workspace.id")
        self.socket_failures = 0
        self.playing = False
        self.station = None
        self.failed = False
        self.lock = threading.Lock()
        self.stopping = threading.Event()

    def refresh_status(self):
        playing = is_playing(self.state)
        station = last_station(self.state)
        failed = self.state.read("last_end") == "failed"
        with self.lock:
            self.playing = playing
            self.station = station
            self.failed = failed

    def snapshot(self):
        with self.lock:
            return self.playing, self.station, self.failed

    def report(self):
        playing, station, failed = self.snapshot()
        display = DISPLAY_AGENT
        if playing and station:
            now = short_name(station["name"])
            tokens = {"rd_now": now, "rd_state": i18n.t("token.playing")}
            display = f"{DISPLAY_AGENT} > {now}"  # 사이드바 agent 이름에 재생 중인 방송을 붙인다
        elif failed and station:
            # 재생이 실패했을 때는 방송 이름과 함께 실패를 보여 준다
            tokens = {"rd_now": short_name(station["name"]), "rd_state": i18n.t("token.failed")}
        else:
            tokens = {"rd_now": "-", "rd_state": i18n.t("token.stopped")}
        ok = herdr_api.try_request("pane.report_metadata", {
            "pane_id": self.pane_id,
            "source": SOURCE,
            "display_agent": display,
            "tokens": tokens,
            "ttl_ms": TOKEN_TTL_MS,
        })
        self.socket_failures = 0 if ok else self.socket_failures + 1

    def register_agent(self):
        playing, _, _ = self.snapshot()
        herdr_api.try_request("pane.report_agent", {
            "pane_id": self.pane_id,
            "source": SOURCE,
            "agent": AGENT_ID,
            "state": "working" if playing else "idle",
        })
        if self.workspace_id:
            try:
                keep_at_bottom(self.workspace_id)
            except (herdr_api.HerdrError, ValueError):
                pass

    def worker(self):
        """재생 확인과 agent 등록을 LAYOUT 주기마다 한다. 메인 루프와 따로 돈다."""
        while not self.stopping.is_set():
            try:
                self.refresh_status()
                self.register_agent()
            except OSError:
                pass  # 다음 주기에 다시 시도한다
            self.stopping.wait(LAYOUT_EVERY_TICKS * TICK_SECONDS)

    def run(self):
        self.state.remove("starting")
        threading.Thread(target=self.worker, daemon=True).start()
        try:
            while self.socket_failures < 10:
                self.state.touch_heartbeat()
                self.report()
                time.sleep(TICK_SECONDS)
        finally:
            self.stopping.set()
            herdr_api.try_request("pane.release_agent", {"pane_id": self.pane_id, "source": SOURCE, "agent": AGENT_ID})
            self.state.remove("heartbeat")


def cmd_host(args):
    try:
        Host(args).run()
    except KeyboardInterrupt:
        pass  # Ctrl+C 로 직접 멈춘 것이므로 트레이스백 없이 끝낸다
    return 0


# ---------------------------------------------------------------- 액션


def cmd_start(args):
    state = State(args.state)
    if is_playing(state):
        print(i18n.t("msg.already_playing"))
        cmd_ensure(args)
        return 0
    station = last_station(state)
    if station is None:
        print(i18n.t("msg.no_station"))
        return 1
    try:
        play(state, station)
    except RuntimeError as error:
        print(error)
        return 1
    print(i18n.t("msg.playing", name=station["name"]))
    cmd_ensure(args)
    return 0


def cmd_stop(args):
    state = State(args.state)
    print(i18n.t("msg.stopped") if stop(state) else i18n.t("msg.not_playing"))
    return 0


def cmd_status(args):
    state = State(args.state)
    station = last_station(state)
    label = station["name"] if station else "-"
    print(f"{i18n.t('state.playing' if is_playing(state) else 'state.stopped')}: {label}")
    return 0


def station_lines(options):
    if not options:
        return [i18n.t("menu.empty")]
    lines = []
    for index, station in enumerate(options, 1):
        country = f" ({station['country']})" if station.get("country") else ""
        lines.append(f"{index:2}. {station['name']}{country}")
    return lines


def print_stations(options):
    for line in station_lines(options):
        print(line)


def play_and_report(args, station):
    try:
        play(State(args.state), station)
    except RuntimeError as error:
        print(error)
        return False
    cmd_ensure(args)
    print(i18n.t("msg.playing", name=station["name"]))
    return True


class ConfigRefused(ValueError):
    """config.json 을 안전하게 고칠 수 없어 저장을 거부한다. 파일은 그대로 둔다."""


def save_station(station):
    """검색한 방송을 config.json 의 stations 에 추가한다. 이미 있으면 False.
    파일이 없으면 새로 만들고, 있는데 읽지 못하면(JSON 오류, 권한 등) ConfigRefused 를 던지고 덮어쓰지 않는다. 다른 키는 그대로 둔다."""
    directory = config_dir_path()
    path = os.path.join(directory, "config.json")
    os.makedirs(directory, exist_ok=True)
    try:
        with open(path, encoding="utf-8") as file:
            text = file.read()
        # 0바이트(또는 공백만 있는) 파일은 잃을 설정이 없으므로 빈 객체로 본다. 그 밖의 JSON 오류는 거부한다.
        data = json.loads(text) if text.strip() else {}
    except FileNotFoundError:
        data = {}
    except (OSError, ValueError) as error:
        raise ConfigRefused(f"{path}: {error}") from error
    if not isinstance(data, dict):
        raise ConfigRefused(f"{path}: top-level value is not an object")
    stations = data.setdefault("stations", [])
    if not isinstance(stations, list):
        raise ConfigRefused(f"{path}: \"stations\" is not a list")
    if any(isinstance(item, dict) and item.get("url") == station["url"] for item in stations):
        return False
    stations.append({"name": station["name"], "url": station["url"]})
    write_json_atomic(path, data)
    return True


def write_json_atomic(path, data):
    """같은 폴더의 임시 파일에 쓴 뒤 바꿔 끼운다. 쓰는 도중 멈춰도 원래 파일은 남는다."""
    fd, temp = tempfile.mkstemp(dir=os.path.dirname(path), prefix=".config-", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as file:
            json.dump(data, file, ensure_ascii=False, indent=2)
        os.replace(temp, path)
    except BaseException:
        try:
            os.remove(temp)
        except OSError:
            pass
        raise


def step_list(current):
    """next/prev 가 돌 목록. 지금 방송이 config.json 에 있으면 config.json, 추천 장르에 있으면 그 장르."""
    stations = load_stations()
    url = current.get("url") if current else None
    genres = load_genres() if url and url not in (s["url"] for s in stations) else []
    return core_stations.step_source(stations, genres, url)


def cmd_step(args, delta):
    """지금 방송이 든 목록에서 다음(delta=1) 또는 이전(delta=-1) 방송을 튼다."""
    current = last_station(State(args.state))
    stations = step_list(current)
    if not stations:
        print(i18n.t("msg.step_none"))
        return 1
    urls = [s["url"] for s in stations]
    index = core_stations.pick_step_index(urls, current.get("url") if current else None, delta)
    return 0 if play_and_report(args, stations[index]) else 1


def cmd_next(args):
    return cmd_step(args, 1)


def cmd_prev(args):
    return cmd_step(args, -1)


def cmd_play(args):
    """config.json 의 N번째 방송을 재생한다. 방송국별 액션이 이 명령을 부른다."""
    stations = load_stations()
    index = args.index
    if not 1 <= index <= len(stations):
        print(i18n.t("msg.no_index", index=index, count=len(stations)))
        return 1
    return 0 if play_and_report(args, stations[index - 1]) else 1


def clear_screen():
    # 화면과 스크롤백을 비운다. \x1b[2J 는 지운 내용을 스크롤백에 남기고, \x1b[3J 가 그 스크롤백을 지운다.
    sys.stdout.write("\x1b[H\x1b[2J\x1b[3J")


ANSI_RE = re.compile(r"\x1b\[[0-9;]*m")


def shortcut_rows(text):
    """도움말 문구(항목 사이 세 칸)를 팝업 줄 목록으로 나눈다."""
    return [row.strip() for row in text.strip().split("   ")]


def overlay_popup(lines, rows, color):
    """lines 가운데에 도움말 팝업 상자를 덮어쓴다. 팝업 밖의 줄은 그대로 남는다."""
    popup = render_panel(rows, title=i18n.t("hint.help"), color=color)
    width = display_width(ANSI_RE.sub("", lines[0]))
    left = max(0, (width - display_width(ANSI_RE.sub("", popup[0]))) // 2)
    top = max(0, (len(lines) - len(popup)) // 2)
    for index, row in enumerate(popup[:len(lines) - top]):
        lines[top + index] = " " * left + row


def hint_row(width, station):
    """메뉴 하단 줄. 왼쪽은 재생 중인 방송, 오른쪽은 Ctrl+H 도움말(회색). 배경색 없이 글자만 쓴다."""
    right = i18n.t("hint.help")
    left = i18n.t("hint.playing", name=station["name"]) if station else ""
    room = width - display_width(right) - 1  # 왼쪽 글과 오른쪽 글 사이에 한 칸은 둔다
    while left and display_width(left) > room:
        left = left[:-1]
    return left + " " * (width - display_width(left) - display_width(right)) + "[2m" + right + "[22m"


def dim_keys(text):
    """줄마다 첫 [ 부터 끝까지, 단축키 안내를 회색으로 한다."""
    lines = []
    for line in text.split("\n"):
        index = line.find("[")
        lines.append(line if index < 0 else line[:index] + "\x1b[2m" + line[index:] + "\x1b[22m")  # 22: 색은 두고 흐림만 끈다
    return "\n".join(lines)


def display_width(text):
    """터미널에서 차지하는 칸 수. 한글과 전각 문자는 두 칸으로 센다."""
    return sum(2 if unicodedata.east_asian_width(char) in ("W", "F") else 1 for char in text)


def panel(*sections, **options):
    for line in render_panel(*sections, **options):
        print(line + "\x1b[K")


def render_panel(*sections, min_inner=44, max_inner=70, max_rows=None, drop_first=True, title=None, color=""):
    """timekit 패널처럼 테두리 상자에 담은 줄 목록을 돌려준다. 섹션 사이는 가로줄로 나눈다.
    각 섹션은 줄 목록이고, 한 문자열 안의 줄바꿈도 줄로 나눈다. ANSI 색 코드는 칸 수에서 뺀다.
    pane 높이를 넘으면 첫 섹션(카세트)만 뺀다. 마지막 줄까지 쓰면 줄바꿈 때 화면이 밀려 스크롤이 생기므로,
    출력은 max_rows 줄 안에서 끝난다."""
    if max_rows is None:
        max_rows = shutil.get_terminal_size((80, 24)).lines - 1
    rows = []
    for index, section in enumerate(sections):
        if index:
            rows.append(None)
        for line in section:
            rows += (line.splitlines() or [""])
    widths = [display_width(ANSI_RE.sub("", row)) for row in rows if row is not None]
    if title:
        widths.append(display_width(title))
    inner = min(max_inner, max([min_inner] + [w + 2 for w in widths]))
    lines = ["╭" + "─" * inner + "╮"]
    if title:
        left = max(0, (inner - display_width(title)) // 2)
        lines.append("│" + " " * left + title + " " * max(0, inner - left - display_width(title)) + "│")
        lines.append("├" + "─" * inner + "┤")
    for row in rows:
        if row is None:
            lines.append("├" + "─" * inner + "┤")
            continue
        width = display_width(ANSI_RE.sub("", row))
        lines.append("│ " + row + " " * max(0, inner - 1 - width) + "│")
    lines.append("╰" + "─" * inner + "╯")
    if len(lines) > max_rows and drop_first and len(sections) > 1:
        return render_panel(*sections[1:], min_inner=min_inner, max_inner=max_inner, max_rows=max_rows, drop_first=False, title=title, color=color)
    return [color + line + "\x1b[0m" for line in lines[:max_rows]]


def search_and_pick(args, keyword):
    try:
        options = cached_search(args.state, keyword) if keyword else []
    except RuntimeError as error:
        print(error)
        return
    if not options:
        print(i18n.t("menu.no_results"))
        return
    print_stations(options)
    pick_station(args, options, input(i18n.t("menu.pick_result_add")))


def pick_station(args, options, picked, can_save=True):
    """번호 = 재생, a 번호 = config.json 에 저장. 처리했으면 True."""
    picked = picked.strip().lower()
    if can_save and picked.startswith("a ") and picked[2:].strip().isdigit():
        number = int(picked[2:].strip())
        if 1 <= number <= len(options):
            station = options[number - 1]
            try:
                saved = save_station(station)
            except (OSError, ValueError) as error:
                print(i18n.t("msg.save_failed", error=error))
                return True
            print(i18n.t("msg.saved" if saved else "msg.exists", name=station["name"]))
            return True
        return False
    if picked.isdigit() and 1 <= int(picked) <= len(options):
        play_and_report(args, options[int(picked) - 1])
        return True
    return False


def station_menu(args, title, options, can_save, color=""):
    """한 장르(또는 config.json)의 방송 목록. 위에 카세트가 돌고, b 나 빈 입력이면 장르 목록으로 돌아간다."""
    state = State(args.state)
    help_open = False
    while True:
        def draw(frame, typed):
            # 하단은 Ctrl+H 도움말 줄, Ctrl+H 를 누르면 가운데에 명령 팝업을 띄운다 (메인 메뉴와 같다)
            playing = is_playing(state)
            sections = [cassette_lines(frame, playing), [f"=== {title} ==="], station_lines(options)]
            base = render_panel(*sections, title="🐺  herdr-radio  🌕", color=color)
            inner = display_width(ANSI_RE.sub("", base[0])) - 2
            lines = render_panel(*sections, [hint_row(inner - 2, last_station(state) if playing else None)],
                                 title="🐺  herdr-radio  🌕", color=color)
            if help_open:
                overlay_popup(lines, shortcut_rows(i18n.t("menu.genre_help_save" if can_save else "menu.genre_help")), color)
            sys.stdout.write("\x1b[H" + "".join(line + "\x1b[K\n" for line in lines) + "\x1b[J> " + typed)
            sys.stdout.flush()

        choice = read_line_animated(draw)
        if choice in ("", "b"):
            return
        if choice == QUIT_CHOICE:
            if input(i18n.t("quit.confirm") + " ").strip().lower() == "y":
                raise KeyboardInterrupt  # 메인 목록과 같다: y 면 메뉴를 끝낸다
            continue
        if choice == HELP_CHOICE:
            help_open = True  # Ctrl+H 는 연다. 닫기는 Esc
            continue
        if choice == ESC_CHOICE:
            help_open = False  # Esc 는 열린 도움말만 닫는다
            continue
        if choice == "s":
            print(i18n.t("msg.stopped") if stop(state) else i18n.t("msg.not_playing"))
            continue
        if not pick_station(args, options, choice, can_save):
            print(i18n.t("menu.unknown"))


def cassette_lines(frame, playing):
    """CUI 카세트(세로로 큰 모양). 재생 중이면 두 릴이 같은 방향으로 돌고, 테이프 띠가 왼쪽에서 오른쪽으로 흐른다. 정지면 모두 멈춘다."""
    left_spokes = "|/-\\"
    right_spokes = "|/-\\"
    step = frame if playing else 0
    left = left_spokes[step % 4]
    right = right_spokes[step % 4]
    band = "▓▒░░▒▓" * 4
    offset = (-step) % 6  # the band moves left to right
    tape = band[offset:offset + 10]
    inner = 26
    margin = " " * 5
    status = "▶ PLAY" if playing else "■ STOP"
    rows = [
        "╭" + "─" * inner + "╮",
        "│" + (margin + "╭─╮" + "▔" * 10 + "╭─╮" + margin).ljust(inner) + "│",
        "│" + (margin + f"│{left}│" + tape + f"│{right}│" + margin).ljust(inner) + "│",
        "│" + (margin + "╰─╯" + "▁" * 10 + "╰─╯" + margin).ljust(inner) + "│",
        "│" + status.center(inner) + "│",
        "╰" + "─" * inner + "╯",
    ]
    return rows


def read_line_animated(draw):
    """키를 받으면서 0.25초마다 화면을 다시 그린다 (Windows). 다른 OS 는 한 번 그리고 input() 을 쓴다."""
    if os.name != "nt":
        draw(0, "")
        return input("> ").strip()
    import msvcrt
    buffer = []
    frame = 0
    while True:
        draw(frame, "".join(buffer))
        frame += 1
        deadline = time.time() + ANIMATION_SECONDS
        while time.time() < deadline:
            if not msvcrt.kbhit():
                time.sleep(0.03)
                continue
            ch = msvcrt.getwch()
            if ch in ("\x00", "\xe0"):   # 화살표 같은 특수키는 뒤에 한 글자가 더 온다
                msvcrt.getwch()
                continue
            if ch in ("\r", "\n"):
                return "".join(buffer).strip()
            if ch == "\x1b":
                return ESC_CHOICE
            if ch == "\x11":
                return QUIT_CHOICE
            if ch == "\x08" and not buffer:
                # Windows 에서 Ctrl+H 와 Backspace 는 같은 \x08 이다. 입력이 비었을 때만 도움말로 본다.
                return HELP_CHOICE
            if ch in ("\x08", "\x7f"):
                if buffer:
                    buffer.pop()
            elif ch.isprintable():
                buffer.append(ch)
            draw(frame, "".join(buffer))


def install_player():
    """winget 으로 mpv 를 설치한다. 설치 진행이 pane 에 보이도록 콘솔 창은 숨기지 않는다."""
    if find_player()[0]:
        print(i18n.t("msg.player_already"))
        return
    try:
        result = subprocess.run(["winget", "install", "shinchiro.mpv"])
    except FileNotFoundError:
        print(i18n.t("msg.winget_missing"))
        return
    print(i18n.t("msg.player_installed" if result.returncode == 0 else "msg.player_install_fail"))


def menu(args):
    """장르 목록을 보여 주고, 장르를 고르면 그 장르의 추천 방송을 보여 준다. 명령:
    번호 = 장르 선택, s = 정지, k 키워드 = Radio Browser 검색, i = mpv 설치, q = 닫기"""
    state = State(args.state)
    # host 를 같은 프로세스의 스레드로 띄운다. agent 등록은 pane 안 프로세스가 있어야 유지된다.
    threading.Thread(target=Host(args).run, daemon=True).start()
    # 실행할 때 셸이 찍은 명령줄을 지운다. 이후 화면은 맨 위로 옮겨 덮어쓰기만 한다.
    clear_screen()
    # 재생 여부는 백그라운드에서 갱신한다. 그리기 경로에서 외부 명령(PowerShell)을 기다리면 화면이 멈춘다.
    playing_cache = {"value": is_playing(state)}

    def watch_playing():
        while True:
            playing_cache["value"] = is_playing(state)
            time.sleep(PLAYING_POLL_SECONDS)

    threading.Thread(target=watch_playing, daemon=True).start()
    last = {}  # 마지막으로 그린 줄과 입력 글자. 바뀐 줄만 다시 쓴다 (깜박임 방지)
    theme = state.read("theme")
    if theme not in THEMES:
        theme = DEFAULT_THEME
    saved_lang = i18n.normalize(state.read("lang"))  # l 키로 고른 언어는 환경 설정보다 우선한다
    if saved_lang:
        i18n.set_language(saved_lang)
    help_open = False
    while True:
        genres = load_genres()
        entries = [(g["name"], g["stations"], True) for g in genres]
        missing_player = [] if find_player()[0] else [i18n.t("menu.no_player")]
        screen = (tuple(name for name, _, _ in entries), tuple(missing_player))
        if last.get("screen") != screen:
            last.clear()  # 목록이 바뀌었을 때만 처음부터 다시 그린다
            last["screen"] = screen

        def draw(frame, typed):
            # 하단 줄: 재생 중이면 왼쪽에 방송 이름, 오른쪽에 Ctrl+H 도움말. Ctrl+H 를 누르면 가운데에 팝업을 띄운다
            sections = [
                cassette_lines(frame, playing_cache["value"]),
                [i18n.t("menu.genres_title")],
                [f"{index:2}. {name}" for index, (name, _, _) in enumerate(entries, 1)],
                *([missing_player] if missing_player else []),
            ]
            base = render_panel(*sections, title="🐺  herdr-radio  🌕", color=THEMES[theme])
            inner = display_width(ANSI_RE.sub("", base[0])) - 2  # 양쪽 테두리 두 칸을 뺀다
            station = last_station(state) if playing_cache["value"] else None
            lines = render_panel(*sections, [hint_row(inner - 2, station)],
                                 title="🐺  herdr-radio  🌕", color=THEMES[theme])
            if help_open:
                overlay_popup(lines, shortcut_rows(i18n.t("menu.help")), THEMES[theme])
            before = last.get("lines")
            if before is None or len(before) != len(lines):
                # 처음이거나 줄 수가 바뀌었을 때만 전체를 그린다
                out = "\x1b[H" + "".join(line + "\x1b[K\n" for line in lines) + "\x1b[J> " + typed
            else:
                # 같은 줄은 건드리지 않는다. 카세트 줄만 바뀌므로 그 줄만 다시 쓴다
                out = "".join(f"\x1b[{i + 1};1H{line}\x1b[K" for i, (line, old) in enumerate(zip(lines, before)) if line != old)
                if typed != last.get("typed"):
                    out += f"\x1b[{len(lines) + 1};1H\x1b[K> {typed}"
                # 커서는 입력 칸 뒤에 둔다 (줄을 쓰고 나면 커서가 줄 끝에 남는다)
                out += f"\x1b[{len(lines) + 1};{3 + display_width(typed)}H"
            last["lines"], last["typed"] = lines, typed
            sys.stdout.write(out)
            sys.stdout.flush()

        choice = read_line_animated(draw)

        if choice == QUIT_CHOICE:
            if input(i18n.t("quit.confirm") + " ").strip().lower() == "y":
                raise KeyboardInterrupt  # Ctrl+C 와 같이 트레이스백 없이 pane 을 끝낸다
            continue
        if choice in ("", "q"):
            # 목록 pane 은 닫히지 않게 다시 그린다. 정지는 s, 종료는 Ctrl+Q 또는 pane 닫기.
            continue
        if choice == HELP_CHOICE:
            help_open = True  # Ctrl+H 는 연다. 닫기는 Esc
            continue
        if choice == ESC_CHOICE:
            help_open = False
            continue
        if choice == "t":
            # 테마는 색만 바뀌므로 화면은 지우지 않고 줄마다 다시 쓴다
            names = list(THEMES)
            theme = names[(names.index(theme) + 1) % len(names)]
            state.write("theme", theme)
            continue
        if choice == "l":
            # 순서: 시스템 설정 → 지원 언어들. 시스템 설정은 저장값을 지우고 환경에서 다시 정한다
            options = ["system", *i18n.SUPPORTED]
            current = saved_lang or "system"
            nxt = options[(options.index(current) + 1) % len(options)]
            if nxt == "system":
                state.remove("lang")
                i18n.set_language(i18n.detect())
            else:
                state.write("lang", nxt)
                i18n.set_language(nxt)
            saved_lang = None if nxt == "system" else nxt
            continue
        last.clear()  # 아래 명령은 화면에 글을 써서 패널을 다시 그려야 한다
        if choice == "s":
            print(i18n.t("msg.stopped") if stop(state) else i18n.t("msg.not_playing"))
            continue
        if choice.startswith("k "):
            search_and_pick(args, choice[2:].strip())
            continue
        if choice == "i":
            install_player()
            continue
        if choice.isdigit() and 1 <= int(choice) <= len(entries):
            station_menu(args, *entries[int(choice) - 1], color=THEMES[theme])
            continue
        print(i18n.t("menu.unknown"))


def safe_menu(args):
    """Ctrl+C 나 pane 닫기(입력 종료)로 끝날 때 트레이스백 없이 끝낸다."""
    try:
        return menu(args)
    except (KeyboardInterrupt, EOFError):
        return 0


def build_parser():
    parser = argparse.ArgumentParser(prog="radio.py")
    parser.add_argument("command", nargs="?", default="menu",
                        choices=["ensure", "host", "start", "stop", "menu", "status", "play", "next", "prev", "volume-up", "volume-down"])
    parser.add_argument("index", nargs="?", type=int, default=0)
    parser.add_argument("--state", default=state_dir_path())
    parser.add_argument("--config", default=os.environ.get("HERDR_PLUGIN_CONFIG_DIR") or "")
    parser.add_argument("--pane", default=os.environ.get("HERDR_PANE_ID"))
    return parser


def main(argv=None):
    args = build_parser().parse_args(argv)
    # --config 로 받은 폴더를 환경변수에 넣어, 모든 경로가 같은 설정을 보게 한다.
    if args.config:
        os.environ["HERDR_PLUGIN_CONFIG_DIR"] = args.config
    commands = {
        "ensure": cmd_ensure,
        "host": cmd_host,
        "start": cmd_start,
        "stop": cmd_stop,
        "menu": safe_menu,
        "status": cmd_status,
        "play": cmd_play,
        "next": cmd_next,
        "volume-up": cmd_volume_up,
        "volume-down": cmd_volume_down,
        "prev": cmd_prev,
    }
    return commands[args.command](args)


if __name__ == "__main__":
    sys.exit(main())
