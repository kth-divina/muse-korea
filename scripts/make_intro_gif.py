"""README 맨 위의 설명 GIF(docs/intro.gif)를 만든다.

    uv run python scripts/make_intro_gif.py            # docs/intro.gif
    uv run python scripts/make_intro_gif.py --frames out/   # 장면별 PNG도 저장

글꼴은 Pretendard(OFL)를 먼저 찾고, 없으면 시스템 한글 글꼴을 쓴다. --font 로 지정할 수 있다.
"""
from __future__ import annotations

import argparse
import math
import random
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

W, H, S = 860, 500, 2  # 논리 크기와 확대 배율(계단 현상 방지)
FPS, SECONDS = 8, 3.0

INK, WHITE = "#2B2D42", "#FFFFFF"
SKY, NIGHT, GRASS, GRASS_NIGHT = "#DDEBFF", "#232B55", "#CDE9C8", "#2F4A4A"
PURPLE, PURPLE_DARK, YELLOW, CORAL = "#6C63FF", "#544BD6", "#FFC93C", "#FF7A59"
GREEN, SCREEN, SKIN, HAIR, GRAY = "#2FBF71", "#BFE3FF", "#FFD9B3", "#5A3E2B", "#C9CEDB"
FUR, FUR_DARK, FACE, CHEEK = "#EADCC2", "#CDB893", "#FCEBCF", "#F3B2A8"

FONT_CANDIDATES = [
    "~/Library/Fonts/Pretendard-Bold.otf",
    "/Library/Fonts/Pretendard-Bold.otf",
    "/usr/share/fonts/truetype/pretendard/Pretendard-Bold.otf",
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc",
    "/usr/share/fonts/truetype/nanum/NanumGothicBold.ttf",
    "/System/Library/Fonts/AppleSDGothicNeo.ttc",
]


def clamp(v, lo=0.0, hi=1.0):
    return max(lo, min(hi, v))


def seg(t, a, b):
    """t가 a~b 구간을 지나는 동안 0→1 로 부드럽게 변한다."""
    x = clamp((t - a) / (b - a))
    return x * x * (3 - 2 * x)


def lerp(a, b, t):
    return a + (b - a) * t


class Pen:
    def __init__(self, image, font_path):
        self.d = ImageDraw.Draw(image)
        self.font_path = font_path
        self.fonts = {}

    def font(self, size):
        if size not in self.fonts:
            self.fonts[size] = ImageFont.truetype(self.font_path, int(size * S))
        return self.fonts[size]

    def rr(self, x, y, w, h, r, fill, outline=None, width=0):
        self.d.rounded_rectangle([x * S, y * S, (x + w) * S, (y + h) * S], r * S, fill=fill, outline=outline, width=int(width * S))

    def circle(self, cx, cy, r, fill, outline=None, width=0):
        self.d.ellipse([(cx - r) * S, (cy - r) * S, (cx + r) * S, (cy + r) * S], fill=fill, outline=outline, width=int(width * S))

    def line(self, points, fill, width):
        self.d.line([(x * S, y * S) for x, y in points], fill=fill, width=int(width * S), joint="curve")

    def text(self, x, y, value, size, fill, anchor="mm"):
        self.d.text((x * S, y * S), value, font=self.font(size), fill=fill, anchor=anchor)

    def check(self, cx, cy, r, color=GREEN):
        self.circle(cx, cy, r, color)
        self.line([(cx - r * 0.45, cy), (cx - r * 0.1, cy + r * 0.38), (cx + r * 0.5, cy - r * 0.35)], WHITE, r * 0.26)


# ---------------------------------------------------------------- 그림 부품

def backdrop(pen, night=False):
    pen.rr(0, 0, W, H, 0, NIGHT if night else SKY)
    pen.rr(-20, 318, W + 40, 120, 0, GRASS_NIGHT if night else GRASS)


def caption(pen, lines, index, total):
    pen.rr(28, 384, W - 56, 100, 24, WHITE)
    pen.text(W / 2, 418, lines[0], 25, INK)
    pen.text(W / 2, 454, lines[1], 25, PURPLE_DARK)
    for i in range(total):
        pen.circle(W / 2 + (i - (total - 1) / 2) * 18, 13, 5 if i == index else 4, PURPLE if i == index else GRAY)


