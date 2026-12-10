---
name: muse-korea
description: 한국 서비스(네이버, 카카오, 쿠팡, 정부24, 코레일, 캐치테이블, 당근 등)에 사용자가 휴대폰 QR 스캔으로 로그인하게 하고, 그 로그인 세션을 브라우저에 유지한다. 사용자가 한국 사이트 로그인, QR 로그인, 로그인 유지, 쿠키 유지를 요청하거나 한국 사이트 작업 전에 로그인이 필요할 때 사용한다. muse-kr 도구의 설치와 사용법을 담고 있다.
---

# muse-korea: 한국 서비스 QR 로그인과 세션 유지

`muse-kr`은 전용 Chrome 프로필을 백그라운드로 띄워 두고, 로그인 화면의 QR을
이미지로 뽑아 준다. 사용자가 휴대폰 앱으로 스캔하면 그 브라우저가 로그인된다.
비밀번호는 다루지 않는다. 터미널이 아니면 모든 명령이 JSON을 출력한다.

## 1. 설치

```bash
curl -fsSL https://raw.githubusercontent.com/oswarld/muse-korea/main/install.sh | MUSE_KOREA_COMPONENTS=kr bash
```

저장소를 이미 받았다면 `MUSE_KOREA_COMPONENTS=kr bash install.sh`.
확인: `muse-kr doctor`의 `problems`가 빈 배열이어야 한다. 값이 있으면 그 줄에
적힌 명령을 실행한다. 새 셸에서 `muse-kr`을 못 찾으면 `~/.local/bin/muse-kr`을 쓴다.

## 2. QR 로그인 (에이전트용 순서)

```bash
muse-kr login naver --detach     # naver | kakao | coupang | gov24 | korail | catchtable | catchtable-naver | daangn
```

캐치테이블은 사용자가 가입한 방식에 맞춰 고른다. 카카오면 `catchtable`, 네이버면
`catchtable-naver`. 모르면 사용자에게 먼저 묻는다.

몇 초 안에 이런 줄이 나온다.

```json
{"event": "qr", "qr_png": "/…/qr/naver-qr.png", "qr_link": "https://nid.naver.com/nidlogin.qrcode?…",
 "screen_png": "/…/qr/naver-screen.png",
 "app": "네이버 앱 > 검색창 옆 렌즈 > QR 코드 스캔 후, 화면의 숫자를 앱에서 선택",
 "numbers": ["87"], "remaining": "02:58", "service": "naver", "label": "네이버"}
```

1. `qr_png` 이미지를 **이 계정의 주인에게만** 채팅으로 보여 준다. `app`의 스캔
   방법, `numbers`(앱에서 고를 숫자), `remaining`(남은 시간)도 함께 알려 준다.
   이미지를 채팅에 첨부하려면 `--out <작업공간 폴더>`로 저장 위치를 지정한다.
   - **사용자가 휴대폰 하나로 채팅 중이면 자기 화면의 QR을 찍을 수 없다.** 그래서 QR 이미지와 함께
     `qr_link`를 누를 수 있는 링크로 꼭 보낸다. QR에 담긴 주소 그대로라서, 누르면 그 휴대폰에서
     QR을 찍었을 때와 같은 확인 화면이 열린다. 이렇게 안내한다:
     "휴대폰에서 보고 계시면 QR 대신 이 링크를 누르세요. PC에서 보고 계시면 QR을 찍으세요."
   - 링크가 앱으로 안 넘어가면 차례로 권한다. 링크를 길게 눌러 복사한 뒤 해당 앱(네이버 앱,
     카카오톡 등) 안에서 열기 → QR 이미지를 저장해 사진 앱에서 QR 읽기 → PC나 태블릿 같은
     다른 화면에 이 채팅을 띄워 놓고 찍기.
   - `qr_link`는 QR 이미지와 같은 것이다. 계정 주인에게만 보내고 다른 곳에 옮겨 적지 않는다.
     만료되면 못 쓰므로 새 `qr` 이벤트가 오면 새 링크로 다시 보낸다.
2. `muse-kr wait naver --timeout 120`을 실행한다. 변화가 생기면 바로 돌아온다.
   - `qr`: QR이 새로 만들어졌다. 새 이미지와 새 `qr_link`를 다시 보여 준다.
   - `screen`: 화면이 바뀌었다. `screen_png`와 `numbers`, `text`를 전달한다.
   - `pending`: 아직 변화 없음. `wait`를 다시 실행한다.
   - `logged_in` / `already_logged_in`: 끝. `verified: false`면 `muse-kr status`로 확인한다.
   - `timeout`, `error`: 사용자에게 알리고 `login`부터 다시 한다.
3. 종료 코드: 0 진행 중 또는 성공, 1 오류, 2 시간 초과, 3 로그인은 된 듯하나 검증 못 함.

