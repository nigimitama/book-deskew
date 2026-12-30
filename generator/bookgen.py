"""書籍風ページの合成と、スキャン風の劣化・傾き付与。

使い方:
    python bookgen.py --out DIR --n 1200 --seed 0 [--workers 4]

出力:
    DIR/images/{id}.jpg   傾けた「スキャン画像」
    DIR/labels.jsonl      1行1ページ。angle(度, 反時計回りが正。補正は -angle 回転)ほか生成パラメータ

角度の定義: 画像上で内容が反時計回りに angle 度回っている。推定器は同じ符号の値を返す。

フォント: Noto Serif/Sans CJK JP, IPA明朝/ゴシック, Liberation, DejaVu(いずれもOFLなど自由なライセンス)。
本文: GNOME ヘルプ日本語版・Debian Policy 日本語版(apt で入るドキュメント)と fortunes(英語)から抜いた文。
画像: 図・写真はすべて手続き的に描く(外部画像は使わない)。
"""
from __future__ import annotations

import argparse
import json
import math
import os
import random
import re
import sys
from dataclasses import dataclass, field

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

HERE = os.path.dirname(os.path.abspath(__file__))
CORPUS = os.environ.get("BOOKGEN_CORPUS", os.path.join(HERE, "corpus.json"))

# ---------------------------------------------------------------- fonts
FONT_FILES = {
    "serif_jp": ("/usr/share/fonts/opentype/noto/NotoSerifCJK-Regular.ttc", 0),
    "serif_jp_bold": ("/usr/share/fonts/opentype/noto/NotoSerifCJK-Bold.ttc", 0),
    "serif_jp_black": ("/usr/share/fonts/opentype/noto/NotoSerifCJK-Black.ttc", 0),
    "serif_jp_light": ("/usr/share/fonts/opentype/noto/NotoSerifCJK-Light.ttc", 0),
    "sans_jp": ("/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc", 0),
    "sans_jp_bold": ("/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc", 0),
    "ipa_mincho": ("/usr/share/fonts/opentype/ipafont-mincho/ipam.ttf", 0),
    "ipa_gothic": ("/usr/share/fonts/opentype/ipafont-gothic/ipag.ttf", 0),
    "serif_en": ("/usr/share/fonts/truetype/liberation/LiberationSerif-Regular.ttf", 0),
    "serif_en_bold": ("/usr/share/fonts/truetype/liberation/LiberationSerif-Bold.ttf", 0),
    "serif_en_italic": ("/usr/share/fonts/truetype/liberation/LiberationSerif-Italic.ttf", 0),
    "sans_en": ("/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf", 0),
    "sans_en_bold": ("/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf", 0),
    "dejavu_serif": ("/usr/share/fonts/truetype/dejavu/DejaVuSerif.ttf", 0),
    "dejavu_serif_bold": ("/usr/share/fonts/truetype/dejavu/DejaVuSerif-Bold.ttf", 0),
}
_font_cache: dict = {}


def font(name: str, size: int) -> ImageFont.FreeTypeFont:
    key = (name, int(size))
    if key not in _font_cache:
        path, idx = FONT_FILES[name]
        _font_cache[key] = ImageFont.truetype(path, max(4, int(size)), index=idx)
    return _font_cache[key]


# ---------------------------------------------------------------- text
_corpus = None


def corpus():
    global _corpus
    if _corpus is None:
        with open(CORPUS, encoding="utf-8") as f:
            _corpus = json.load(f)
    return _corpus


class TextStream:
    """段落を無限に出す。"""

    def __init__(self, lang: str, rng: random.Random):
        self.rng = rng
        self.items = corpus()["ja" if lang.startswith("ja") else "en"]
        self.lang = lang

    def paragraph(self) -> str:
        r = self.rng
        k = r.randint(1, 4)
        parts = [r.choice(self.items) for _ in range(k)]
        if self.lang.startswith("ja"):
            s = "".join(parts)
            if r.random() < 0.25:  # 会話文
                s = "「" + r.choice(self.items)[:r.randint(8, 30)] + "」" + s
            return s
        return " ".join(parts)

    def short(self, n: int) -> str:
        s = self.rng.choice(self.items)
        if self.lang.startswith("ja"):
            s = re.sub(r"[、。「」（）()]", "", s)
            st = self.rng.randint(0, max(0, len(s) - n))
            return s[st:st + n]
        words = s.split()
        st = self.rng.randint(0, max(0, len(words) - n))
        return " ".join(words[st:st + n]).strip(".,;:")


KANJI_NUM = "〇一二三四五六七八九十"


def kanji_number(n: int) -> str:
    if n <= 10:
        return KANJI_NUM[n] if n < 10 else "十"
    if n < 20:
        return "十" + (KANJI_NUM[n - 10] if n > 10 else "")
    t, o = divmod(n, 10)
    return KANJI_NUM[t] + "十" + (KANJI_NUM[o] if o else "")


# ---------------------------------------------------------------- vertical glyph handling
# 縦書きでの扱い: 句読点は右上へ寄せ、括弧・ダッシュ類は90度回す
# (Noto CJK JP は縦書き用の互換文字 U+FE10.. を持たないため、字形を自前で回す)
VSHIFT = set("、。，．,.")
VROT = set("ー―‐－～〜-~=＝→←—「」『』（）()【】〔〕［］｛｝〈〉《》…‥：；:;")
SMALL_KANA = set("ぁぃぅぇぉっゃゅょゎァィゥェォッャュョヮヵヶ")
NO_LINE_START = set("、。，．」』）】〕〉》ーっゃゅょァィゥェォッャュョぁぃぅぇぉ!?！？")


def to_fullwidth(s: str) -> str:
    out = []
    for ch in s:
        o = ord(ch)
        if ch == " ":
            out.append("　")
        elif 0x21 <= o <= 0x7E:
            out.append(chr(o + 0xFEE0))
        else:
            out.append(ch)
    return "".join(out)