def cloud(pen, cx, cy, k=1.0, fill=WHITE):
    for dx, dy, r in ((-112, 22, 58), (-42, -26, 82), (52, -8, 70), (122, 26, 54)):
        pen.circle(cx + dx * k, cy + dy * k, r * k, fill)
    pen.rr(cx - 150 * k, cy + 14 * k, 300 * k, 66 * k, 33 * k, fill)


def monitor(pen, cx, cy, w, h, screen=SCREEN):
    pen.rr(cx - 14, cy + h / 2, 28, 16, 3, INK)
    pen.rr(cx - 38, cy + h / 2 + 14, 76, 8, 4, INK)
    pen.rr(cx - w / 2, cy - h / 2, w, h, 10, INK)
    pen.rr(cx - w / 2 + 7, cy - h / 2 + 7, w - 14, h - 14, 5, screen)


def jolly(pen, x, y, k=1.0, blink=False, wave=0.0):
    """뮤즈의 캐릭터 졸리. 복슬복슬한 베이지색 몸에 동그란 얼굴."""
    for dx in (-13, 13):
        pen.rr(x + (dx - 9) * k, y + 14 * k, 18 * k, 18 * k, 8 * k, FUR_DARK)
    for side, lift in ((-1, 0.0), (1, wave)):
        hand = (x + side * 38 * k, y + (14 - 46 * lift) * k)
        pen.line([(x + side * 27 * k, y - 8 * k), hand], FUR_DARK, 14 * k)
        pen.circle(hand[0], hand[1], 7 * k, FUR_DARK)
    for pad, color in ((2, FUR_DARK), (0, FUR)):
        pen.rr(x - (30 + pad) * k, y - (74 + pad) * k, (60 + pad * 2) * k, (98 + pad * 2) * k, (30 + pad) * k, color)
        pen.d.ellipse([(x - (35 + pad) * k) * S, (y - (34 + pad) * k) * S, (x + (35 + pad) * k) * S, (y + (26 + pad) * k) * S], fill=color)
    pen.rr(x - 22 * k, y - 62 * k, 44 * k, 36 * k, 16 * k, FACE)
    for dx in (-15, 15):
        pen.circle(x + dx * k, y - 37 * k, 4.6 * k, CHEEK)
    for dx in (-11, 11):
        if blink:
            pen.line([(x + (dx - 4) * k, y - 45 * k), (x + (dx + 4) * k, y - 45 * k)], INK, 2.2 * k)
        else:
            pen.circle(x + dx * k, y - 45 * k, 3.6 * k, "#1B1B1F")
            pen.circle(x + (dx + 1.1) * k, y - 46.2 * k, 1.1 * k, WHITE)
    pen.d.arc([(x - 6.5 * k) * S, (y - 46 * k) * S, (x + 6.5 * k) * S, (y - 34 * k) * S], 30, 150, fill=INK, width=max(2, int(1.8 * k * S)))


def kid(pen, x, y, arm=0.0, cheer=False, phone=True):
    """arm: 0 이면 휴대폰을 내리고, 1 이면 구름 쪽으로 들어 올린다."""
    for dx in (-11, 5):
        pen.rr(x + dx, y - 6, 8, 22, 4, INK)
    pen.rr(x - 21, y - 50, 42, 48, 13, CORAL)
    hand = (x + lerp(30, 44, arm), y - lerp(26, 78, arm))
    pen.line([(x + 17, y - 38), hand], CORAL, 8)
    left = (x - 34, y - 80) if cheer else (x - 30, y - 22)
    pen.line([(x - 17, y - 38), left], CORAL, 8)
    pen.circle(x, y - 72, 23, SKIN)
    pen.d.pieslice([(x - 24) * S, (y - 97) * S, (x + 24) * S, (y - 49) * S], 180, 360, fill=HAIR)
    for dx in (-8, 8):
        pen.circle(x + dx, y - 70, 2.6, INK)
    pen.d.arc([(x - 8) * S, (y - 70) * S, (x + 8) * S, (y - 58) * S], 20, 160, fill=INK, width=int(2.4 * S))
    if phone:
        pen.rr(hand[0] - 9, hand[1] - 16, 18, 30, 4, INK)
        pen.rr(hand[0] - 6, hand[1] - 12, 12, 21, 2, SCREEN)
    return hand


