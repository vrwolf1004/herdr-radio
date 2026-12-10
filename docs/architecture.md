# 구조 및 동작 방식

herdr-radio는 재생을 담당하는 mpv 프로세스와, 상태를 사이드바에 올리는 host 루프로 나뉩니다. 두 부분은 파일과 프로세스 이름으로만 연결되어 있어서, 액션 프로세스와 host 프로세스가 서로 직접 통신하지 않습니다.

## 프로세스

```text
startup / workspace.created hook ── ensure ── herdr-dock 의 radio pane: menu (목록)
                                                 └─ menu 안의 host 스레드 (host.log)
                                                     ├─ 메인 루프 (1초): heartbeat, $rd_now/$rd_state 토큰 갱신
                                                     └─ 워커 스레드 (5초): 재생 상태 확인, agent 재등록,
                                                                            맨 아래 위치 확인 (workspace.move)

start / stop / menu / play-N action ─────────── 목록 pane 과 같은 명령을 실행

play ── detached mpv (--title=herdr-radio) ── pane 과 무관하게 계속 재생
```

- 재생은 host의 자식이 아닙니다. `DETACHED_PROCESS`(Windows) 또는 `start_new_session`(Unix)으로 분리합니다. 그래서 pane을 닫아도 소리가 이어집니다.
- host는 menu 프로세스 안의 스레드입니다. 예전에는 pane 밖의 분리 프로세스였지만, herdr가 pane 셸의 자식 프로세스가 있을 때만 agent 등록을 유지해서 사이드바에 `radio`가 잠깐 나왔다 사라졌습니다. 그래서 menu가 host 역할을 겸하도록 바꿨습니다. stderr는 상태 폴더의 `host.log`에 남깁니다.
- 1초 heartbeat 쓰기가 다른 프로세스의 읽기와 겹치면 Windows에서 `PermissionError`(WinError 32)가 납니다. 이때는 그 틱의 heartbeat 쓰기만 건너뛰고 다음 틱에 다시 씁니다.
- Windows에서 host가 실행하는 보조 프로세스(`powershell`, `tasklist`, `taskkill`)와 herdr CLI 호출에도 `CREATE_NO_WINDOW`를 붙입니다. 이것이 없으면 5초마다 터미널 창이 뜨고 꺼집니다.
- 재생 확인과 agent 등록은 느릴 수 있어서(검색, socket 대기) 워커 스레드가 맡습니다. 메인 루프는 heartbeat와 토큰 갱신만 하므로, 워커가 느려도 토큰은 1초마다 나갑니다.
- host가 죽으면 토큰 ttl(15초)이 지나 사이드바 값이 사라집니다. 재생 자체는 멈추지 않습니다.
- hook은 heartbeat가 10초 안에 갱신됐으면 아무것도 하지 않습니다.
- `ensure`는 host heartbeat와 함께 저장된 pane이 아직 존재하는지 조회합니다. pane이 닫힌 경우 heartbeat가 남아 있어도 새 dock pane과 host/menu를 다시 시작합니다.

## dock 공유

`herdr-dock`은 feedbag과 같은 공용 workspace입니다. 자리 배정과 정리는 `herdr-dock-grid` 공용 모듈을 씁니다(feedbag의 `architecture.md` "herdr-dock 공용 규칙" 참고).

> `herdr-dock-grid` 연결은 필수입니다. `herdr plugin link <herdr-dock-grid 경로>`로 링크해야 하며, 링크되어 있지 않으면 안내 메시지와 함께 종료합니다. 이 플러그인에는 `dock_layout.py`, `herdr_api.py` 복사본이 없습니다.

1. 시작할 때 `ensure_dock_pane("herdr-radio", cwd)`로 자기 pane을 받습니다. 없으면 워크스페이스를 만들고, 빈 자리가 없으면 격자로 나눕니다.
2. 같은 pane에서 `menu`를 실행합니다. menu가 host 스레드를 함께 띄우고, 그 스레드가 `pane.report_agent`로 `radio` 가짜 agent를 등록합니다. agent 등록은 pane 셸의 자식 프로세스가 있어야 유지되므로 host를 pane 밖에 두면 안 됩니다.
3. 워커가 5초마다 `workspace.move`로 dock을 맨 뒤에 둡니다. feedbag이 없어도 radio 블록은 맨 아래에 머뭅니다(dock을 맨 위로 옮긴 뒤 8초 안에 돌아오는 것을 확인했습니다).
4. 재생을 멈춰도 블록 pane은 남으므로 자리는 놓지 않습니다.

## 재생 상태 판단

`is_playing`은 다음 순서로 확인합니다.

1. `player.pid`에 적힌 프로세스가 살아 있는지 확인합니다. Windows에서는 `OpenProcess`와 `GetExitCodeProcess`로 확인해서 PowerShell을 띄우지 않습니다 (약 3ms).
2. pid 파일이 없거나 프로세스가 끝났으면 플레이어를 검색합니다. 검색은 무겁기 때문에 결과를 30초 동안 기억합니다. 정지하면 기억을 지웁니다.

| 플랫폼 | 검색 방법 |
| --- | --- |
| Windows | PowerShell `Get-CimInstance Win32_Process`에서 실행 파일 이름이 `mpv.exe` 또는 `ffplay.exe`인 프로세스만 검사하고, 명령줄에 `--title=herdr-radio`(또는 `-window_title herdr-radio`)가 있는 것 |
| Linux/macOS | `pgrep -f` 패턴이 실행 파일 이름 `mpv`/`ffplay`와 같은 창 제목 표식을 모두 요구하며, 자기 자신은 뺍니다 |

