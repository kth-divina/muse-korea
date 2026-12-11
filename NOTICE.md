# 출처와 라이선스

muse-korea
Copyright 2026 oswarld

## 이 저장소

`muse-kr` 소스, 설치 스크립트, 에이전트 스킬, 문서는 Apache License 2.0을 따릅니다 ([LICENSE](LICENSE)).
다른 프로젝트의 코드를 복사해 넣은 부분은 없습니다.

## 설치 스크립트가 받아 오는 도구

`install.sh`는 아래 도구를 만든 회사의 공식 설치 스크립트를 그대로 실행합니다.
uv는 없을 때 항상 받고, Claude Code와 Codex CLI는 구성에 넣은 경우에만 받습니다.
이 저장소에는 그 코드가 없고, 고쳐서 다시 배포하지도 않습니다. 각 도구에는 그 도구의
라이선스와 약관이 적용되며 이 저장소의 라이선스와는 상관이 없습니다.

| 도구 | 만든 곳 | 라이선스 | 받는 곳 | 구성 이름 |
| --- | --- | --- | --- | --- |
| [Claude Code](https://github.com/anthropics/claude-code) | Anthropic | 오픈소스 아님. Anthropic 약관을 따름 | https://claude.ai/install.sh | `claude` |
| [Codex CLI](https://github.com/openai/codex) | OpenAI | Apache-2.0 | https://chatgpt.com/codex/install.sh | `codex` |
| [uv](https://github.com/astral-sh/uv) | Astral | Apache-2.0 또는 MIT | https://astral.sh/uv/install.sh | (없을 때 항상) |

기본 구성은 `kr`이라 Claude Code와 Codex CLI는 설치하지 않습니다. 함께 받으려면 구성에 넣으세요.
두 도구를 쓰려면 각 서비스의 계정이 필요합니다.

```bash
curl -fsSL https://raw.githubusercontent.com/kth-divina/muse-korea/main/install.sh | MUSE_KOREA_COMPONENTS=kr,claude,codex bash
```

## muse-kr이 쓰는 라이브러리

설치할 때 PyPI에서 내려받습니다. 이 저장소에는 들어 있지 않습니다.

| 라이브러리 | 라이선스 | 용도 |
| --- | --- | --- |
| [Playwright for Python](https://github.com/microsoft/playwright-python) | Apache-2.0 | 브라우저 연결 |
| [Pillow](https://github.com/python-pillow/Pillow) | MIT-CMU | 화면 캡처 자르기 |
| [zxing-cpp](https://github.com/zxing-cpp/zxing-cpp) | Apache-2.0 | QR 인식 |
| [qrcode](https://github.com/lincolnloop/python-qrcode) | BSD | 터미널에 QR 그리기 |

시스템에 Chrome 계열 브라우저가 없으면 `muse-kr setup`이 Playwright를 통해 Chromium을
내려받습니다. Chromium은 BSD 계열 라이선스와 여러 서드파티 라이선스를 따릅니다.

## 상표와 관계

muse-korea는 개인이 만든 비공식 도구입니다.
Muse, 네이버, 카카오, 쿠팡, 정부24, 코레일, 캐치테이블, 당근, Anthropic, OpenAI, xAI 어느 곳과도
제휴하지 않았고 후원이나 승인을 받지도 않았습니다. 각 이름과 상표는 그 소유자의 것이고,
이 문서에서는 어떤 서비스에 쓰는 도구인지 알리려고만 적었습니다.

## 그림

`docs/intro.gif`는 `scripts/make_intro_gif.py`로 그렸습니다. 그림 속 캐릭터 졸리는 Muse의
캐릭터를 본떠 그린 것이고 캐릭터에 대한 권리는 Muse에 있습니다. 이 저장소의 Apache-2.0
라이선스는 졸리 캐릭터에는 적용되지 않습니다. 글자는 [Pretendard](https://github.com/orioncactus/pretendard)
(SIL OFL 1.1)로 그렸습니다.

## 서비스 약관

각 서비스는 자동화된 접근을 약관으로 제한할 수 있습니다. 이 도구는 본인이 본인 계정에
QR로 직접 로그인하는 용도로 만들었고, 차단 우회 기능은 없습니다. 사용에 따른 책임은
사용자에게 있으며, 소프트웨어는 Apache License 2.0에 따라 보증 없이 제공됩니다.