def fake_qr(pen, cx, cy, size, seed=7):
    """모양만 QR인 그림. 실제로 읽히는 코드가 아니다."""
    n, rng = 13, random.Random(seed)
    cell = size / n
    pen.rr(cx - size / 2 - 5, cy - size / 2 - 5, size + 10, size + 10, 4, WHITE)
    for row in range(n):
        for col in range(n):
            corner = (row < 4 and col < 4) or (row < 4 and col > n - 5) or (row > n - 5 and col < 4)
            if not corner and rng.random() < 0.48:
                pen.rr(cx - size / 2 + col * cell, cy - size / 2 + row * cell, cell + 0.4, cell + 0.4, 0, INK)
    for row, col in ((0, 0), (0, n - 3), (n - 3, 0)):
        x0, y0 = cx - size / 2 + col * cell, cy - size / 2 + row * cell
        pen.rr(x0, y0, cell * 3, cell * 3, 0, INK)
        pen.rr(x0 + cell * 0.6, y0 + cell * 0.6, cell * 1.8, cell * 1.8, 0, WHITE)
        pen.rr(x0 + cell, y0 + cell, cell, cell, 0, INK)


def key(pen, x, y, k=1.0):
    pen.circle(x - 12 * k, y, 10 * k, YELLOW, INK, 2.5 * k)
    pen.circle(x - 12 * k, y, 3.5 * k, WHITE, INK, 2 * k)
    pen.rr(x - 3 * k, y - 3 * k, 26 * k, 6 * k, 2 * k, YELLOW, INK, 2 * k)
    for dx in (12, 19):
        pen.rr(x + dx * k, y + 2 * k, 4 * k, 8 * k, 1, YELLOW, INK, 1.6 * k)


def dashes(pen, a, b, progress, phase, color=PURPLE):
    length = math.dist(a, b)
    step, pos = 16, (phase * 16) % 16
    while pos < length * progress:
        t0, t1 = pos / length, min(pos + 8, length * progress) / length
        pen.line([(lerp(a[0], b[0], t0), lerp(a[1], b[1], t0)), (lerp(a[0], b[0], t1), lerp(a[1], b[1], t1))], color, 4)
        pos += step


# ---------------------------------------------------------------- 장면

def scene_vm(pen, t):
    backdrop(pen)
    bob = math.sin(t * math.tau) * 4
    cx, cy = 590, 176 + bob
    hand = kid(pen, 150, 318, arm=0.25)
    dashes(pen, (hand[0] + 14, hand[1] - 16), (cx - 170, cy + 36), seg(t, 0.1, 0.6), t * 6)
    cloud(pen, cx, cy)
    monitor(pen, cx + 46, cy + 6, 132, 88)
    for i, width in enumerate((70, 92, 54)):
        pen.rr(cx + 46 - 52, cy - 24 + i * 20, width, 9, 4, WHITE)
    jolly(pen, cx - 70, cy + 44, 1.0, blink=0.55 < t < 0.62, wave=seg(t, 0.3, 0.5) * (1 - seg(t, 0.8, 0.95)))
    pop = seg(t, 0.25, 0.45)
    if pop > 0:
        pen.rr(cx - 96 * pop, cy - 136, 192 * pop, 38, 19, YELLOW)
        if pop > 0.85:
            pen.text(cx, cy - 117, "VM = 뮤즈의 컴퓨터", 19, INK)
    return ("뮤즈한테는 구름 위에 자기 컴퓨터가 있어요.", "이걸 VM, 가상 컴퓨터라고 불러요.")


def scene_night(pen, t):
    backdrop(pen, night=True)
    rng = random.Random(3)
    for i in range(22):
        x, y = rng.uniform(20, W - 20), rng.uniform(40, 250)
        pen.circle(x, y, 1.6 + 1.2 * (0.5 + 0.5 * math.sin(t * math.tau * 2 + i)), "#FFF4C2")
    pen.circle(96, 84, 34, "#FFE9A8")
    pen.circle(110, 74, 30, NIGHT)
    # 침대에서 자는 아이
    pen.rr(60, 300, 210, 30, 10, "#8D99C9")
    pen.rr(70, 276, 176, 34, 14, "#B9C4F2")
    pen.rr(64, 268, 54, 26, 12, WHITE)
    pen.circle(100, 268, 21, SKIN)
    pen.d.pieslice([78 * S, 245 * S, 122 * S, 289 * S], 150, 330, fill=HAIR)
    pen.line([(94, 270), (102, 270)], INK, 2.4)
    for i in range(3):
        p = (t * 1.2 + i / 3) % 1
        pen.text(128 + p * 46, 236 - p * 62, "Z", 15 + 10 * p, "#DCE3FF")
    cx, cy = 590, 168
    cloud(pen, cx, cy, fill="#F2F5FF")
    monitor(pen, cx + 46, cy + 6, 132, 88)
    for i in range(3):
        fill = seg((t * 1.4 + i * 0.22) % 1, 0.0, 0.8)
        pen.rr(cx + 46 - 52, cy - 24 + i * 20, 104, 9, 4, WHITE)
        pen.rr(cx + 46 - 52, cy - 24 + i * 20, max(9, 104 * fill), 9, 4, GREEN)
    jolly(pen, cx - 70, cy + 44, 1.0, wave=0.5 + 0.5 * math.sin(t * math.tau * 3))
    return ("내가 쿨쿨 자도 이 컴퓨터는 안 꺼져요.", "그래서 뮤즈가 밤에도 일할 수 있어요.")