표식은 플레이어 인자에만 들어갑니다. host의 명령줄에는 `herdr-radio` 경로가 있지만 `--title=`는 없으므로 host를 플레이어로 오인하지 않습니다.
외부 프로세스 조회 명령은 5초 제한으로 실행되며, 실패하거나 시간이 초과되면 빈 결과로 처리합니다.

## 검색 결과 캐시

Radio Browser 검색 결과는 상태 폴더의 `search-cache.json`에 저장됩니다. 키워드는 앞뒤 공백을 제거하고 소문자로 정규화하므로 대소문자나 가장자리 공백만 다른 동일 검색은 10분 동안 저장된 결과를 재사용합니다. 만료된 항목은 다음 검색 때 제거됩니다. 캐시 파일을 쓰지 못해도 새 검색 결과는 사용할 수 있습니다.

## 재생 실패 감지

`last_end` 상태 파일로 끝난 이유를 기록합니다.

| 값 | 기록 시점 |
| --- | --- |
| `playing` | `play()`로 플레이어를 띄울 때 |
| `stopped` | `stop()`으로 정지할 때 |
| `failed` | 플레이어가 정지 없이 끝났을 때 (`is_playing`이 죽은 프로세스를 발견) |

`failed`이면 사이드바가 `✖ 실패`와 방송 이름을 보여 줍니다. mpv는 `--network-timeout=5`로 실행하므로, 연결이 안 되는 스트림도 몇 초 안에 끝나서 실패로 잡힙니다.

## 볼륨 (mpv 전용)

mpv는 `--input-ipc-server`로 띄웁니다. 명령은 JSON 한 줄입니다.

- Windows: 이름 있는 파이프 `\\.\pipe\herdr-radio-mpv`
- Linux/macOS: 상태 폴더의 `mpv.sock`

`volume-up`/`volume-down`은 `["add", "volume", ±5]`를 보내고, 결과를 `["get_property", "volume"]`로 읽어 출력합니다. 재생 중인 mpv가 없으면 안내 문구를 보여 줍니다. ffplay는 IPC가 없어서 볼륨을 바꿀 수 없습니다.

Windows 파이프 경로를 확인하는 방법: 실제로 `\\.\pipe\...` 형식이어야 열립니다. `\`를 하나만 쓰면 `No such file or directory`가 납니다.

## 상태 파일

`HERDR_PLUGIN_STATE_DIR` 아래에 둡니다. 기본 위치는 Windows에서 `%LOCALAPPDATA%\herdr\plugins\herdr-radio`, Linux/macOS에서 `~/.local/state/herdr/plugins/herdr-radio`입니다. 설정 폴더는 `HERDR_PLUGIN_CONFIG_DIR`이며 기본 위치는 Windows에서 `%APPDATA%\herdr\plugins\config\herdr-radio`, Linux/macOS에서 `~/.config/herdr/plugins/config/herdr-radio`입니다.

| 파일 | 내용 |
| --- | --- |
| `workspace.id`, `pane.id` | dock workspace와 host pane |
| `heartbeat` | host 생존 확인 시각 |
| `starting` | ensure 중복 실행 방지 |
| `last_end` | 마지막 재생이 끝난 이유: `playing`, `stopped`, `failed` |
| `mpv.sock` | Linux/macOS에서 mpv IPC 소켓 (Windows는 파이프를 씁니다) |
| `host.log` | host의 stderr. 오류가 여기에 남습니다 |
| `player.pid` | 마지막으로 띄운 플레이어 pid (보조) |
| `station.json` | 마지막 방송 이름과 URL. `start`가 같은 방송을 다시 틉니다 |
| `search-cache.json` | Radio Browser 검색 결과 캐시 (검색어별 10분) |

방송 목록은 상태 폴더가 아니라 설정 폴더(`HERDR_PLUGIN_CONFIG_DIR`)의 `config.json`입니다.

## 파일

| 파일 | 역할 |
| --- | --- |
| `src/extend/radio.py` | 명령(ensure, host, start, stop, menu, status, play), host 루프, Radio Browser 검색, 재생 |
| `src/core/i18n.py`, `src/core/texts.py` | 언어 결정과 문장 조회 (화면과 무관한 순수 로직) |
| `src/core/search.py`, `src/core/stations.py` | 검색 규칙, 방송 목록 정리와 고르기 (화면과 무관한 순수 로직) |
| `src/extend/intro.py` | herdr-dock 의 소개 상자 (플러그인 자체 파일) |
| `src/genres.json` | 메뉴의 장르별 추천 방송 (`config.json`의 `genres`가 있으면 그것을 씀) |
| `herdr-dock-grid/src/dockgrid_extend/herdr_api.py` | herdr CLI와 socket 호출. 링크된 herdr-dock-grid 의 공용 모듈을 씁니다(복사본 없음) |
| `config.example.json` | 방송국 설정 예시 |
| `herdr-plugin.toml` | 플랫폼별 startup, hook, 액션, pane 선언 |

## 새 방송국 액션 추가

`play-N` 액션은 `herdr-plugin.toml`에 Windows와 Linux/macOS 항목을 한 쌍씩 둡니다. 번호는 1~6까지 있습니다. 6개를 넘기려면 두 항목을 같은 형식으로 추가하고, `cmd_play`의 범위는 `config.json` 길이로 정해지므로 코드는 고치지 않아도 됩니다.
