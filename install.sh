#!/usr/bin/env bash
# muse-korea 설치 스크립트 (macOS, Linux, WSL)
#   kr     : muse-kr     - 한국 서비스 QR 로그인, 로그인 세션 유지 (이 저장소). 기본으로 이것만 설치한다.
#   claude : Claude Code - Anthropic 공식 설치 스크립트 (https://claude.ai/install.sh). 고른 경우에만.
#   codex  : Codex CLI   - OpenAI 공식 설치 스크립트 (https://chatgpt.com/codex/install.sh). 고른 경우에만.
#
# 함께 설치:  MUSE_KOREA_COMPONENTS=kr,claude,codex bash install.sh
# 다시 실행하면 muse-kr 은 최신으로 올리고, 이미 있는 Claude Code·Codex CLI 는 건드리지 않는다.
set -euo pipefail

REPO="${MUSE_KOREA_REPO:-kth-divina/muse-korea}"
REF="${MUSE_KOREA_REF:-main}"
COMPONENTS="${MUSE_KOREA_COMPONENTS:-kr}"

say() { printf '%s\n' "$*"; }
fail() { say "설치 실패: $*" >&2; exit 1; }
want() { case ",$COMPONENTS," in *",$1,"*) return 0 ;; *) return 1 ;; esac; }

# ---- uv ---------------------------------------------------------------------
export PATH="$HOME/.local/bin:$HOME/.cargo/bin:$PATH"
if ! command -v uv >/dev/null 2>&1; then
  command -v curl >/dev/null 2>&1 || fail "curl이 필요합니다"
  say "uv: 설치 중..."
  curl -LsSf https://astral.sh/uv/install.sh | sh >/dev/null 2>&1 || fail "uv 설치"
fi
command -v uv >/dev/null 2>&1 || fail "uv를 PATH에서 찾지 못했습니다. 새 터미널에서 다시 실행하세요"
say "uv: $(uv --version)"
BIN_DIR="$(uv tool dir --bin 2>/dev/null || echo "$HOME/.local/bin")"

# ---- muse-kr ----------------------------------------------------------------
if want kr; then
  SELF="${BASH_SOURCE[0]:-}"
  HERE=""
  [ -n "$SELF" ] && [ -f "$SELF" ] && HERE="$(cd "$(dirname "$SELF")" && pwd)"
  if [ -n "$HERE" ] && grep -q '^name = "muse-korea"' "$HERE/pyproject.toml" 2>/dev/null; then
    SOURCE="$HERE"                                   # 받아 둔 저장소에서 실행한 경우
  else
    # 저장소가 SHA-256 형식이라 uv의 git+https 설치가 되지 않는다. 압축 파일로 받는다 (git 불필요).
    SOURCE="https://github.com/$REPO/archive/refs/heads/$REF.tar.gz"
  fi
  uv tool install --force --python 3.12 "$SOURCE" >/dev/null 2>&1 \
    || uv tool install --force "$SOURCE" || fail "muse-kr 설치 ($SOURCE)"
  MUSE_KR="$BIN_DIR/muse-kr"
  [ -x "$MUSE_KR" ] || MUSE_KR="$(command -v muse-kr)" || fail "muse-kr 실행 파일을 찾지 못했습니다"
  say "muse-kr: $("$MUSE_KR" --version) ($MUSE_KR)"

  # 리눅스(VM): 가상 화면과 한글 글꼴. 네이버·쿠팡은 헤드리스 브라우저를 막고,
  # 글꼴이 없으면 화면 캡처의 한글이 깨진다.
  if [ "$(uname -s)" = "Linux" ] && [ "${MUSE_KOREA_NO_SYSTEM:-}" != 1 ] && command -v apt-get >/dev/null 2>&1; then
    SUDO=""
    if [ "$(id -u)" != 0 ]; then
      if command -v sudo >/dev/null 2>&1 && sudo -n true 2>/dev/null; then SUDO="sudo"; else SUDO="none"; fi
    fi
    PKGS=""
    command -v Xvfb >/dev/null 2>&1 || PKGS="$PKGS xvfb"
    # Playwright 드라이버(node)는 arm64 리눅스에서 libatomic 이 없으면 실행되지 않는다.
    { ldconfig -p 2>/dev/null | grep -q 'libatomic\.so\.1'; } || PKGS="$PKGS libatomic1"
    { command -v fc-list >/dev/null 2>&1 && [ -n "$(fc-list :lang=ko 2>/dev/null)" ]; } || PKGS="$PKGS fonts-noto-cjk fontconfig"
    if [ -n "$PKGS" ]; then
      if [ "$SUDO" = "none" ]; then
        say "system: 관리자 권한이 없어 건너뜀. 직접 실행: sudo apt-get install -y$PKGS"
      else
        say "system: 설치 중 ->$PKGS"
        # shellcheck disable=SC2086
        { $SUDO apt-get update -qq && DEBIAN_FRONTEND=noninteractive $SUDO apt-get install -y -qq $PKGS; } >/dev/null 2>&1 \
          || say "system: 설치 실패. 직접 실행: apt-get install -y$PKGS"
      fi
    fi
  fi

  "$MUSE_KR" setup || fail "muse-kr setup"
fi

# ---- Claude Code, Codex CLI ---------------------------------------------------
# MUSE_KOREA_COMPONENTS 에 넣은 경우에만 설치한다.
# 각 회사의 공식 설치 스크립트를 그대로 실행한다. 두 도구의 코드는 이 저장소에 없다.
install_cli() {  # 표시 이름, 명령 이름, 설치 스크립트 주소, 실행할 셸
  local label="$1" bin="$2" url="$3" shell="$4" found
  if found="$(command -v "$bin" 2>/dev/null)"; then
    say "$label: 이미 설치됨 ($found)"
    return 0
  fi
  say "$label: 설치 중..."
  if command -v curl >/dev/null 2>&1 && curl -fsSL "$url" | "$shell" >/dev/null 2>&1 \
    && { found="$(command -v "$bin" 2>/dev/null)" || { [ -x "$HOME/.local/bin/$bin" ] && found="$HOME/.local/bin/$bin"; }; }; then
    say "$label: 설치됨 ($found)"
  else
    say "$label: 설치 실패 (건너뜀). 직접 실행: curl -fsSL $url | $shell"
  fi
}
if want claude; then install_cli "Claude Code" claude https://claude.ai/install.sh bash; fi
if want codex; then install_cli "Codex CLI" codex https://chatgpt.com/codex/install.sh sh; fi

case ":$PATH:" in
  *":$BIN_DIR:"*) ;;
  *) uv tool update-shell >/dev/null 2>&1 || true ;;
esac

say ""
say "설치 완료. 새 터미널을 열거나 PATH에 $BIN_DIR 를 추가하세요."
if want kr; then
  say "  muse-kr login naver      # 네이버 QR 로그인 (kakao, coupang, gov24, korail, catchtable, daangn)"
  say "  muse-kr status           # 로그인 상태"
  say "  muse-kr keepalive --install   # 세션 유지 예약"
fi
if want claude; then say "  claude                   # Claude Code (처음 실행할 때 로그인)"; fi
if want codex; then say "  codex                    # Codex CLI (처음 실행할 때 로그인)"; fi