def scene_qr(pen, t):
    backdrop(pen)
    cx, cy = 590, 168
    hand = kid(pen, 150, 318, arm=seg(t, 0.0, 0.2))
    cloud(pen, cx, cy)
    opened = seg(t, 0.8, 0.9)
    monitor(pen, cx + 10, cy + 4, 150, 112, GREEN if opened > 0.5 else SCREEN)
    target = (cx + 10, cy + 4)
    if opened > 0.5:
        pen.check(target[0], target[1] - 8, 26, WHITE)
        pen.line([(target[0] - 12, target[1] - 8), (target[0] - 3, target[1] + 2), (target[0] + 13, target[1] - 17)], GREEN, 6)
        pen.text(target[0], target[1] + 32, "열렸어요!", 17, WHITE)
    else:
        fake_qr(pen, target[0], target[1], 78)
    jolly(pen, cx - 108, cy + 48, 0.9, wave=opened)
    start = (hand[0] + 12, hand[1] - 14)
    end = (target[0] - 86, target[1] + 14)
    if 0.18 < t < 0.8:
        dashes(pen, start, end, seg(t, 0.18, 0.42), t * 6)
    flash = seg(t, 0.3, 0.38) * (1 - seg(t, 0.52, 0.6))
    if flash > 0.05:
        pen.rr(hand[0] - 46, hand[1] - 62, 92, 34, 17, YELLOW)
        pen.text(hand[0], hand[1] - 45, "찰칵!", 19, INK)
    travel = seg(t, 0.5, 0.8)
    if 0 < travel < 1:
        key(pen, lerp(start[0], end[0], travel), lerp(start[1], end[1], travel) - 26 * math.sin(travel * math.pi), 1.2)
    return ("사이트에 들어가려면 문을 열어야 해요.", "휴대폰으로 QR을 찰칵 찍으면 문이 열려요.")


