# TODO

## 결정 필요 (2026-12-11)

- [x] **0바이트 config.json 을 거부하는 동작이 의도인지 (결정: (b) 채택, 2026-12-11)**
  - 결정: 0바이트(또는 공백만 있는) config.json 은 빈 객체로 보고 저장합니다. 잃을 설정이 없으므로 거부하지 않습니다. 그 밖의 JSON 오류는 기존대로 `ConfigRefused` 로 거부합니다.
  - 적용: `save_station` (`src/extend/radio.py:780` 근처, 읽기 블록의 `text.strip()` 분기).
  - 테스트: `SaveStationTest.test_empty_file_is_treated_as_empty_config`, `test_whitespace_only_file_is_treated_as_empty_config`, 기존 `test_refuses_broken_json_and_leaves_file_unchanged` (`tests/test_config_save_and_mpv.py`).

- [ ] **Windows 실제 mpv 에서 응답 대기 시간 제한 확인**
  - 코드와 모의 파이프 테스트는 끝났습니다 (아래 "Windows 에서 mpv 응답 대기" 항목). 실제 mpv 확인은 아직입니다.
  - 확인 방법: mpv 를 띄운 뒤 `SuspendThread` 로 멈추고, `python src/extend/radio.py volume-up` 의 실행 시간을 잽니다. 2초 안에 끝나고 `None` 처리로 메시지가 나와야 합니다.

## 버그 (확인 필요)
개선할 점 목록입니다. 위에 있을수록 먼저 할 일입니다. 코드를 읽어 찾은 항목이라 실행으로 확인하지 않은 것은 "확인 필요"로 표시했습니다.

## 버그 (확인 필요)

- [x] **Linux/macOS에서 host를 재생 중으로 오인할 수 있음**
  - `is_playing`과 `stop`이 `pgrep -f herdr-radio`를 씁니다.
  - host 프로세스의 명령줄에는 `--state .../herdr/plugins/herdr-radio`가 들어 있어서 매치될 수 있습니다.
  - 결과: 재생하지 않아도 `▶ 재생 중`으로 보이고, `stop`이 host 프로세스에 SIGTERM을 보내 블록이 사라질 수 있습니다.
  - 고칠 방향: 플레이어 이름(`mpv`, `ffplay`)으로 먼저 거르고, 마커는 `--title`처럼 플레이어 인자에만 씁니다. Windows 쪽 필터와 맞춥니다.
  - 확인 방법: Linux 또는 macOS에서 `start` 후 `stop`을 실행해 host가 살아 있는지 봅니다.
  - 처리: 실행 파일 이름과 마커 인자만 맞추고(`PLAYER_PATTERNS`), 외부 명령에는 5초 제한을 둡니다 (`tests/test_radio.py`).

- [x] **검색 응답 오류가 메뉴를 멈춤**
  - `api_get`은 `OSError`만 잡습니다. 응답이 JSON이 아니면 `json.load`가 `ValueError`를 던지고, `menu`의 `RuntimeError` 처리에 걸리지 않아 pane이 종료됩니다.
  - 고칠 방향: `ValueError`도 잡아 다음 서버로 넘기거나 `RuntimeError`로 바꿉니다.

- [x] **config.json 형식 오류에 약함**
  - `load_stations`는 `item.get`을 가정합니다. 항목이 문자열이거나 `stations`가 목록이 아니면 예외가 납니다.
  - 고칠 방향: 타입을 확인하고, 잘못된 항목은 건너뛰면서 `menu`에 경고를 한 줄 보여 줍니다.

## 성능

- [x] **Windows에서 5초마다 PowerShell을 띄움**
  - 처리: pid 파일의 프로세스는 `OpenProcess`로 확인하고(3ms), 검색은 pid 파일이 없을 때만 30초에 한 번 합니다.
  - `is_playing`은 `player_pids`를 호출하고, 그때마다 `powershell -Command`를 실행합니다. 콘솔 창이 깜빡이거나 1초 가까이 걸릴 수 있습니다.
  - 고칠 방향: `tasklist /FI "IMAGENAME eq mpv.exe" /FO CSV /NH`처럼 가벼운 명령을 쓰거나, 플레이어 pid를 `player.pid`에 기록하고 `OpenProcess`로 살아 있는지만 확인합니다.
  - 측정 방법: `Measure-Command { python src/extend/radio.py status }`로 소요 시간을 잽니다.