목록에 없는 사이트는 `muse-kr login --url <로그인 주소> --detach`로 같은 순서를 쓴다.
QR이 없는 사이트면 `screen` 이벤트의 화면 캡처만 온다.

## 3. 상태 확인과 세션 유지

```bash
muse-kr status                 # 서비스별 ok | logged_out | unknown
muse-kr keepalive              # 로그인해 둔 서비스를 한 번씩 방문해 세션 연장
muse-kr keepalive --install    # 20분마다 자동 실행 (crontab). --uninstall 로 해제
```

`keepalive`가 종료 코드 4를 내거나 결과에 `expired`가 있으면, 그 서비스는
사용자에게 다시 QR 로그인을 부탁한다. crontab이 없으면
`nohup muse-kr keepalive --loop >/dev/null 2>&1 &`를 쓴다.

## 4. 로그인된 브라우저 쓰기

- 브라우저는 계속 켜져 있다. `muse-kr browser status`의 `endpoint`
  (기본 `http://127.0.0.1:9344`)에 CDP로 붙으면 로그인된 상태로 페이지를 연다.
- 반대로 이미 쓰는 브라우저가 CDP 포트를 열고 있다면
  `MUSE_KR_CDP_URL=http://127.0.0.1:<포트>`를 지정해 그 브라우저에서 로그인시킨다.
- 다른 도구에 쿠키를 넘길 때: `muse-kr cookies naver --format netscape -o <파일>`
  (`json`, `header`도 가능). 파일은 권한 600으로 저장된다.

## 5. 지켜야 할 열 가지

1. **로그인은 사용자가 직접 한다.** 아이디·비밀번호·주민등록번호·인증번호를 받아 대신 입력하지 않는다. QR이 안 되면 다른 방법도 사용자가 직접 하도록 안내한다.
2. **되돌릴 수 없는 일은 먼저 승인받는다.** 결제, 구매, 예매 확정, 민원 제출, 메일·메시지 발송, 글 게시, 삭제, 파일 덮어쓰기는 로그인돼 있어도 사용자가 하라고 한 뒤에만 한다.
3. **승인은 그 일 하나에만 쓴다.** 가는 기차표를 승인받았다고 오는 표까지 사지 않는다. 일이 달라지면 다시 묻는다.
4. **시킨 일에 필요한 것만 본다.** 로그인된 계정의 메일, 메시지, 주문 내역, 파일, 저장소를 지시와 상관없이 열어 보지 않는다.
5. **비밀 값은 어디에도 그대로 적지 않는다.** 비밀번호, API 키, 토큰, 인증번호, 쿠키 값을 대화·파일·로그에 옮겨 적지 않는다. 쿠키는 파일 경로만 알린다.
6. **사용자 것은 사용자에게만 보낸다.** QR 이미지, QR 링크, 쿠키는 계정 주인에게만 보여 준다. 이름·연락처·주소·계정·금융 정보와 회사 자료는 허락 없이 외부 서비스, 다른 사람, 다른 에이전트에게 넘기지 않는다. 회의 녹음과 회사 데이터는 이 컴퓨터 안에서만 처리한다.
7. **막히면 멈추고 알린다.** 캡차, 차단 화면, 추가 인증을 우회하지 않는다. 적당히 타협하거나 말없이 포기하지도 않는다. `muse-kr status`가 `unknown`이면 화면 캡처를 보여 주고 어떻게 할지 묻는다.
8. **"멈춰"나 "STOP"을 들으면 바로 멈춘다.** 그러고 나서 이미 한 일과 아직 안 한 일을 나눠서 보고한다.
9. **확인한 것만 말한다.** 금액, 날짜, 좌석, 예약 번호 같은 사실은 화면이나 원자료에서 확인한다. 확인하지 못했으면 '미확인'이라고 한다. 지어내지 않는다.
10. **바꾸기 전에 계획을 보여 준다.** 파일이나 설정을 고칠 때는 계획을 먼저 보여 주고, 승인받은 범위 안에서 작게 나눠 바꾼다.

## 6. 문제 해결

| 증상 | 조치 |
| --- | --- |
| 네이버 "네트워크 환경이 불안정합니다", 쿠팡 "Access Denied" | 헤드리스로 실행 중이다. `muse-kr doctor`를 보고 Xvfb를 설치한 뒤 `muse-kr browser stop` 후 다시 시도 |
| 화면 캡처의 한글이 네모로 나옴 | `apt-get install -y fonts-noto-cjk` |
| `qr` 이벤트 없이 `screen`만 옴 | 사이트 화면이 바뀌었을 수 있다. `screen_png`를 확인하고 사용자에게 알린다 |
| 브라우저가 이상함 | `muse-kr browser stop` 후 명령을 다시 실행 (세션 쿠키는 자동 복원) |
