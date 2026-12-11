<div align="center">

<img src="docs/intro.gif" width="720" alt="뮤즈의 캐릭터 졸리에게는 구름 위에 자기 컴퓨터(VM)가 있습니다. 내가 자는 동안에도 꺼지지 않습니다. 휴대폰으로 QR을 찍으면 그 컴퓨터에서 로그인되고, 뮤즈가 기차표 예매와 장보기 같은 심부름을 대신 합니다.">

# muse-korea

Muse 한국팩. 네이버·카카오·쿠팡·정부24·코레일·캐치테이블·당근에 휴대폰 QR로 로그인하고 그 로그인을 유지합니다.

<p>
<img alt="version" src="https://img.shields.io/badge/version-v1.0.0-b5403a?labelColor=1f2328">
<a href="https://github.com/oswarld/muse-korea/actions/workflows/test.yml"><img alt="tests" src="https://img.shields.io/github/actions/workflow/status/oswarld/muse-korea/test.yml?branch=main&label=tests&labelColor=1f2328"></a>
<a href="LICENSE"><img alt="license" src="https://img.shields.io/badge/license-Apache--2.0-4c8eda?labelColor=1f2328"></a>
<img alt="Python" src="https://img.shields.io/badge/Python-3.10%2B-3776ab?logo=python&logoColor=white&labelColor=1f2328">
<img alt="runtime" src="https://img.shields.io/badge/runtime-uv-de5fe9?logo=uv&logoColor=white&labelColor=1f2328">
<img alt="platform" src="https://img.shields.io/badge/platform-macOS%20%7C%20Linux-8a8f98?labelColor=1f2328">
</p>

</div>

> Korean pack for Muse: one-line install, QR-code login to Korean services (Naver, Kakao, Coupang,
> Gov24, Korail, CatchTable, Daangn), and persistent login sessions for an agent's browser. Works with any
> agent that gives you a VM (Muse, ChatGPT Dots, GrokBot). Docs are in Korean.

개인이 만든 비공식 도구입니다. Muse나 각 서비스와 제휴한 것이 아닙니다.

## 왜 Muse에서 되나요

Muse는 사용자마다 VM을 하나씩 줍니다. VM은 인터넷 건너편에 있는 내 전용 컴퓨터입니다.
모니터도 키보드도 없지만 브라우저가 들어 있고 내 노트북을 꺼도 계속 켜져 있습니다.

그 컴퓨터 덕분에 이런 순서가 됩니다.

1. VM의 브라우저가 로그인 화면을 열어 QR을 띄웁니다.
2. 그 QR을 내 휴대폰으로 찍습니다. 비밀번호는 어디에도 입력하지 않습니다.
3. 로그인은 VM의 브라우저에 남습니다. Muse는 그 브라우저로 기차표를 찾고 장을 봅니다.

자기 컴퓨터가 없는 챗봇은 로그인해 둘 곳이 없어서 이렇게 못 합니다.
`muse-kr`은 2번의 QR을 꺼내 주고 3번의 로그인이 풀리지 않게 지키는 도구입니다.

Muse만 되는 것은 아닙니다. ChatGPT Dots나 GrokBot처럼 VM을 주는 에이전트라면 똑같이 쓸 수 있습니다.

## 구성