- [x] **조회와 재생 확인을 같은 루프에서 처리**
  - 처리: 재생 확인과 agent 등록은 워커 스레드가 맡고, 1초 루프는 heartbeat와 토큰 갱신만 합니다.
  - host 루프에서 `search`는 쓰지 않지만, 재생 상태 확인과 `workspace.list`/`pane.list` 호출이 1초 루프 안에 있습니다. 사용량 블록 개발 때 확인된 "루프가 멈추면 애니메이션이 멈춤"과 같은 문제입니다.
  - 처리: 재생 확인과 agent 등록은 워커 스레드(`Host.worker`)가 맡습니다.

## 기능

- [x] **방송국 추가 메뉴 항목**: 검색 결과에서 방송국을 `config.json`에 저장하는 옵션을 둡니다. 지금은 URL을 손으로 옮겨야 합니다.
- [x] **볼륨 조절**: mpv는 IPC 소켓이나 `--input-ipc-server`로 볼륨을 바꿀 수 있습니다. 액션 `volume-up`, `volume-down`을 추가합니다. ffplay는 지원하지 않으므로 mpv 전용으로 명시합니다.
- [x] **재생 실패 감지**: 플레이어가 바로 종료되면 `station.json`은 그대로이고 사이드바에는 `정지`로 보입니다. 실패 이유(스트림 끊김, 404)를 `$rd_state`에 `✖ 실패`처럼 구분해 올립니다.
- [x] **다음/이전 방송 액션**: `station.json`과 `config.json` 순서를 써서 이동합니다.
- [x] **검색 결과 캐시**: 같은 키워드는 10분 동안 상태 폴더의 `search-cache.json`에서 읽습니다 (`cached_search`).

## 문서, 배포

- [ ] **라이선스 정하기**: README가 "미정"입니다. `herdr_api.py`가 MIT 코드를 가져왔으므로 MIT 등 호환되는 라이선스를 정하고 `LICENSE` 파일을 추가합니다.
- [x] **`.gitattributes` 추가**: 커밋마다 줄바꿈 경고가 납니다. `* text=auto eol=lf`를 넣습니다. feedbag 저장소의 같은 항목과 맞춥니다.
- [x] **README에 `docs/` 링크 추가**: 설치 방법은 README, 설정과 사용법은 `docs/usage.md`(영문)와 `docs/usage.ko.md`(한국어)로 나눕니다.
- [x] **GitHub 저장소 설정**: topic `herdr-plugin`과 설명이 이미 있는 것을 GitHub API로 확인했습니다.

## 공용 dock (herdr-dock)

- [x] **dock 코드 중복 정리**: 자리 배정은 `herdr-dock-grid` 공용 모듈(`ensure_dock_pane`)을 씁니다. `pick_pane`과 `find_workspace`는 쓰지 않아 지웠습니다(0.5.5). `keep_at_bottom`은 radio 의 고유 동작으로 남깁니다.
- [x] **radio 블록이 맨 아래에 있지 않을 때**: feedbag이 없으면 `keep_at_bottom`만 믿어야 합니다. feedbag todo의 "다른 블록만 있을 때 순서"와 같은 문제입니다.
  - 처리: radio 워커가 5초마다 `keep_at_bottom`을 호출합니다. dock을 맨 위로 옮긴 뒤 8초 만에 맨 아래로 돌아오는 것을 확인했습니다.