def scene_doors(pen, t):
    backdrop(pen)
    kid(pen, 110, 318, cheer=t > 0.62, phone=False)
    cx, cy = 540, 176
    cloud(pen, cx, cy, 1.34)
    names = ["네이버", "카카오", "쿠팡", "정부24", "코레일", "캐치테이블", "당근"]
    cw, ch, gap = 132, 42, 12
    left, top = cx - (cw * 3 + gap * 2) / 2, cy - 72
    for i, name in enumerate(names):
        x, y = left + (i % 3) * (cw + gap), top + (i // 3) * (ch + gap)
        done = seg(t, 0.06 + i * 0.085, 0.14 + i * 0.085)
        pen.rr(x, y, cw, ch, 14, "#F1F4FB", GREEN if done > 0.5 else GRAY, 2.5)
        if done > 0.5:
            pen.check(x + 22, y + ch / 2, 11)
        else:
            pen.circle(x + 22, y + ch / 2, 10, WHITE, GRAY, 2.5)
        pen.text(x + 40, y + ch / 2, name, 17, INK, anchor="lm")
    # 마지막 줄의 남은 두 칸에 안내 문구를 넣는다.
    guard = seg(t, 0.72, 0.84)
    if guard > 0:
        width, mid = cw * 2 + gap, left + cw + gap + (cw * 2 + gap) / 2
        y = top + 2 * (ch + gap)
        pen.rr(mid - width / 2 * guard, y, width * guard, ch, ch / 2, INK)
        if guard > 0.85:
            pen.text(mid, y + ch / 2, "muse-kr이 지키는 중", 18, WHITE)
    return ("비밀번호는 아무한테도 안 알려 줬어요.", "열린 문은 muse-kr이 계속 지켜 줘요.")


def errand_icon(pen, kind, x, y):
    if kind == 0:  # 기차
        pen.rr(x - 17, y - 12, 34, 20, 7, PURPLE)
        for dx in (-10, 2):
            pen.rr(x + dx, y - 8, 8, 7, 2, WHITE)
        for dx in (-9, 9):
            pen.circle(x + dx, y + 11, 4, INK)
    elif kind == 1:  # 장바구니
        pen.line([(x - 18, y - 12), (x - 12, y - 12), (x - 7, y + 5), (x + 12, y + 5), (x + 16, y - 6), (x - 10, y - 6)], CORAL, 3.5)
        for dx in (-5, 10):
            pen.circle(x + dx, y + 12, 3.5, INK)
    else:  # 접시
        pen.circle(x, y, 15, WHITE, GREEN, 3.5)
        pen.circle(x, y, 7, GREEN)


def scene_errands(pen, t):
    backdrop(pen)
    kid(pen, 110, 318, cheer=True, phone=False)
    cx, cy = 540, 176
    cloud(pen, cx, cy, 1.34)
    jolly(pen, cx - 130, cy + 40, 1.15, blink=0.4 < t < 0.46, wave=0.5 + 0.5 * math.sin(t * math.tau * 2))
    for i, label in enumerate(["기차표 예매", "장보기", "식당 예약"]):
        slide = seg(t, 0.06 + i * 0.2, 0.22 + i * 0.2)
        if slide <= 0:
            continue
        x, y = cx - 40 + (1 - slide) * 90, cy - 70 + i * 50
        pen.rr(x, y, 226, 42, 14, "#F1F4FB", GRAY, 2.5)
        errand_icon(pen, i, x + 30, y + 21)
        pen.text(x + 58, y + 21, label, 18, INK, anchor="lm")
        if seg(t, 0.26 + i * 0.2, 0.34 + i * 0.2) > 0.5:
            pen.check(x + 200, y + 21, 11)
    return ("이제 뮤즈가 심부름을 다녀와요.", "기차표도 사고 장도 보고 식당도 잡아요.")


SCENES = [scene_vm, scene_night, scene_qr, scene_doors, scene_errands]


def render(index, t, font_path):
    image = Image.new("RGB", (W * S, H * S), SKY)
    pen = Pen(image, font_path)
    lines = SCENES[index](pen, t)
    caption(pen, lines, index, len(SCENES))
    return image.resize((W, H), Image.LANCZOS)


def find_font(explicit):
    for candidate in ([explicit] if explicit else FONT_CANDIDATES):
        path = Path(candidate).expanduser()
        if path.is_file():
            return str(path)
    raise SystemExit("한글 글꼴을 찾지 못했습니다. --font 로 글꼴 파일을 지정하세요.")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("-o", "--output", default=str(Path(__file__).resolve().parents[1] / "docs" / "intro.gif"))
    parser.add_argument("--font")
    parser.add_argument("--frames", help="장면별 대표 프레임을 PNG로 저장할 폴더")
    args = parser.parse_args()
    font_path = find_font(args.font)

    count = int(FPS * SECONDS)
    frames = [render(i, n / count, font_path) for i in range(len(SCENES)) for n in range(count)]

    # 모든 프레임이 같은 팔레트를 쓰게 해서 깜빡임을 없앤다.
    sample = Image.new("RGB", (W, H * len(SCENES)))
    for i in range(len(SCENES)):
        sample.paste(frames[i * count + int(count * 0.85)], (0, H * i))
    palette = sample.quantize(colors=96, method=Image.Quantize.MEDIANCUT)
    paletted = [frame.quantize(palette=palette, dither=Image.Dither.NONE) for frame in frames]

    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    paletted[0].save(output, save_all=True, append_images=paletted[1:], duration=int(1000 / FPS), loop=0, optimize=True)
    print(f"{output} ({output.stat().st_size / 1024:.0f} KB, {len(frames)}장, {font_path})")

    if args.frames:
        folder = Path(args.frames)
        folder.mkdir(parents=True, exist_ok=True)
        for i in range(len(SCENES)):
            for label, at in (("a", 0.4), ("b", 0.92)):
                render(i, at, font_path).save(folder / f"scene{i + 1}{label}.png")


if __name__ == "__main__":
    main()