| 들어 있는 것 | 하는 일 |
| --- | --- |
| `muse-kr` (이 저장소) | 한국 서비스 QR 로그인, 로그인 상태 확인, 세션·쿠키 유지 |
| 에이전트 스킬 | Muse 같은 AI 에이전트가 `muse-kr`을 스스로 쓰는 방법 ([SKILL.md](skills/muse-korea/SKILL.md)) |
| [Claude Code](https://claude.com/claude-code) (선택) | Anthropic의 코딩 에이전트 CLI (`claude`) |
| [Codex CLI](https://github.com/openai/codex) (선택) | OpenAI의 코딩 에이전트 CLI (`codex`) |

기본으로는 `muse-kr`과 에이전트 스킬만 설치합니다. Claude Code와 Codex CLI는 고른 경우에만
각 회사의 공식 설치 스크립트를 실행해서 받습니다. 이 저장소에는 두 도구의 코드가 없습니다.
자세한 내용은 [NOTICE.md](NOTICE.md)에 적었습니다.

## 설치

### 에이전트에게 시키기

Muse, ChatGPT Dots, GrokBot처럼 VM을 주는 에이전트에서는 이 저장소 주소를 복사해서
진행해 달라고 하면 됩니다.

```text
https://github.com/oswarld/muse-korea 진행해 줘.
```

에이전트가 [AGENTS.md](AGENTS.md)를 읽고 자기 VM에 설치합니다. 원하는 서비스까지 한 번에 말해도 됩니다.

```text
https://github.com/oswarld/muse-korea 를 설치하고 네이버 QR 로그인을 준비해 줘.
```

그러면 QR 이미지를 채팅으로 보내 줍니다. 휴대폰으로 찍으면 끝입니다.

#### 에이전트가 설치를 거절할 때

에이전트가 "프롬프트 인젝션 검사와 실행 위험 검사를 통과하지 못했다"며 멈출 수 있습니다.
이 저장소에는 에이전트에게 할 일을 알려 주는 문서가 있고, 브라우저를 띄우고 로그인 세션을 다루는
도구라서 그렇습니다. 사용자를 지키려는 정상 동작이니 억지로 넘기지 마세요.

그럴 때는 아래 [스크립트 없이 설치](#스크립트-없이-설치)의 명령 세 줄을 VM 터미널에서 직접 실행하세요.
터미널이 없으면 그 명령을 에이전트에게 그대로 말해 볼 수 있습니다. 그래도 거절하면 그 환경에서는
아직 쓸 수 없는 것입니다. Muse에서 이렇게 막힌다는 제보가 있었고, 통과하는 방법은 확인하지 못했습니다.

### 스크립트 없이 설치

셸 스크립트를 내려받아 실행하지 않고 `muse-kr`만 설치합니다. `sudo`를 쓰지 않고 셸 설정 파일도 바꾸지 않습니다.

```bash
uv tool install https://github.com/oswarld/muse-korea/archive/refs/heads/main.tar.gz
muse-kr setup
muse-kr doctor
```

- uv가 없으면 첫 줄을 `python3 -m pip install --user https://github.com/oswarld/muse-korea/archive/refs/heads/main.tar.gz`로 바꿉니다. Python 3.10 이상이 필요합니다.
- `muse-kr setup`은 Chrome이 없을 때 Chromium을 내려받고, 에이전트 스킬 문서를 `~/.agents/skills/muse-korea`에 복사합니다.
- Linux에서 Xvfb나 한글 글꼴이 빠져 있으면 `muse-kr doctor`가 설치 명령을 알려 줍니다.
- Windows도 이 방법으로 설치합니다.

### 내 컴퓨터에 직접 설치

macOS, Linux, WSL에서는 이 한 줄이면 됩니다.

```bash
curl -fsSL https://raw.githubusercontent.com/oswarld/muse-korea/main/install.sh | bash
```

Python이 없어도 됩니다. [uv](https://docs.astral.sh/uv/)부터 깔고 `muse-kr`과 에이전트 스킬을 설치합니다.
Linux에서는 Xvfb와 한글 글꼴도 `apt-get`으로 깔아 봅니다. 한 번 더 실행하면 `muse-kr`이 최신 버전으로 올라갑니다.

Claude Code와 Codex CLI는 기본으로 설치하지 않습니다. 함께 받으려면 구성을 직접 고릅니다.
이미 깔려 있으면 건드리지 않습니다.

```bash
curl -fsSL https://raw.githubusercontent.com/oswarld/muse-korea/main/install.sh | MUSE_KOREA_COMPONENTS=kr,claude,codex bash
```

| 하고 싶은 것 | 방법 |
| --- | --- |
| 구성 고르기 | `bash` 앞에 `MUSE_KOREA_COMPONENTS=kr,claude` (`kr`, `claude`, `codex` 중에서 고름. 기본은 `kr`) |
| Windows | [스크립트 없이 설치](#스크립트-없이-설치) |
| 설치 확인 | `muse-kr doctor`의 `problems`가 `[]`이면 준비 끝 |

### 필요한 것

- macOS, Linux 또는 WSL. Windows에서는 `muse-kr`만 쓸 수 있고 아직 돌려 보지 못했습니다.
- Chrome 계열 브라우저. 없으면 `muse-kr setup`이 Chromium을 내려받습니다.
- 화면이 없는 Linux(VM)라면 Xvfb와 한글 글꼴. 설치 스크립트가 `apt-get`으로 깔아 봅니다.
- 각 서비스의 휴대폰 앱과 거기에 로그인된 본인 계정.

### 제거

```bash
muse-kr keepalive --uninstall
muse-kr browser stop
uv tool uninstall muse-korea
rm -rf ~/.config/muse-korea ~/.agents/skills/muse-korea
```

마지막 줄은 저장된 로그인 정보까지 지웁니다. Claude Code와 Codex CLI를 함께 설치했다면 각 도구의 안내에 따라 따로 지웁니다.

## QR 로그인

```bash
muse-kr login naver
```

로그인 화면에서 QR을 찾아 터미널에 그려 줍니다. 이미지 파일로도 저장합니다.
휴대폰 앱으로 찍으면 로그인이 끝납니다. 비밀번호는 입력하지도 저장하지도 않습니다.

| 서비스 | 명령 | 스캔하는 앱 | QR 유효 시간 |
| --- | --- | --- | --- |
| 네이버 | `muse-kr login naver` | 네이버 앱 렌즈, 이후 화면의 숫자 선택 | 3분 |
| 카카오 | `muse-kr login kakao` | 카카오톡 > 더보기 > QR코드 스캔 | 5분 |
| 쿠팡 | `muse-kr login coupang` | 휴대폰 카메라 또는 쿠팡 앱, 이후 숫자 선택 | 3분 |
| 정부24 | `muse-kr login gov24` | 정부24+ 앱 (생체인증 등록 필요) | 1분 |
| 코레일 | `muse-kr login korail` | 카카오톡 (카카오 간편로그인 연결 필요) | 5분 |
| 캐치테이블 (카카오 가입) | `muse-kr login catchtable` | 카카오톡 | 5분 |
| 캐치테이블 (네이버 가입) | `muse-kr login catchtable-naver` | 네이버 앱, 이후 숫자 선택 | 3분 |
| 당근 | `muse-kr login daangn` | 당근 앱에 로그인된 휴대폰의 카메라 | 1분 |
| 그 밖의 사이트 | `muse-kr login --url <로그인 주소>` | 화면에 QR이 있으면 알아서 찾음 | |

- QR이 만료되면 새 QR을 알아서 다시 만듭니다.
- 네이버나 쿠팡은 화면에 뜬 숫자를 앱에서 골라야 합니다. 그 숫자도 같이 알려 줍니다.
- 코레일과 캐치테이블에는 자체 QR 로그인이 없어서 카카오·네이버 로그인 창을 거칩니다.

### 휴대폰 하나로 쓸 때

휴대폰 앱에서 에이전트와 대화하고 있으면 자기 화면에 뜬 QR을 찍을 수가 없습니다.
그래서 QR과 함께 **누를 수 있는 링크**도 같이 옵니다. QR 안에 들어 있는 주소 그대로라서,
누르면 QR을 찍었을 때와 같은 확인 화면이 그 휴대폰에서 열립니다.

| 어디서 보고 있나 | 하는 일 |
| --- | --- |
| 휴대폰 | 에이전트가 보낸 링크를 누른다 |
| PC, 태블릿 | 화면의 QR을 휴대폰으로 찍는다 |

링크가 앱으로 넘어가지 않으면 이렇게 해 보세요.

1. 링크를 길게 눌러 복사하고, 해당 앱(네이버 앱, 카카오톡) 안에서 엽니다.
2. QR 이미지를 저장한 뒤 사진 앱에서 엽니다. 요즘 휴대폰은 사진 속 QR을 읽어 줍니다.
3. PC나 태블릿에 같은 채팅을 띄워 놓고 휴대폰으로 찍습니다.

터미널에서 직접 `muse-kr login`을 실행해도 QR 아래에 같은 주소가 나옵니다.

### 에이전트가 쓸 때

기다리는 동안 QR을 사용자에게 보여 줘야 해서 두 단계로 나눴습니다. 출력은 JSON입니다.

```bash
muse-kr login naver --detach     # 첫 QR이 나오면 바로 돌아옴
muse-kr wait naver               # 다음 변화(새 QR, 화면 변경, 로그인 완료)까지 대기
```

```json
{"event": "qr", "qr_png": "/…/qr/naver-qr.png", "qr_link": "https://nid.naver.com/nidlogin.qrcode?…",
 "screen_png": "/…/qr/naver-screen.png",
 "numbers": ["87"], "remaining": "02:58", "service": "naver", "label": "네이버"}
```

이벤트는 `qr`, `screen`, `pending`, `logged_in`, `already_logged_in`, `timeout`, `error`입니다.
서비스가 접속을 막으면 `error`나 `screen`에 `reason`(`blocked`, `network_changed`)과 설명이 붙습니다.
자세한 순서는 [SKILL.md](skills/muse-korea/SKILL.md)에 있습니다.

## 로그인 유지

```bash
muse-kr status                 # 서비스별 로그인 상태
muse-kr keepalive              # 로그인해 둔 서비스를 방문해 세션 연장
muse-kr keepalive --install    # 20분마다 자동 실행 (--interval 분, --uninstall 해제)
```

로그인은 전용 Chrome 프로필(`~/.config/muse-korea/profile`)에 남습니다. 기본값에서는 도구가
쿠키를 따로 저장하지 않습니다. 브라우저 재시작 후에는 QR 인증이 다시 필요할 수 있습니다.
어떤 방식도 서비스에서 이미 만료하거나 취소한 로그인을 되살릴 수 없습니다.

### Linux 키링에 선택적으로 백업

리눅스의 잠금 해제된 Secret Service 키링을 사용할 수 있을 때만, 전용 브라우저의 지원 서비스 쿠키를
키링의 비밀 항목에 백업할 수 있습니다. 비밀번호를 입력받거나 저장하는 기능은 아닙니다.

```bash
uv sync --locked --extra vault
MUSE_KR_SESSION_VAULT=1 uv run --locked --extra vault muse-kr vault-status
```

`ready`면 키링을 사용할 수 있습니다. 백업이 필요할 때만 같은 환경 변수로 명령을 실행합니다.
`disabled`, `locked`, `unavailable` 또는 외부 브라우저(`external`) 상태에서는 별도 백업이나 복원이
없고 평문 파일도 만들지 않습니다. 잠긴 키링을 강제로 열거나 새 키링을 만들지 않습니다.
복원은 같은 전용 프로필에서 최근 24시간 이내 생성된 백업에만 적용됩니다.

기존 버전의 `state.json`은 읽거나 이전하거나 자동 삭제하지 않습니다. `legacy_plaintext_present`가
`true`라면 그 파일을 공유하지 마세요. 필요 없다면 직접 정리하고, 노출된 적이 있다면 해당 서비스에서
기존 세션도 종료하세요. 키링을 사용해도 브라우저가 자체적으로 관리하는 데이터나 같은 사용자 권한의
프로그램까지 보호되지는 않습니다. 평소 브라우저와 섞어 쓰지 마세요.

### 로그인이 풀리거나 막힐 때

VM은 대개 프록시를 거쳐 인터넷에 나갑니다. 나가는 IP가 데이터센터 것이거나 요청마다 바뀌면 서비스가
로그인을 풀거나 접속을 막습니다. 서비스가 계정을 지키려고 하는 일이라 `muse-kr`은 우회하지 않고,
무슨 일인지만 알려 줍니다.

| 보이는 것 | 뜻 | 할 수 있는 일 |
| --- | --- | --- |
| 쿠팡 "Access Denied" (`reason: blocked`) | 쿠팡 서버가 이 컴퓨터의 IP나 헤드리스 브라우저를 거부함 | `muse-kr doctor`에서 화면(Xvfb)이 있는데도 그러면 IP가 막힌 것. 그 VM에서는 쿠팡을 쓸 수 없음 |
| 카카오 "네트워크 정보가 변경" 안내 (`reason: network_changed`) | 로그인 도중 나가는 IP가 바뀜 | IP가 고정된 환경에서만 됨 |
| 네이버가 얼마 뒤 로그아웃됨 | 키링 백업이 있을 때만 복원 가능. 서비스가 종료한 세션은 복원 불가 | 다시 QR 로그인. IP가 계속 바뀌는 환경에서는 오래가지 않음 |

네이버에는 IP가 바뀌면 접속을 막는 "IP보안" 기능이 있습니다. 제보받은 로그아웃이 그 때문인지는 확인하지 못했습니다.
`muse-kr doctor`는 프록시를 쓰는 환경이면 `network_note`로 이 점을 알려 줍니다.

## 전용 브라우저 관리

```bash
muse-kr browser status
muse-kr logout naver
```

이 포크에서는 로그인 쿠키를 파일이나 출력으로 내보내거나 가져오는 명령을 제거했습니다.
디버깅 연결은 전용 브라우저와 신뢰하는 로컬 도구에만 사용하고 외부에 노출하지 마세요.
`MUSE_KR_CDP_URL`로 외부 브라우저를 사용하면 키링 백업과 복원이 꺼집니다.

## 사이트 추가

`~/.config/muse-korea/services.json`에 적어 두면 `muse-kr login <name>`으로 씁니다.

```json
[
  {
    "name": "srt",
    "label": "SRT",
    "login_url": "https://etk.srail.kr/cmc/01/selectLoginForm.do",
    "steps": ["QR 로그인"],
    "check_url": "https://etk.srail.kr/hpg/hra/02/selectReservationList.do",
    "login_re": "selectLoginForm",
    "domains": ["srail.kr"]
  }
]
```

| 값 | 뜻 |
| --- | --- |
| `steps` | QR 화면까지 차례로 누를 버튼·링크의 글자 |
| `check_url` | 로그인해야 보이는 페이지 |
| `login_re` | 로그인 화면 주소 패턴. `check_url`이 여기로 튕기면 로그아웃 상태 |
| `domains` | 저장하고 내보낼 쿠키의 도메인 |
| `refresh` | QR이 만료됐을 때 차례로 누를 글자 (선택) |
| `in_text`, `out_selector`, `ready_text` | 선택 값. [services.py](src/muse_korea/services.py) 참고 |

위 SRT 값은 형식을 보여 주는 예시입니다. 실제 사이트에 맞게 고쳐 써야 합니다.

## 명령 요약

| 명령 | 하는 일 |
| --- | --- |
| `muse-kr services` | 지원 서비스 목록 |
| `muse-kr login <서비스>` | QR 로그인 (`--detach`, `--url`, `--timeout`, `--out`, `--force`) |
| `muse-kr wait <서비스>` | `--detach`로 시작한 로그인의 다음 변화 대기 |
| `muse-kr status [서비스…]` | 로그인 상태 (`--offline`은 마지막 기록만) |
| `muse-kr keepalive` | 세션 연장 (`--loop`, `--install`, `--uninstall`, `--interval`) |
| `muse-kr vault-status` | 브라우저를 열지 않고 키링·이전 평문 파일 상태 확인 |
| `muse-kr logout <서비스>` | 이 브라우저의 로그인 정보 삭제 |
| `muse-kr browser start\|stop\|status` | 전용 브라우저 관리 |
| `muse-kr setup`, `doctor`, `skill` | 브라우저·스킬 설치, 환경 점검, 스킬 갱신 |

터미널이 아닌 곳에서 실행하면 JSON으로 출력합니다. 터미널에서도 `--json`을 붙이면 JSON이 나옵니다.

## 검증 상태

아래는 원본 프로젝트가 2026-12-11까지 보고한 검증 범위입니다. 이 포크의 키링 변경은 실제 서비스 로그인 대신 테스트용 데이터로만 검증합니다.

| 항목 | 상태 |
| --- | --- |
| 7개 서비스에서 QR 화면 진입, QR 추출, 숫자·남은 시간 읽기 | 실제 사이트에서 확인 |
| QR 만료 후 자동 재발급 | 정부24, 당근에서 확인 |
| 로그아웃 상태 판정 (`muse-kr status`) | 실제 사이트에서 확인 |
| 스캔 후 로그인 완료 감지, 세션 유지 기간 | 실제 계정으로는 아직 확인 못 함 |
| 포크의 키링 백업과 복원 | Linux Secret Service에서 시험용 쿠키로만 확인. 외부 브라우저는 복원하지 않음 |
| 접속 거부 알림 (`reason: blocked`) | 403을 돌려주는 시험 서버로 확인. 실제로 막힌 VM에서는 확인 못 함 |
| 카카오 네트워크 변경 알림 (`reason: network_changed`) | 제보받은 문구로 만든 것. 실제 화면은 보지 못함 |
| QR 안의 주소를 링크로 꺼내기 | 네이버·카카오·쿠팡·정부24·당근에서 `https` 주소인 것을 확인 |
| 같은 휴대폰에서 그 링크를 눌러 로그인 | 아직 확인 못 함. 서비스에 따라 앱이 아니라 브라우저로 열릴 수 있음 |
| Linux 컨테이너 (Debian arm64, 화면 없음, 일반 사용자, 영어 로캘) | 네이버·카카오·쿠팡·정부24·당근 QR이 나오는 것을 확인 |
| Windows 실행 | 아직 돌려 보지 못함 |
| Muse, ChatGPT Dots, GrokBot의 VM 안에서 실행 | 직접 돌려 보지 못함. Muse에서 브라우저가 뜨지 않는다는 제보를 받아 컨테이너에서 재현되는 원인 셋을 고쳤음. 그 뒤 네이버 로그인은 됐다가 풀렸고, 카카오와 쿠팡은 VM의 네트워크 때문에 막힌다는 제보가 있음 |

네이버와 쿠팡은 헤드리스 브라우저를 막습니다. 그래서 화면이 있는 일반 Chrome을 씁니다.
화면이 없는 Linux에서는 가상 화면(Xvfb)을 띄웁니다. `muse-kr doctor`는 브라우저를 실제로 한 번 띄워 보고,
안 뜨면 이유를 `problems`에 적습니다.

VM에서 걸리던 세 가지는 이렇게 처리합니다.

- 권한이 제한된 컨테이너에서는 Chromium 샌드박스가 동작하지 않아 브라우저가 바로 꺼집니다. 그 오류일 때만
  `--no-sandbox`로 다시 띄우고 그 사실을 알립니다. 막으려면 `MUSE_KR_NO_SANDBOX=0`을 지정하세요.
- VM에 프록시 환경변수가 있어도 내 컴퓨터의 디버깅 포트는 프록시를 거치지 않고 봅니다.
- VM이 영어로 맞춰져 있어도 브라우저 언어를 한국어로 띄웁니다. 영어 화면이 오면 QR 버튼을 찾지 못합니다.

사이트 화면이 바뀌면 QR 진입이 깨지기도 합니다. 그럴 때는
[이슈](https://github.com/oswarld/muse-korea/issues)로 알려 주세요.

## 보안과 주의

- 로그인은 본인이 본인 계정에 QR로 직접 합니다. 이 도구는 비밀번호·주민등록번호·인증번호를 받지 않습니다.
- 브라우저 위장(지문·User-Agent 변조)이나 캡차 우회는 하지 않습니다. 막히면 막혔다고 알려 줍니다.
- 전용 브라우저 프로필과 QR 자료는 비공개로 두세요. 쿠키를 별도 파일에 저장하지 않습니다.
  기존 버전이 만든 평문 파일은 자동 이전하지 않습니다.
- 디버깅 포트는 `127.0.0.1`에만 열립니다. 그래도 같은 컴퓨터의 다른 프로그램은 이 브라우저를 조작할 수 있습니다.
- 에이전트는 [지켜야 할 열 가지](AGENTS.md#지켜야-할-열-가지)를 따릅니다. 되돌릴 수 없는 일은 먼저 승인받고,
  시킨 일에 필요한 것만 보고, 막히면 멈추고 알립니다. 설치하면 같은 내용이 스킬에도 들어갑니다.
- 자동화된 접근을 약관으로 제한하는 서비스가 있습니다. 본인 계정으로 개인 용도에만 쓰세요.
  결제·예매·민원 제출은 에이전트에게 맡기더라도 직접 확인하세요.

## Claude Code, Codex CLI

선택 구성입니다. `MUSE_KOREA_COMPONENTS=kr,claude,codex`로 설치했을 때만 들어 있습니다
([내 컴퓨터에 직접 설치](#내-컴퓨터에-직접-설치)).

```bash
claude     # Claude Code. 처음 실행할 때 Anthropic 계정으로 로그인
codex      # Codex CLI. 처음 실행할 때 ChatGPT 계정으로 로그인
```

둘 다 계정이 있어야 쓸 수 있습니다. 설치만 해 두고 로그인은 본인이 직접 합니다.
에이전트 스킬이 `~/.agents/skills/muse-korea`에 설치되므로, 이 폴더를 읽는 에이전트는
`muse-kr` 사용법을 바로 알 수 있습니다. 사용법은 [Claude Code 문서](https://code.claude.com/docs)와
[Codex 문서](https://developers.openai.com/codex)에 있습니다.

## 개발

```bash
git clone https://github.com/oswarld/muse-korea && cd muse-korea
uv sync
uv run pytest -q                           # 네트워크 없이 도는 단위 테스트
uv run muse-kr login kakao --timeout 15    # 실제 사이트에서 QR이 잡히는지만 확인
uv run python scripts/make_intro_gif.py    # 맨 위 GIF 다시 만들기
```

사이트별 설정은 [services.py](src/muse_korea/services.py) 한 곳에 모아 두었습니다.
기여할 때 지킬 점은 [AGENTS.md](AGENTS.md)에 있습니다.

## 라이선스

이 저장소의 코드와 문서는 [Apache License 2.0](LICENSE)을 따릅니다.

- Claude Code와 Codex CLI는 이 저장소에 들어 있지 않습니다. 고른 경우에만 설치 스크립트가
  공식 배포처에서 받아 오고, 각 도구의 라이선스와 약관이 따로 적용됩니다.
- 맨 위 그림의 캐릭터 졸리는 Muse의 캐릭터이고 이 라이선스의 대상이 아닙니다.
- 의존 라이브러리, 상표, 서비스 약관은 [NOTICE.md](NOTICE.md)에 정리했습니다.
- 소프트웨어는 보증 없이 제공됩니다. 사용에 따른 책임은 사용자에게 있습니다.