- [ ] **2x2 배치 공용화 (현재 상태 정리, 동작 변경 없음)**
  - 중복 위치: `ensure_intro` (`src/extend/radio.py:526`), `keep_at_bottom` (`src/extend/radio.py:555`), `workspace_panes` (`src/extend/radio.py:521`).
  - `grid_split` 은 복사본이 아니다. radio 는 `dock.grid_split` 을 호출한다 (`src/extend/radio.py:538`, 원본 `herdr-dock-grid/src/dockgrid_core/dock_layout.py:420`).
  - 원본과 다른 점:
    - `ensure_intro` 는 sidebar 칸을 거르지 않는다 (`radio.py:527`). timekit·simple-git·feedbag 은 `is_sidebar` 로 거른다 (`timekit.py:321`, `dock.py:354`, `feedbag.py:171`). radio 에는 `is_sidebar` 함수가 없다.
    - `keep_at_bottom` 은 `request` 실패를 잡지 않고 그대로 던지며 반환값이 없다 (`radio.py:556-560`). timekit 은 bool 을 반환하고 (`timekit.py:347`), simple-git 과 feedbag 은 실패를 무시한다 (`dock.py:385`).
    - `dock_layout.grid_split` 은 `split` 에 `--no-focus` 가 없다 (`dock_layout.py:439`). stockpulse 의 로컬 복사본은 있다 (`stockpulse.py:133`). 공용화하면 포커스 동작이 바뀐다.
  - 공용화 시 주의점:
    - `is_sidebar` 필터를 radio 에 추가하면 빈 칸 판단과 블록 수 판단이 바뀐다. sidebar 가 있는 workspace 에서 확인한 뒤 맞춘다.
    - `keep_at_bottom` 예외 처리를 맞추면 5초 주기 워커(`radio.py:657`) 동작이 바뀐다. 실패가 던져지던 것이 조용히 무시되는 방향이 되는지 정한다.
    - `--no-focus` 를 공용에 넣을지 정하기 전에는 radio 호출 결과(포커스 이동)를 실행으로 확인한다. 확인 필요.
  - 근거 목록: 위 파일:줄은 2026-12-11 확인. 실행 확인은 하지 않았다.

## 테스트

- [ ] **저장 PID의 프로세스 재사용 방지 (확인 필요)**
  - PID가 재사용되면 다른 프로세스를 재생 중으로 오인하거나 중지할 수 있다. 실행 파일/명령 식별을 함께 저장하는 방안을 재현 테스트 후 결정한다.

- [x] **테스트 디렉터리 만들기**: `tests/test_radio.py` 15개 (short_name, 방송국 목록, 검색 응답, 플레이어 패턴, 제한 시간, 검색 캐시).
  - `short_name`: 긴 이름이 `NAME_WIDTH`에서 잘리고 `…`이 붙는지
  - `load_stations`: 빈 url을 건너뛰고 name이 없으면 url을 쓰는지
  - `search` 응답 처리: 빈 `url_resolved`를 `url`로 대체하는지 (HTTP는 가짜 응답으로 막습니다)

## 실행 확인에서 찾은 개선점 (2026-10-21)

- [x] **ensure 가 heartbeat 만 보고 일찍 끝남** (pane 이 있는지도 확인하도록 고쳤다. `PaneAliveTest`. 살아 있는 블록에 다시 실행해도 pane 이 늘지 않음을 확인했다): `cmd_ensure`는 heartbeat 가 살아 있으면 바로 끝난다. pane 을 닫은 뒤 10초 안에 다시 실행하면 블록이 올라오지 않았다. 고칠 방향: pane 이 실제로 있는지도 확인하고, host 가 끝날 때 heartbeat 를 지운다. 확인: pane 을 닫고 바로 `ensure` 를 실행.
- [ ] **블록을 빼는 명령이 없음**: `stop` 은 재생만 멈추고 블록은 그대로 둔다. 블록 제거 명령을 추가할지 정한다.
- [ ] **pane 을 닫을 때 재생 정리 확인 필요**: host 가 끝나도 mpv 가 남는지 확인하고, 남으면 정리 방법을 정한다. host 가 일찍 끝나는 경우는 아래 "host 스레드가 끝나면" 항목과 함께 본다.

## 소스 분석 (2026-12-02)

코드를 읽어 찾은 항목입니다. "확인됨"은 코드에서 직접 본 내용이고, "확인 필요"는 실행해 보지 않은 추정입니다. 위에 있을수록 먼저 할 일입니다.