def draw_char(img: Image.Image, ch: str, x: float, y: float, fnt, em: float, vertical: bool, fill=0):
    """(x, y) を左上とする em×em のセルに1文字を置く。"""
    d = ImageDraw.Draw(img)
    if vertical and ch in VROT:
        size = int(em * 1.4)
        tile = Image.new("L", (size, size), 0)
        td = ImageDraw.Draw(tile)
        td.text((size / 2, size / 2), ch, font=fnt, fill=255, anchor="mm")
        tile = tile.rotate(-90, resample=Image.BICUBIC)
        ox, oy = int(x + em / 2 - size / 2), int(y + em / 2 - size / 2)
        img.paste(fill, (ox, oy), tile) if isinstance(fill, int) else img.paste(fill, (ox, oy), tile)
        return
    dx = dy = 0.0
    if vertical and ch in SMALL_KANA:
        dx, dy = em * 0.1, -em * 0.12
    if vertical and ch in VSHIFT:
        dx, dy = em * 0.55, -em * 0.55
    d.text((x + em / 2 + dx, y + em / 2 + dy), ch, font=fnt, fill=fill, anchor="mm")


# ---------------------------------------------------------------- procedural figures
def _smooth_field(h, w, rng: np.random.Generator, scale: float):
    small = rng.standard_normal((max(2, int(h / scale)), max(2, int(w / scale)))).astype(np.float32)
    f = cv2.resize(small, (w, h), interpolation=cv2.INTER_CUBIC)
    return (f - f.min()) / (np.ptp(f) + 1e-6)


def make_photo(w: int, h: int, rng: np.random.Generator) -> Image.Image:
    """写真っぽい画像。任意角度の強いエッジ(地平線・建物・棒)を含める。"""
    base = np.zeros((h, w, 3), np.float32)
    for c in range(3):
        base[..., c] = 0.6 * _smooth_field(h, w, rng, rng.uniform(20, 80)) + 0.4 * _smooth_field(h, w, rng, rng.uniform(4, 15))
    base *= rng.uniform(120, 230)
    img = base.clip(0, 255).astype(np.uint8)
    # 傾いた地平線
    if rng.random() < 0.6:
        ang = rng.uniform(-25, 25)
        y0 = rng.uniform(0.3, 0.7) * h
        t = math.tan(math.radians(ang))
        pts = np.array([[0, y0], [w, y0 + t * w], [w, h], [0, h]], np.int32)
        col = tuple(int(v) for v in rng.integers(20, 160, 3))
        cv2.fillPoly(img, [pts], col)
    # 建物・棒・多角形
    for _ in range(int(rng.integers(3, 12))):
        kind = rng.integers(0, 3)
        col = tuple(int(v) for v in rng.integers(0, 255, 3))
        if kind == 0:
            cx, cy = rng.uniform(0, w), rng.uniform(0, h)
            rw, rh = rng.uniform(0.05, 0.3) * w, rng.uniform(0.1, 0.5) * h
            box = cv2.boxPoints(((cx, cy), (rw, rh), rng.uniform(-40, 40))).astype(np.int32)
            cv2.fillPoly(img, [box], col)
        elif kind == 1:
            p1 = (int(rng.uniform(0, w)), int(rng.uniform(0, h)))
            p2 = (int(rng.uniform(0, w)), int(rng.uniform(0, h)))
            cv2.line(img, p1, p2, col, int(rng.integers(1, 6)), cv2.LINE_AA)
        else:
            cv2.ellipse(img, (int(rng.uniform(0, w)), int(rng.uniform(0, h))),
                        (int(rng.uniform(5, w / 4)), int(rng.uniform(5, h / 4))), rng.uniform(0, 180), 0, 360, col, -1)
    k = int(rng.integers(0, 3)) * 2 + 1
    img = cv2.GaussianBlur(img, (k, k), 0)
    if rng.random() < 0.4:  # 網点風
        g = cv2.cvtColor(img, cv2.COLOR_RGB2GRAY).astype(np.float32)
        period = rng.uniform(3, 6)
        yy, xx = np.mgrid[0:h, 0:w]
        a = math.radians(45)
        screen = (np.sin((xx * math.cos(a) + yy * math.sin(a)) * 2 * math.pi / period)
                  * np.sin((-xx * math.sin(a) + yy * math.cos(a)) * 2 * math.pi / period) + 1) * 127.5
        g = np.where(g > screen, 255, 0).astype(np.uint8)
        img = cv2.cvtColor(g, cv2.COLOR_GRAY2RGB)
    return Image.fromarray(img)