- [x] **방송 저장이 config.json 을 덮어씀 (확인됨)**: `save_station` (`src/extend/radio.py:780`)
  - `stations` 가 목록이 아니면 `data` 를 `{"stations": []}` 로 바꿔서, `genres` 만 있는 config.json 에 방송을 저장하면 장르 설정이 사라집니다.
  - JSON 이 깨져 있으면 `data = {}` 로 바꿔 파일 전체를 새로 씁니다. 사용자가 쉼표 하나만 고치면 되는 파일을 날립니다.
  - 고칠 방향: 기존 dict 를 그대로 두고 `stations` 만 고칩니다. 파일을 읽지 못하면 저장을 거부하고 메시지를 보입니다. 쓸 때는 `State.write` 처럼 임시 파일을 거쳐 바꿉니다.
  - 확인: 테스트 `SaveStationTest` (`tests/test_config_save_and_mpv.py`) 로 확인했습니다. 실제 `a 1` 실행으로 파일 내용을 비교하는 확인은 아직 안 했습니다.
  - 처리 (2026-12-11): 파일을 읽지 못하면(JSON 오류, 권한 등) `ConfigRefused` 로 저장을 거부하고 `msg.save_failed` 메시지를 보입니다. 파일이 없을 때만 새로 만듭니다. 다른 키(genres 등)는 그대로 둡니다. 쓰기는 같은 폴더의 임시 파일을 `os.replace` 로 바꿉니다 (`write_json_atomic`).
  - 테스트: `tests/test_config_save_and_mpv.py` 의 `SaveStationTest` (깨진 JSON 거부, 다른 키 보존, stations 가 목록이 아닐 때 거부, 임시 파일 정리, 실패 시 원본 유지).

- [ ] **검색 응답이 목록이 아니면 메뉴가 종료될 수 있음 (확인 필요)**: `search` (`src/extend/radio.py:257`). JSON 이 아닌 응답은 위 "검색 응답 오류가 메뉴를 멈춤" 항목에서 처리했고, 이 항목은 JSON 이지만 목록이 아닌 경우만 다룹니다.
  - 응답이 JSON 이지만 목록이 아니면(예: `{"error": ...}`) `for station in stations` 가 문자열 키를 돌고 `station.get` 에서 `AttributeError` 가 납니다. `search_and_pick` 은 `RuntimeError` 만 잡으므로 pane 이 끝납니다.
  - 고칠 방향: `isinstance(stations, list)` 를 확인해 아니면 `RuntimeError` 로 바꿉니다.
  - 확인: `api_get` 을 가짜 dict 응답으로 바꾸고 `k` 검색을 실행. `tests/test_search_errors.py` 에 같은 경우를 추가합니다.

- [ ] **Windows 에서 mpv 응답 대기에 시간 제한이 없음 (확인 필요)**: `send_mpv` (`src/extend/radio.py:447`)
  - Unix 는 소켓에 2초 제한이 있지만, Windows 파이프 경로는 `readline()` 이 무한정 기다립니다. mpv 가 멈추면 `volume-up` 액션이 끝나지 않습니다.
  - 고칠 방향: 읽기를 스레드에서 하고 2초 뒤에는 `None` 을 돌려줍니다. 또는 파이프를 overlapped 로 엽니다.
  - 확인: mpv 를 `SuspendThread` 등으로 멈춘 뒤 `volume-up` 실행 시간을 잽니다.
  - 테스트: `tests/test_config_save_and_mpv.py` 의 `WindowsMpvTimeoutTest` 4건 (모의 파이프 `FakePipe`, 0.1초 안에 `None`). 실제 mpv 확인은 위 "결정 필요" 절의 미확인 항목입니다.
  - 처리 (2026-12-11): Windows 파이프 읽기를 `read_line_with_timeout` 스레드에 넣고 `MPV_REPLY_SECONDS`(2초) 뒤 `None` 을 돌려줍니다. Unix 소켓도 같은 2초 제한을 씁니다. 시간이 지나 남은 읽기 스레드는 데몬이라 프로세스 종료를 막지 않습니다.
  - 확인 필요: 실제 mpv 를 멈춘 상태에서 `volume-up` 시간을 재지 않았습니다. 시간 초과 뒤 파이프 핸들을 닫을 때 Windows 에서 블록되지 않는지도 실행으로 보지 않았습니다. 테스트는 모의 파이프(`FakePipe`)로만 확인했습니다.

- [ ] **host 스레드가 끝나면 두 번째 메뉴가 같은 pane 에 뜰 수 있음 (확인 필요)**: `Host.run` (`src/extend/radio.py:696`), `cmd_ensure` (`src/extend/radio.py:604`)
  - herdr 소켓 실패가 10번 쌓이면 host 스레드가 끝나고 heartbeat 가 지워집니다. 메뉴 프로세스는 계속 살아 있습니다.
  - 그 뒤 `ensure` 가 실행되면 `host_alive()` 가 거짓이고 pane 은 살아 있으므로 `pane run` 으로 메뉴 명령을 한 번 더 보냅니다. 두 메뉴가 같은 입력을 나눠 받을 수 있습니다.
  - 고칠 방향: host 가 끝나면 메뉴도 끝내거나, `ensure` 가 pane 안의 프로세스 존재를 먼저 확인하게 합니다.
  - 확인: herdr 소켓을 막아 host 를 끊은 뒤 `ensure` 를 두 번 실행하고 pane 프로세스 수를 셉니다.

- [ ] **worker 스레드가 예외로 조용히 멈춤 (확인 필요)**: `Host.worker` (`src/extend/radio.py:686`)
  - `except OSError` 만 잡습니다. `keep_at_bottom` 의 `w["workspace_id"]` 같은 `KeyError` 가 나면 워커가 죽고, 메인 루프는 heartbeat 를 계속 써서 살아 있는 것으로 보입니다. 재생 상태와 agent 등록이 그 뒤로 멈춥니다.
  - 고칠 방향: 루프 안에서 `Exception` 을 잡아 `write_host_log` 에 남기고 계속 돕니다.

- [ ] **모드(`mods/herdr-radio/main.js`)가 CLI 와 상태를 공유하지 않음 (확인됨)**
  - 모드는 mpv 를 직접 띄우고 `player.pid`, `station.json`, `last_end` 를 쓰지 않습니다. 그래서 모드로 튼 방송은 CLI 와 도크에서 `정지`로 보입니다.
  - mpv 실행 인자에 `--input-ipc-server` 가 없어 모드로 튼 방송은 볼륨 조절이 안 됩니다.
  - `ROOT = "C:/work/app/herdr-radio"` 가 하드코딩되어 있어 다른 PC 에서는 설정과 장르 파일을 못 찾습니다.
  - 고칠 방향: 모드가 `python src/extend/radio.py start` / `stop` 을 부르게 바꿉니다. 그러면 상태 파일과 볼륨이 한 경로로 맞습니다. `ROOT` 는 플러그인 설치 경로(`installed_plugin_path`)에서 얻습니다.

- [ ] **Linux/macOS 메뉴가 재생 상태를 갱신하지 않음 (확인됨)**: `read_line_animated` (`src/extend/radio.py:1015`)
  - 비 Windows 는 `input()` 을 쓰므로 입력을 기다리는 동안 카세트와 재생 상태가 바뀌지 않습니다. 재생이 끝나도 화면은 `▶ PLAY` 로 남습니다.
  - 고칠 방향: `select` 로 stdin 을 짧게 기다리며 같은 그리기 루프를 쓰거나, 그리기 스레드를 따로 둡니다. 낮은 우선순위입니다.

- [ ] **방송 목록 화면의 그리기 경로가 파일을 자주 읽음 (확인 필요)**: `station_menu.draw` (`src/extend/radio.py:965`)
  - 0.25초마다 `is_playing` 과 `last_station` 을 직접 부릅니다. `menu` 가 쓰는 `playing_cache` 와 같은 방식으로 맞춥니다. 낮은 우선순위입니다.

- [ ] **테스트가 없는 핵심 동작**: `tests/` 에 `save_station`, `step_list` / `cmd_step`(순환 이동), `cmd_volume`, `send_mpv`, `is_playing` 의 Windows 경로에 대한 테스트가 없습니다.
  - 위 "설정 덮어쓰기" 와 "볼륨 대기" 항목을 고칠 때 같이 추가합니다.

- [ ] **죽은 코드와 무제한 로그 정리 (확인됨, 낮음)**
  - `Host.run` 의 `self.state.remove("starting")` 는 아무도 `starting` 파일을 쓰지 않습니다. 지웁니다.
  - `write_host_log` 는 `host.log` 를 계속 덧붙이기만 합니다. 일정 크기(예: 256KB)를 넘으면 `host.log.1` 로 옮깁니다.