def make_diagram(w: int, h: int, rng: random.Random, lang: str, ts: TextStream) -> Image.Image:
    img = Image.new("RGB", (w, h), "white")
    d = ImageDraw.Draw(img)
    fnt = font("sans_jp" if lang.startswith("ja") else "sans_en", max(10, h // 14))
    n = rng.randint(2, 5)
    boxes = []
    for i in range(n):
        bw, bh = w / (n * 1.6), h * rng.uniform(0.2, 0.35)
        x = (i + 0.3) * w / n
        y = rng.uniform(0.1, 0.9 - bh / h) * h
        d.rectangle([x, y, x + bw, y + bh], outline="black", width=max(1, h // 150))
        label = ts.short(rng.randint(2, 5) if lang.startswith("ja") else 1)
        d.text((x + bw / 2, y + bh / 2), label[:6], font=fnt, fill="black", anchor="mm")
        boxes.append((x, y, bw, bh))
    for a, b in zip(boxes, boxes[1:]):
        p1 = (a[0] + a[2], a[1] + a[3] / 2)
        p2 = (b[0], b[1] + b[3] / 2)
        d.line([p1, p2], fill="black", width=max(1, h // 150))
        d.polygon([p2, (p2[0] - 8, p2[1] - 5), (p2[0] - 8, p2[1] + 5)], fill="black")
    return img


def make_chart(w: int, h: int, rng: random.Random, lang: str) -> Image.Image:
    img = Image.new("RGB", (w, h), "white")
    d = ImageDraw.Draw(img)
    fnt = font("sans_jp" if lang.startswith("ja") else "sans_en", max(9, h // 18))
    x0, y0, x1, y1 = w * 0.12, h * 0.08, w * 0.97, h * 0.85
    d.line([(x0, y0), (x0, y1), (x1, y1)], fill="black", width=2)
    for k in range(5):
        yy = y1 - (y1 - y0) * k / 4
        d.line([(x0, yy), (x1, yy)], fill=(190, 190, 190), width=1)
        d.text((x0 - 5, yy), str(k * 25), font=fnt, fill="black", anchor="rm")
    if rng.random() < 0.5:
        n = rng.randint(4, 10)
        bw = (x1 - x0) / n
        for i in range(n):
            v = rng.uniform(0.1, 1.0)
            d.rectangle([x0 + bw * (i + 0.2), y1 - (y1 - y0) * v, x0 + bw * (i + 0.8), y1], fill=(80, 80, 80))
    else:
        pts = [(x0 + (x1 - x0) * i / 20, y1 - (y1 - y0) * (0.5 + 0.4 * math.sin(i / 3 + rng.random()))) for i in range(21)]
        d.line(pts, fill="black", width=2)
    return img


def make_table(w: int, rng: random.Random, lang: str, ts: TextStream, em: int) -> Image.Image:
    rows, cols = rng.randint(3, 8), rng.randint(2, 5)
    rh = int(em * 1.8)
    h = rows * rh + 4
    img = Image.new("RGB", (w, h), "white")
    d = ImageDraw.Draw(img)
    fnt = font("sans_jp" if lang.startswith("ja") else "serif_en", int(em * 0.85))
    style = rng.choice(["grid", "booktabs"])
    cw = w / cols
    for r in range(rows):
        for c in range(cols):
            txt = ts.short(rng.randint(2, 6) if lang.startswith("ja") else rng.randint(1, 2))
            if r > 0 and c > 0 and rng.random() < 0.6:
                txt = f"{rng.uniform(0, 1000):.1f}"
            while txt and fnt.getlength(txt) > cw * 0.9:
                txt = txt[:-1]
            d.text((c * cw + 6, r * rh + rh / 2), txt, font=fnt, fill="black", anchor="lm")
    lw = max(1, em // 12)
    if style == "grid":
        for r in range(rows + 1):
            d.line([(0, r * rh), (w - 1, r * rh)], fill="black", width=lw)
        for c in range(cols + 1):
            x = min(w - 1, c * cw)
            d.line([(x, 0), (x, rows * rh)], fill="black", width=lw)
    else:
        for r, wd in ((0, lw * 2), (1, lw), (rows, lw * 2)):
            d.line([(0, r * rh), (w - 1, r * rh)], fill="black", width=wd)
    return img


def make_ornament(w: int, h: int, rng: random.Random) -> Image.Image:
    img = Image.new("RGB", (w, h), "white")
    d = ImageDraw.Draw(img)
    kind = rng.choice(["rule", "flower", "dots", "frame"])
    cx, cy = w / 2, h / 2
    if kind == "rule":
        d.line([(w * 0.1, cy), (w * 0.9, cy)], fill="black", width=max(1, h // 20))
        d.ellipse([cx - h / 4, cy - h / 4, cx + h / 4, cy + h / 4], fill="black")
    elif kind == "flower":
        r = min(w, h) * 0.4
        for k in range(rng.randint(5, 9)):
            a = 2 * math.pi * k / 7
            d.ellipse([cx + r * 0.5 * math.cos(a) - r / 3, cy + r * 0.5 * math.sin(a) - r / 3,
                       cx + r * 0.5 * math.cos(a) + r / 3, cy + r * 0.5 * math.sin(a) + r / 3], outline="black", width=2)
    elif kind == "dots":
        for k in range(3):
            x = cx + (k - 1) * h
            d.ellipse([x - h / 6, cy - h / 6, x + h / 6, cy + h / 6], fill="black")
    else:
        d.rectangle([2, 2, w - 3, h - 3], outline="black", width=3)
        d.rectangle([10, 10, w - 11, h - 11], outline="black", width=1)
    return img


# ---------------------------------------------------------------- page layout
FORMATS = {  # 幅mm, 高さmm
    "bunko": (105, 148), "shinsho": (103, 182), "b6": (128, 182), "a5": (148, 210),
    "en_mass": (108, 175), "en_trade": (152, 229),
}


@dataclass
class Ctx:
    lang: str  # ja_v / ja_h / en
    rng: random.Random
    nrng: np.random.Generator
    W: int
    H: int
    dpi: float
    img: Image.Image = None
    ts: TextStream = None
    meta: dict = field(default_factory=dict)

    def mm(self, v):
        return v * self.dpi / 25.4

    def pt(self, v):
        return v * self.dpi / 72.0


def layout_ja_vertical(ctx: Ctx, area, em, pitch, fname, paragraphs, ruby_prob=0.0, start_indent=True,
                       max_cols=None, start_right=None):
    """縦書き本文を area=(x0,y0,x1,y1) に右から左へ組む。使った列数を返す。"""
    x0, y0, x1, y1 = area
    rng = ctx.rng
    fnt = font(fname, em)
    rfnt = font(fname, em * 0.5)
    per_col = int((y1 - y0) // em)
    ncols = int((x1 - x0 - em) // pitch) + 1
    if max_cols:
        ncols = min(ncols, max_cols)
    col = 0
    xr = start_right if start_right is not None else x1
    for para in paragraphs:
        text = ("　" if start_indent else "") + to_fullwidth(para)
        cols_text = []
        cur = ""
        for ch in text:
            if len(cur) >= per_col:
                if ch in NO_LINE_START:  # ぶら下げ
                    cur += ch
                    continue
                cols_text.append(cur)
                cur = ""
            cur += ch
        if cur:
            cols_text.append(cur)
        for ct in cols_text:
            if col >= ncols:
                return col
            cx = xr - em - col * pitch
            for i, ch in enumerate(ct):
                draw_char(ctx.img, ch, cx, y0 + i * em, fnt, em, True)
            # ルビ: 漢字の連続に小さなかなを右に振る
            if ruby_prob > 0:
                for m in re.finditer(r"[一-龯]{1,3}", ct):
                    if rng.random() < ruby_prob:
                        n = len(m.group()) * 2
                        kana = "".join(rng.choice("あいうえおかきくけこさしすせそたちつてとなにぬねのはひふへほまみむめもやゆよらりるれろわん") for _ in range(n))
                        ys = y0 + m.start() * em
                        span = len(m.group()) * em
                        for k, kc in enumerate(kana):
                            draw_char(ctx.img, kc, cx + em * 1.0, ys + k * span / n, rfnt, em * 0.5, True)
            col += 1
    return col


def layout_ja_horizontal(ctx: Ctx, area, em, pitch, fname, paragraphs, max_rows=None, start_y=None):
    x0, y0, x1, y1 = area
    fnt = font(fname, em)
    per_row = int((x1 - x0) // em)
    nrows = int((y1 - y0 - em) // pitch) + 1
    if max_rows:
        nrows = min(nrows, max_rows)
    row = 0
    ys = start_y if start_y is not None else y0
    for para in paragraphs:
        text = "　" + para
        rows, cur = [], ""
        for ch in text:
            if len(cur) >= per_row:
                if ch in NO_LINE_START:
                    cur += ch
                    continue
                rows.append(cur)
                cur = ""
            cur += ch
        if cur:
            rows.append(cur)
        for rt in rows:
            if row >= nrows:
                return row
            yy = ys + row * pitch
            for i, ch in enumerate(rt):
                draw_char(ctx.img, ch, x0 + i * em, yy, fnt, em, False)
            row += 1
    return row


def layout_en(ctx: Ctx, area, size, leading, fname, paragraphs, max_rows=None, start_y=None, dropcap=False):
    x0, y0, x1, y1 = area
    fnt = font(fname, size)
    d = ImageDraw.Draw(ctx.img)
    width = x1 - x0
    nrows = int((y1 - y0 - size) // leading) + 1
    if max_rows:
        nrows = min(nrows, max_rows)
    row = 0
    ys = start_y if start_y is not None else y0
    space = fnt.getlength(" ")
    first = True
    for para in paragraphs:
        words = para.split()
        indent = 0 if first else size * 1.5
        dc_rows = 0
        if dropcap and first and words:
            dfnt = font(fname.replace("_italic", "") + ("" if fname.endswith("bold") else ""), int(size * 3.2))
            letter = words[0][0]
            words[0] = words[0][1:]
            d.text((x0, ys - size * 0.2), letter, font=dfnt, fill=0)
            indent = dfnt.getlength(letter) + size * 0.3
            dc_rows = 3
        first = False
        line = []
        lw = 0.0
        i = 0
        while i <= len(words):
            w = words[i] if i < len(words) else None
            avail = width - (indent if row_in_para_is_first(line, indent) else 0)
            cur_indent = indent
            if w is not None and (lw + fnt.getlength(w) + (space if line else 0)) <= width - cur_indent:
                lw += fnt.getlength(w) + (space if line else 0)
                line.append(w)
                i += 1
                continue
            if row >= nrows:
                return row
            yy = ys + row * leading
            if line:
                gaps = len(line) - 1
                last = w is None
                extra = 0 if (last or gaps == 0) else (width - cur_indent - lw) / gaps
                x = x0 + cur_indent
                for wd in line:
                    d.text((x, yy), wd, font=fnt, fill=0)
                    x += fnt.getlength(wd) + space + extra
            row += 1
            if dc_rows:
                dc_rows -= 1
                if dc_rows == 0:
                    indent = 0
            else:
                indent = 0
            line, lw = [], 0.0
            if w is None:
                break
            if fnt.getlength(w) > width:  # 長すぎる単語は切る
                words[i] = w[: max(1, len(w) // 2)]
    return row


def row_in_para_is_first(line, indent):
    return False


def paste_fig(ctx: Ctx, fig: Image.Image, x, y):
    if ctx.img.mode == "L":
        fig = fig.convert("L")
    ctx.img.paste(fig, (int(x), int(y)))


def make_figure(ctx: Ctx, w: int, h: int) -> tuple[Image.Image, str]:
    r = ctx.rng.random()
    if r < 0.45:
        return make_photo(w, h, ctx.nrng), "photo"
    if r < 0.7:
        return make_diagram(w, h, ctx.rng, ctx.lang, ctx.ts), "diagram"
    return make_chart(w, h, ctx.rng, ctx.lang), "chart"


def draw_running_head(ctx: Ctx, area, odd: bool, page_no: int):
    rng = ctx.rng
    x0, y0, x1, y1 = area
    small = ctx.pt(rng.uniform(7, 8.5))
    d = ImageDraw.Draw(ctx.img)
    if ctx.lang == "en":
        f = font("serif_en_italic", small)
        title = ctx.ts.short(3).upper() if rng.random() < 0.5 else ctx.ts.short(3)
        yy = y0 - ctx.mm(rng.uniform(5, 8))
        d.text(((x0 + x1) / 2, yy), title, font=f, fill=0, anchor="mm")
        d.text((x1 if odd else x0, yy), str(page_no), font=font("serif_en", small), fill=0, anchor="rm" if odd else "lm")
        if rng.random() < 0.3:
            d.line([(x0, yy + small), (x1, yy + small)], fill=0, width=1)
    else:
        f = font("serif_jp", small)
        title = ctx.ts.short(rng.randint(4, 10))
        pos = rng.choice(["top", "bottom"])
        yy = (y0 - ctx.mm(rng.uniform(4, 7))) if pos == "top" else (y1 + ctx.mm(rng.uniform(4, 7)))
        d.text(((x1 - small * 1) if odd else (x0 + small), yy), title, font=f, fill=0, anchor="rm" if odd else "lm")
        nfy = y1 + ctx.mm(rng.uniform(5, 8))
        d.text((x1 if odd else x0, nfy), str(page_no), font=font("serif_en", small), fill=0, anchor="rm" if odd else "lm")


def render_page(spec: dict) -> tuple[Image.Image, dict]:
    rng = random.Random(spec["seed"])
    nrng = np.random.default_rng(spec["seed"])
    lang, ptype = spec["lang"], spec["ptype"]
    fmt = spec["format"]
    wmm, hmm = FORMATS[fmt]
    dpi = spec["dpi"]
    W, H = int(wmm * dpi / 25.4), int(hmm * dpi / 25.4)
    ctx = Ctx(lang, rng, nrng, W, H, dpi)
    ctx.img = Image.new("L", (W, H), 255)
    ctx.ts = TextStream(lang, rng)
    odd = rng.random() < 0.5
    page_no = rng.randint(3, 380)
    # 版面
    m_top, m_bot = ctx.mm(rng.uniform(12, 22)), ctx.mm(rng.uniform(12, 22))
    m_in, m_out = ctx.mm(rng.uniform(10, 18)), ctx.mm(rng.uniform(9, 16))
    x0 = m_in if odd else m_out
    x1 = W - (m_out if odd else m_in)
    y0, y1 = m_top, H - m_bot
    area = (x0, y0, x1, y1)
    meta = {"W": W, "H": H}

    if ptype not in ("chapter_title_only", "full_image") or rng.random() < 0.5:
        if rng.random() < 0.85:
            draw_running_head(ctx, area, odd, page_no)

    body_pt = rng.uniform(8.5, 10.5) if lang != "en" else rng.uniform(9.5, 11.5)
    em = int(ctx.pt(body_pt))
    jfont = rng.choice(["serif_jp", "serif_jp", "ipa_mincho", "serif_jp_light", "sans_jp"])
    efont = rng.choice(["serif_en", "serif_en", "dejavu_serif"])
    pitch = em * rng.uniform(1.55, 1.9)
    leading = em * rng.uniform(1.15, 1.4)
    paras = [ctx.ts.paragraph() for _ in range(40)]

    def body(a, max_lines=None, start=None, dropcap=False):
        if lang == "ja_v":
            return layout_ja_vertical(ctx, a, em, pitch, jfont, paras, ruby_prob=spec.get("ruby", 0.0),
                                      max_cols=max_lines, start_right=start)
        if lang == "ja_h":
            return layout_ja_horizontal(ctx, a, em, pitch, jfont, paras, max_rows=max_lines, start_y=start)
        return layout_en(ctx, a, em, leading, efont, paras, max_rows=max_lines, start_y=start, dropcap=dropcap)

    if ptype == "body":
        body(area)
    elif ptype == "sparse":  # 章末の数行だけのページ
        body(area, max_lines=rng.randint(1, 6))
    elif ptype in ("figure", "table"):
        if lang == "ja_v":
            # 縦書きは図を上か下に版面幅いっぱいで置き、本文の天地を詰める
            fh = int((y1 - y0) * rng.uniform(0.3, 0.55))
            fw = int((x1 - x0) * rng.uniform(0.6, 1.0))
            top = rng.random() < 0.5
            fy = y0 if top else y1 - fh
            fx = x1 - fw if rng.random() < 0.5 else x0 + ((x1 - x0) - fw) / 2
            if ptype == "figure":
                fig, kind = make_figure(ctx, fw, fh)
            else:
                fig = make_table(fw, rng, lang, ctx.ts, int(em * 0.9))
                kind = "table"
                fh = min(fh, fig.height)
                fig = fig.crop((0, 0, fw, fh))
                fy = y0 if top else y1 - fh
            paste_fig(ctx, fig, fx, fy)
            cap = ctx.ts.short(rng.randint(6, 16))
            capf = font("sans_jp", int(em * 0.8))
            cy = fy + fh + em * 0.3 if top else fy - em * 1.3
            ImageDraw.Draw(ctx.img).text((fx + fw, cy), "図" + str(rng.randint(1, 9)) + "　" + cap, font=capf, fill=0, anchor="ra")
            gap = em * 2.2
            ba = (x0, fy + fh + gap, x1, y1) if top else (x0, y0, x1, fy - gap)
            body(ba)
        else:
            n_before = rng.randint(0, 12)
            if lang == "en":
                tw = x1 - x0
            else:
                tw = x1 - x0
            pos_y = y0
            used = body((x0, y0, x1, y1), max_lines=n_before) if n_before else 0
            lh = pitch if lang == "ja_h" else leading
            pos_y = y0 + used * lh + em * 0.8
            avail = (y1 - pos_y)
            fh = int(min(avail * 0.85, (y1 - y0) * rng.uniform(0.25, 0.5)))
            fw = int(tw * rng.uniform(0.55, 1.0))
            fx = x0 + (tw - fw) / 2
            if ptype == "figure":
                fig, kind = make_figure(ctx, fw, max(20, fh))
            else:
                fig = make_table(fw, rng, lang, ctx.ts, int(em * 0.9))
                kind = "table"
                fh = min(fh, fig.height)
                fig = fig.crop((0, 0, fw, max(20, fh)))
            paste_fig(ctx, fig, fx, pos_y)
            capf = font("sans_jp" if lang == "ja_h" else "serif_en_italic", int(em * 0.85))
            cap = ("図" + str(rng.randint(1, 9)) + "　" + ctx.ts.short(10)) if lang == "ja_h" else ("Figure %d. " % rng.randint(1, 9) + ctx.ts.short(6))
            ImageDraw.Draw(ctx.img).text((x0 + tw / 2, pos_y + fh + em * 0.4), cap, font=capf, fill=0, anchor="ma")
            ny = pos_y + fh + em * 2.5
            if ny < y1 - em * 2:
                paras[:] = paras[3:]
                body((x0, ny, x1, y1))
        meta["figure_kind"] = kind
    elif ptype in ("chapter", "chapter_title_only"):
        n = rng.randint(1, 15)
        d = ImageDraw.Draw(ctx.img)
        tfont = rng.choice(["serif_jp_bold", "serif_jp_black", "sans_jp_bold", "serif_jp"]) if lang != "en" else rng.choice(["serif_en_bold", "sans_en_bold", "dejavu_serif_bold", "serif_en"])
        tsize = int(ctx.pt(rng.uniform(16, 30)))
        style = rng.choice(["plain", "boxed", "band", "ornament", "big_number"])
        if lang == "ja_v":
            label = rng.choice(["第" + kanji_number(n) + "章", "第" + kanji_number(n) + "話", kanji_number(n), "其の" + kanji_number(n)])
            title = ctx.ts.short(rng.randint(3, 10))
            tx = x1 - tsize * rng.uniform(1.5, 3.0)
            ty = y0 + (y1 - y0) * rng.uniform(0.05, 0.3)
            lf = font(tfont, int(tsize * 0.7))
            for i, ch in enumerate(to_fullwidth(label)):
                draw_char(ctx.img, ch, tx + tsize * 0.15, ty + i * tsize * 0.75, lf, tsize * 0.7, True)
            ttx = tx - tsize * 1.6
            ftt = font(tfont, tsize)
            tty = ty + tsize * rng.uniform(0.5, 2.5)
            for i, ch in enumerate(to_fullwidth(title)):
                draw_char(ctx.img, ch, ttx, tty + i * tsize * rng.uniform(1.0, 1.3), ftt, tsize, True)
            if style == "boxed":
                d.rectangle([ttx - tsize * 0.4, tty - tsize * 0.5, tx + tsize * 1.2, tty + len(title) * tsize * 1.3 + tsize * 0.3], outline=0, width=2)
            elif style == "band":
                band = Image.new("L", (int(tsize * 3.6), int(y1 - y0)), int(rng.uniform(200, 235)))
                ctx.img.paste(Image.composite(ctx.img.crop((int(ttx - tsize * 0.6), int(y0), int(ttx - tsize * 0.6) + band.width, int(y0) + band.height)), band,
                                              ctx.img.crop((int(ttx - tsize * 0.6), int(y0), int(ttx - tsize * 0.6) + band.width, int(y0) + band.height)).point(lambda v: 255 if v < 128 else 0)),
                              (int(ttx - tsize * 0.6), int(y0)))
            elif style in ("ornament", "big_number"):
                orn = make_ornament(int(tsize * 2), int(tsize * 6), rng).rotate(90, expand=True)
                paste_fig(ctx, orn, ttx - tsize * 3.5, ty)
            if ptype == "chapter":
                start_right = ttx - tsize * rng.uniform(2.5, 5)
                if start_right - x0 > pitch * 3:
                    layout_ja_vertical(ctx, (x0, y0 + (em * rng.choice([0, 0, 3])), start_right, y1), em, pitch, jfont, paras,
                                       ruby_prob=spec.get("ruby", 0.0))
        else:
            label = ("第" + str(n) + "章") if lang == "ja_h" else rng.choice(["CHAPTER %d" % n, "Chapter %s" % ["One", "Two", "Three", "Four", "Five", "Six", "Seven", "Eight", "Nine", "Ten"][n % 10], str(n), "PART %d" % n])
            title = ctx.ts.short(rng.randint(4, 12) if lang == "ja_h" else rng.randint(2, 6))
            if lang == "en" and rng.random() < 0.5:
                title = title.title()
            align = rng.choice(["center", "left"])
            ty = y0 + (y1 - y0) * rng.uniform(0.05, 0.3)
            lf = font(tfont, int(tsize * 0.6))
            ftt = font(tfont, tsize)
            ax = (x0 + x1) / 2 if align == "center" else x0
            anc = "ma" if align == "center" else "la"
            if style == "big_number":
                d.text((ax, ty), str(n), font=font(tfont, tsize * 3), fill=0, anchor=anc)
                ty += tsize * 3.4
            else:
                d.text((ax, ty), label, font=lf, fill=0, anchor=anc)
                ty += tsize * 1.1
            # 長いタイトルは折り返す
            words = list(title) if lang == "ja_h" else title.split()
            lines, cur = [], ""
            for wd in words:
                cand = cur + ("" if lang == "ja_h" or not cur else " ") + wd
                if ftt.getlength(cand) > (x1 - x0) * 0.95 and cur:
                    lines.append(cur)
                    cur = wd
                else:
                    cur = cand
            lines.append(cur)
            for ln in lines:
                if style == "band":
                    bw = ftt.getlength(ln) + tsize
                    bx = ax - bw / 2 if align == "center" else ax - tsize * 0.5
                    d.rectangle([bx, ty - tsize * 0.2, bx + bw, ty + tsize * 1.2], fill=int(rng.uniform(190, 230)))
                d.text((ax, ty), ln, font=ftt, fill=0, anchor=anc)
                ty += tsize * 1.35
            if style == "boxed":
                d.rectangle([x0, y0 + (y1 - y0) * 0.02, x1, ty + tsize * 0.3], outline=0, width=2)
            if style == "ornament":
                orn = make_ornament(int((x1 - x0) * 0.5), int(tsize * 1.2), rng)
                paste_fig(ctx, orn, (x0 + x1) / 2 - orn.width / 2, ty)
                ty += orn.height
            else:
                if rng.random() < 0.5:
                    d.line([(x0, ty + tsize * 0.2), (x1, ty + tsize * 0.2)], fill=0, width=max(1, tsize // 10))
            ty += tsize * 1.5
            if ptype == "chapter" and ty < y1 - em * 3:
                body((x0, ty, x1, y1), start=ty, dropcap=(lang == "en" and rng.random() < 0.5))
        meta["title_style"] = style
    elif ptype == "full_image":
        fw = int((x1 - x0) * rng.uniform(0.75, 1.0))
        fh = int((y1 - y0) * rng.uniform(0.6, 0.9))
        fig, kind = make_figure(ctx, fw, fh)
        if rng.random() < 0.7:
            fig = make_photo(fw, fh, nrng)
            kind = "photo"
        fx = x0 + ((x1 - x0) - fw) / 2
        fy = y0 + ((y1 - y0) - fh) / 2
        paste_fig(ctx, fig, fx, fy)
        capf = font("sans_jp" if lang != "en" else "serif_en_italic", int(em * 0.85))
        ImageDraw.Draw(ctx.img).text(((x0 + x1) / 2, fy + fh + em * 0.5), ctx.ts.short(8 if lang != "en" else 5), font=capf, fill=0, anchor="ma")
        meta["figure_kind"] = kind
    elif ptype == "toc":
        d = ImageDraw.Draw(ctx.img)
        tf = font("serif_jp_bold" if lang != "en" else "serif_en_bold", int(ctx.pt(16)))
        if lang == "ja_v":
            hx = x1 - em * 2
            for i, ch in enumerate("目　次"):
                draw_char(ctx.img, ch, hx, y0 + i * ctx.pt(16), tf, ctx.pt(16), True)
            col_x = hx - pitch * 2.5
            n = 1
            fnt = font(jfont, em)
            while col_x > x0:
                title = to_fullwidth(("第" + kanji_number(n) + "章　" if rng.random() < 0.4 else "　") + ctx.ts.short(rng.randint(4, 14)))
                for i, ch in enumerate(title):
                    draw_char(ctx.img, ch, col_x, y0 + i * em, fnt, em, True)
                # 点線リーダーとノンブル(漢数字)
                ys = y0 + len(title) * em + em * 0.5
                pn = kanji_number(rng.randint(1, 99))
                ye = y1 - len(pn) * em
                yy = ys
                while yy < ye - em * 0.5:
                    d.ellipse([col_x + em / 2 - 1.5, yy - 1.5, col_x + em / 2 + 1.5, yy + 1.5], fill=0)
                    yy += em * 0.5
                for i, ch in enumerate(pn):
                    draw_char(ctx.img, ch, col_x, ye + i * em, fnt, em, True)
                col_x -= pitch * rng.choice([1, 1, 1.5])
                n += 1
        else:
            d.text(((x0 + x1) / 2, y0), "目次" if lang == "ja_h" else "CONTENTS", font=tf, fill=0, anchor="ma")
            y = y0 + ctx.pt(16) * 2.5
            fnt = font(jfont if lang == "ja_h" else efont, em)
            n = 1
            while y < y1 - em:
                lvl = rng.random() < 0.3
                xs = x0 + (em * 2 if lvl else 0)
                title = (("第%d章　" % n) if lang == "ja_h" else ("%d. " % n)) + ctx.ts.short(rng.randint(3, 10) if lang == "ja_h" else rng.randint(2, 5))
                while fnt.getlength(title) > (x1 - x0) * 0.75:
                    title = title[:-1]
                d.text((xs, y), title, font=fnt, fill=0)
                pn = str(rng.randint(1, 300))
                pw = fnt.getlength(pn)
                d.text((x1 - pw, y), pn, font=fnt, fill=0)
                xx = xs + fnt.getlength(title) + em * 0.5
                while xx < x1 - pw - em * 0.5:
                    d.ellipse([xx - 1.2, y + em * 0.75 - 1.2, xx + 1.2, y + em * 0.75 + 1.2], fill=0)
                    xx += em * 0.5
                y += em * rng.uniform(1.8, 2.6)
                n += 1
    elif ptype == "two_column":
        gap = em * 2
        if lang == "ja_v":  # 縦書き2段組
            mid = (y0 + y1) / 2
            used = layout_ja_vertical(ctx, (x0, y0, x1, mid - gap / 2), em, pitch, jfont, paras)
            paras[:] = paras[5:]
            layout_ja_vertical(ctx, (x0, mid + gap / 2, x1, y1), em, pitch, jfont, paras)
        else:
            midx = (x0 + x1) / 2
            body((x0, y0, midx - gap / 2, y1))
            paras[:] = paras[6:]
            body((midx + gap / 2, y0, x1, y1))
            if rng.random() < 0.5:
                ImageDraw.Draw(ctx.img).line([(midx, y0), (midx, y1)], fill=0, width=1)
    meta.update({"odd": odd, "body_pt": round(body_pt, 2)})
    return ctx.img, meta


# ---------------------------------------------------------------- scan simulation
def sample_angle(rng: random.Random) -> float:
    r = rng.random()
    if r < 0.08:
        a = 0.0
    elif r < 0.30:
        a = rng.uniform(0, 0.5)
    elif r < 0.80:
        a = rng.uniform(0.5, 3.0)
    elif r < 0.95:
        a = rng.uniform(3.0, 8.0)
    else:
        a = rng.uniform(8.0, 15.0)
    return round(a * rng.choice([-1, 1]), 3)


def scanify(page: Image.Image, angle: float, rng: random.Random, nrng: np.random.Generator, page_meta: dict,
            backside: Image.Image | None = None) -> tuple[np.ndarray, dict]:
    """白紙に刷った page を、傾け・汚してスキャン画像にする。戻り値は RGB uint8。"""
    m = {}
    g = np.asarray(page, np.float32) / 255.0  # 1=紙, 0=インク
    H, W = g.shape
    ink = 1.0 - g
    # 裏写り
    if backside is not None and rng.random() < 0.35:
        b = 1.0 - np.asarray(backside.resize((W, H)), np.float32)[:, ::-1] / 255.0
        s = rng.uniform(0.03, 0.12)
        b = cv2.GaussianBlur(b, (0, 0), rng.uniform(0.8, 2.0))
        ink = np.maximum(ink, b * s)
        m["showthrough"] = round(s, 3)
    # インクのかすれ・濃さ
    darkness = rng.uniform(0.75, 1.0)
    ink *= darkness
    # 微小な歪み(紙のうねり)
    warp = 0.0
    if rng.random() < 0.3:
        warp = rng.uniform(0.5, 3.0) * (W / 1500)
        dx = _smooth_field(H, W, nrng, W / 3) - 0.5
        dy = _smooth_field(H, W, nrng, W / 3) - 0.5
        mx, my = np.meshgrid(np.arange(W, dtype=np.float32), np.arange(H, dtype=np.float32))
        ink = cv2.remap(ink, mx + dx * 2 * warp, my + dy * 2 * warp, cv2.INTER_LINEAR, borderValue=0)
        m["warp_px"] = round(warp, 2)
    # 紙の色
    paper = np.array([rng.uniform(0.90, 1.0), rng.uniform(0.88, 1.0), rng.uniform(0.80, 1.0)], np.float32)
    if rng.random() < 0.5:
        paper[:] = paper.mean()
    inkcol = np.array([rng.uniform(0, 0.15)] * 3, np.float32)
    rgb = paper[None, None, :] * (1 - ink[..., None]) + inkcol[None, None, :] * ink[..., None]
    # 紙の地合い
    tex = (_smooth_field(H, W, nrng, 3) - 0.5) * rng.uniform(0, 0.05)
    rgb += tex[..., None]

    # --- 傾け方
    mode = rng.choices(["content_only", "feed_dark", "feed_light"], [0.5, 0.3, 0.2])[0]
    m["skew_mode"] = mode
    if mode == "content_only":
        # 裁断のずれなどで、紙の縁はまっすぐ・中身だけ傾いている(スキャナの自動補正・自動切り出し後を想定)
        M = cv2.getRotationMatrix2D((W / 2, H / 2), angle, 1.0)
        out = cv2.warpAffine(rgb, M, (W, H), flags=cv2.INTER_CUBIC, borderMode=cv2.BORDER_REPLICATE)
    else:
        # 紙ごと傾いて給紙された。背景(読み取り面の裏打ち)が角に見える
        bg = np.array([rng.uniform(0.0, 0.15)] * 3 if mode == "feed_dark" else [rng.uniform(0.75, 0.9)] * 3, np.float32)
        pad = int(max(W, H) * 0.12)
        canvas = np.empty((H + 2 * pad, W + 2 * pad, 3), np.float32)
        canvas[:] = bg
        canvas[pad:pad + H, pad:pad + W] = rgb
        CH, CW = canvas.shape[:2]
        M = cv2.getRotationMatrix2D((CW / 2, CH / 2), angle, 1.0)
        rot = cv2.warpAffine(canvas, M, (CW, CH), flags=cv2.INTER_CUBIC, borderValue=tuple(float(v) for v in bg))
        # 紙の外接矩形付近で切る(少し余白を残すか、内側まで切り込む)
        corners = np.array([[pad, pad], [pad + W, pad], [pad, pad + H], [pad + W, pad + H]], np.float32)
        rc = cv2.transform(corners[None], M)[0]
        bx0, by0 = rc.min(0)
        bx1, by1 = rc.max(0)
        inset = rng.uniform(-0.01, 0.015) * W
        out = rot[int(by0 + inset):int(by1 - inset), int(bx0 + inset):int(bx1 - inset)]
    # 照明むら
    Hh, Ww = out.shape[:2]
    if rng.random() < 0.6:
        lx = np.linspace(-1, 1, Ww)[None, :]
        ly = np.linspace(-1, 1, Hh)[:, None]
        a, b, c = rng.uniform(-0.06, 0.06), rng.uniform(-0.06, 0.06), rng.uniform(-0.05, 0.0)
        out *= (1 + a * lx + b * ly + c * (lx ** 2 + ly ** 2))[..., None]
    # のど(綴じ側)の影。裁断本では弱い
    if rng.random() < 0.2:
        side = 0 if page_meta.get("odd") else 1
        width = rng.uniform(0.03, 0.12) * Ww
        xs = np.arange(Ww, dtype=np.float32)
        dist = xs if side == 0 else (Ww - 1 - xs)
        sh = 1 - rng.uniform(0.2, 0.6) * np.exp(-dist / width)
        out *= sh[None, :, None]
        m["gutter_shadow"] = True
    # ゴミ・スキャナの縦すじ
    if rng.random() < 0.3:
        for _ in range(int(rng.integers(1, 40)) if hasattr(rng, "integers") else rng.randint(1, 40)):
            cx, cy = rng.uniform(0, Ww), rng.uniform(0, Hh)
            r = rng.uniform(0.5, 2.5)
            cv2.circle(out, (int(cx), int(cy)), int(max(1, r)), (0.1, 0.1, 0.1), -1)
    if rng.random() < 0.05:
        x = int(rng.uniform(0.1, 0.9) * Ww)
        cv2.line(out, (x, 0), (x, Hh - 1), (0.35, 0.35, 0.35), int(rng.choice([1, 1, 2])))
        m["scanner_streak"] = True
    # ぼけ・ノイズ
    sig = rng.uniform(0, 1.3)
    if sig > 0.3:
        out = cv2.GaussianBlur(out, (0, 0), sig)
    out = out + nrng.normal(0, rng.uniform(0, 0.03), out.shape).astype(np.float32)
    out = (out.clip(0, 1) * 255).astype(np.uint8)
    color = rng.choices(["color", "gray", "bw"], [0.4, 0.5, 0.1])[0]
    if color == "gray":
        gg = cv2.cvtColor(out, cv2.COLOR_RGB2GRAY)
        out = cv2.cvtColor(gg, cv2.COLOR_GRAY2RGB)
    elif color == "bw":
        gg = cv2.cvtColor(out, cv2.COLOR_RGB2GRAY)
        _, bw = cv2.threshold(gg, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
        out = cv2.cvtColor(bw, cv2.COLOR_GRAY2RGB)
    m.update({"color": color, "blur": round(sig, 2), "darkness": round(darkness, 2)})
    return out, m


# ---------------------------------------------------------------- dataset
LANGS = ["ja_v", "ja_h", "en"]
PTYPES = {
    "body": 0.24, "figure": 0.16, "table": 0.08, "chapter": 0.14, "chapter_title_only": 0.06,
    "sparse": 0.10, "full_image": 0.07, "toc": 0.07, "two_column": 0.08,
}


def make_spec(i: int, seed: int) -> dict:
    rng = random.Random(seed * 1000003 + i)
    lang = LANGS[i % 3]
    ptype = rng.choices(list(PTYPES), list(PTYPES.values()))[0]
    if lang == "en":
        fmt = rng.choice(["en_mass", "en_trade", "a5"])
    elif lang == "ja_v":
        fmt = rng.choice(["bunko", "shinsho", "b6", "a5"])
    else:
        fmt = rng.choice(["a5", "b6", "a5"])
    dpi = rng.choice([200, 250, 300]) if fmt in ("bunko", "shinsho", "en_mass") else rng.choice([200, 200, 250, 300])
    return {
        "id": f"p{i:05d}", "seed": rng.randrange(1 << 30), "lang": lang, "ptype": ptype, "format": fmt, "dpi": dpi,
        "ruby": rng.choice([0.0, 0.0, 0.1, 0.3]) if lang == "ja_v" else 0.0,
        "angle": sample_angle(rng),
    }


def build_one(args):
    spec, outdir = args
    page, pmeta = render_page(spec)
    rng = random.Random(spec["seed"] + 7)
    nrng = np.random.default_rng(spec["seed"] + 7)
    back = None
    if rng.random() < 0.4:
        bspec = dict(spec, seed=spec["seed"] + 1, ptype="body")
        back, _ = render_page(bspec)
    img, smeta = scanify(page, spec["angle"], rng, nrng, pmeta, back)
    q = rng.randint(70, 95)
    path = os.path.join(outdir, "images", spec["id"] + ".jpg")
    cv2.imwrite(path, cv2.cvtColor(img, cv2.COLOR_RGB2BGR), [cv2.IMWRITE_JPEG_QUALITY, q])
    rec = dict(spec)
    rec.update(pmeta)
    rec.update(smeta)
    rec.update({"jpeg_q": q, "file": "images/" + spec["id"] + ".jpg", "h": int(img.shape[0]), "w": int(img.shape[1])})
    return rec


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--n", type=int, default=1200)
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--workers", type=int, default=os.cpu_count() or 2)
    ap.add_argument("--start", type=int, default=0)
    a = ap.parse_args()
    os.makedirs(os.path.join(a.out, "images"), exist_ok=True)
    specs = [make_spec(i, a.seed) for i in range(a.start, a.start + a.n)]
    from multiprocessing import Pool
    recs = []
    with Pool(a.workers) as pool:
        for k, r in enumerate(pool.imap(build_one, [(s, a.out) for s in specs], chunksize=4)):
            recs.append(r)
            if k % 50 == 0:
                print(k, r["id"], r["lang"], r["ptype"], r["angle"], file=sys.stderr, flush=True)
    with open(os.path.join(a.out, "labels.jsonl"), "w", encoding="utf-8") as f:
        for r in recs:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")


if __name__ == "__main__":
    main()
