"""傾き推定器のまとめ。

角度の定義(全推定器共通): 画像上で内容が反時計回りに angle 度回っていれば +angle を返す。
補正は cv2.getRotationMatrix2D(center, -angle, 1) で回す(=時計回りに angle 度)。

画像座標は y が下向きなので、反時計回りに θ 回った横書きの行は右上がりになり dy/dx = -tanθ。
縦の列は上端が左へ倒れ、dx/dy = +tanθ になる。
"""
from __future__ import annotations

import math
import os
import re
import subprocess
import tempfile

import cv2
import numpy as np

# ------------------------------------------------------------------ 前処理


def to_gray(img):
    if img.ndim == 3:
        return cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    return img


def downscale(gray, long_side=1200):
    h, w = gray.shape[:2]
    s = long_side / max(h, w)
    if s >= 1:
        return gray, 1.0
    return cv2.resize(gray, (int(round(w * s)), int(round(h * s))), interpolation=cv2.INTER_AREA), s


def binarize(gray):
    """インク=1 の2値画像。照明むらに強いよう、背景を大きなぼかしで割ってから大津。"""
    g = gray.astype(np.float32)
    k = max(15, (min(gray.shape) // 20) | 1)
    bg = cv2.morphologyEx(gray, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_RECT, (k, k)))
    norm = np.clip(g / np.maximum(bg.astype(np.float32), 1) * 255, 0, 255).astype(np.uint8)
    _, bw = cv2.threshold(norm, 0, 1, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)
    return bw


def remove_border_dark(gray, bw):
    """スキャナ背景(紙の外の暗い角)を消す。縁に接する大きな暗い領域をインクから除く。"""
    h, w = gray.shape
    dark = (gray < 90).astype(np.uint8)
    n, lab, stats, _ = cv2.connectedComponentsWithStats(dark, 8)
    out = bw.copy()
    for i in range(1, n):
        x, y, ww, hh, area = stats[i]
        touches = x == 0 or y == 0 or x + ww >= w or y + hh >= h
        if touches and area > 0.002 * h * w:
            m = lab == i
            m = cv2.dilate(m.astype(np.uint8), np.ones((5, 5), np.uint8)) > 0
            out[m] = 0
    return out


def clean_components(bw, min_area=3, max_frac=0.02):
    """ゴミと巨大な塊(写真・枠)を除く。文字サイズ程度の連結成分だけ残す。"""
    n, lab, stats, cent = cv2.connectedComponentsWithStats(bw, 8)
    h, w = bw.shape
    area = stats[:, cv2.CC_STAT_AREA]
    ww, hh = stats[:, cv2.CC_STAT_WIDTH], stats[:, cv2.CC_STAT_HEIGHT]
    keep = (area >= min_area) & (ww < w * 0.15) & (hh < h * 0.15) & (area < max_frac * h * w)
    keep[0] = False
    return keep[lab].astype(np.uint8), stats, cent, keep


def remove_axis_lines(bw, frac=0.3, edge=0.015, max_thick=3):
    """画像の軸にぴったり平行な長い線(スキャナの筋・のどの影の縁・画像の縁)を消す。

    傾いた本文の罫線は長い区間でまっすぐ縦横にはならないので残る。
    これを消さないと、射影プロファイルが「傾き0」に引っ張られる。
    """
    h, w = bw.shape
    out = bw.copy()
    for vertical in (True, False):
        L = int((h if vertical else w) * frac)
        kc = (1, 5) if vertical else (5, 1)
        ko = (1, L) if vertical else (L, 1)
        m = cv2.morphologyEx(bw, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_RECT, kc))
        m = cv2.morphologyEx(m, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_RECT, ko))
        # 細い線だけ消す(写真などの大きな塊を削ると、かえって軸平行な縁ができる)
        n, lab, st, _ = cv2.connectedComponentsWithStats(m, 8)
        thick = st[:, cv2.CC_STAT_WIDTH] if vertical else st[:, cv2.CC_STAT_HEIGHT]
        thin = thick <= max_thick
        thin[0] = False
        m = thin[lab].astype(np.uint8)
        m = cv2.dilate(m, np.ones((3, 3), np.uint8))
        out[m > 0] = 0
    e = max(2, int(edge * min(h, w)))
    out[:e, :] = 0; out[-e:, :] = 0; out[:, :e] = 0; out[:, -e:] = 0
    return out


AXIS_LINE_REMOVAL = True


def prep(img, long_side=1200):
    g = to_gray(img)
    g, s = downscale(g, long_side)
    bw = binarize(g)
    bw = remove_border_dark(g, bw)
    return g, bw, s


# ------------------------------------------------------------------ 射影プロファイル(Postl / Leptonica 流)


def _pp_score(xs, ys, w, ang_deg, axis):
    a = math.radians(ang_deg)
    if axis == "h":  # 横の行: 回転を戻した y のヒストグラム
        v = -xs * math.sin(-a) + ys * math.cos(-a)
    else:  # 縦の列: 回転を戻した x のヒストグラム
        v = xs * math.cos(-a) + ys * math.sin(-a)
    v = v - v.min()
    hist = np.bincount(v.astype(np.int64), weights=w)
    d = np.diff(hist)
    return float((d * d).sum())


def pp_search(xs, ys, w, axis, lo=-15, hi=15, step=0.5, fine=0.05):
    angs = np.arange(lo, hi + 1e-9, step)
    sc = np.array([_pp_score(xs, ys, w, a, axis) for a in angs])
    i = int(np.argmax(sc))
    a0 = angs[i]
    fa = np.arange(a0 - step, a0 + step + 1e-9, fine)
    fs = np.array([_pp_score(xs, ys, w, a, axis) for a in fa])
    j = int(np.argmax(fs))
    best = fa[j]
    if 0 < j < len(fs) - 1:  # 放物線で補間
        y0, y1, y2 = fs[j - 1], fs[j], fs[j + 1]
        den = y0 - 2 * y1 + y2
        if den != 0:
            best += 0.5 * (y0 - y2) / den * fine
    # 信頼度: ピーク / 中央値
    conf = float(sc.max() / (np.median(sc) + 1e-9))
    return float(best), conf, angs, sc


def ink_points(bw, max_pts=150000, seed=0):
    ys, xs = np.nonzero(bw)
    if len(xs) > max_pts:
        idx = np.random.default_rng(seed).choice(len(xs), max_pts, replace=False)
        xs, ys = xs[idx], ys[idx]
    return xs.astype(np.float64), ys.astype(np.float64)


def est_pp(img, axes=("h", "v"), long_side=1200, clean=True, mask=None, return_info=False):
    g, bw, s = prep(img, long_side)
    if clean:
        bw, *_ = clean_components(bw)
        if AXIS_LINE_REMOVAL:  # 写真などを除いた後で、軸平行な細い線(スキャナの筋など)を消す
            bw = remove_axis_lines(bw)
    if mask is not None:
        bw = bw * cv2.resize(mask, (bw.shape[1], bw.shape[0]), interpolation=cv2.INTER_NEAREST)
    xs, ys = ink_points(bw)
    if len(xs) < 50:
        return (0.0, {"conf": 0.0}) if return_info else 0.0
    w = np.ones_like(xs)
    res = {}
    for ax in axes:
        a, c, _, _ = pp_search(xs, ys, w, ax)
        res[ax] = (a, c)
    ax = max(res, key=lambda k: res[k][1])
    if return_info:
        return res[ax][0], {"conf": res[ax][1], "axis": ax, "all": res}
    return res[ax][0]


# ------------------------------------------------------------------ 最近傍連結成分(docstrum)


def est_cc_nn(img, long_side=1200, k=4, return_info=False):
    from scipy.spatial import cKDTree

    g, bw, s = prep(img, long_side)
    mask, stats, cent, keep = clean_components(bw, min_area=4)
    pts = cent[keep]
    hs = stats[keep, cv2.CC_STAT_HEIGHT]
    if len(pts) < 20:
        return (0.0, {"conf": 0}) if return_info else 0.0
    tree = cKDTree(pts)
    med = np.median(hs)
    d, idx = tree.query(pts, k=k + 1)
    v = pts[idx[:, 1:]] - pts[:, None, :]
    dist = d[:, 1:]
    ok = (dist > 0) & (dist < med * 3)
    v = v[ok]
    # 0..90 に畳む: 横の行(0度)も縦の列(90度)も同じ位置に来る
    ang = np.degrees(np.arctan2(-v[:, 1], v[:, 0]))  # 画像y下向き→数学座標へ
    ang = ((ang + 45) % 90) - 45
    hist, edges = np.histogram(ang, bins=180, range=(-45, 45))
    hist = np.convolve(hist, np.ones(5) / 5, mode="same")
    i = int(np.argmax(hist))
    c = (edges[i] + edges[i + 1]) / 2
    sel = np.abs(ang - c) < 1.5
    est = float(np.median(ang[sel])) if sel.sum() > 5 else float(c)
    conf = float(hist.max() / (hist.mean() + 1e-9))
    if return_info:
        return est, {"conf": conf}
    return est


# ------------------------------------------------------------------ よく使われるレシピ・既存ライブラリ


def est_minarearect(img, long_side=1200):
    g, bw, s = prep(img, long_side)
    ys, xs = np.nonzero(bw)
    if len(xs) < 10:
        return 0.0
    (cx, cy), (w, h), a = cv2.minAreaRect(np.column_stack([xs, ys]).astype(np.float32))
    # OpenCV の角度は [0,90) の範囲(版による)。±45 に畳み、画像座標の時計回り角を反時計回り正へ
    a = ((a + 45) % 90) - 45
    return float(-a)


def est_pypi_deskew(img, long_side=1200):
    from deskew import determine_skew

    g = to_gray(img)
    g, _ = downscale(g, long_side)
    a = determine_skew(g, max_angle=15, num_angles=300)
    if a is None:
        return 0.0
    # deskew は補正に使う回転角を返すので、内容の傾きは符号を反転する
    return float(-(((a + 45) % 90) - 45))


def est_jdeskew(img, long_side=1500):
    from jdeskew.estimator import get_angle

    g = to_gray(img)
    # jdeskew は縦の画素数でリサイズする。返り値は補正角なので符号を反転する
    a = get_angle(g, vertical_image_shape=long_side, angle_max=15)
    return float(-a)


def est_imagemagick(img, threshold="40%"):
    with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as f:
        cv2.imwrite(f.name, img)
        p = f.name
    try:
        out = subprocess.run(["convert", p, "-deskew", threshold, "-format", "%[deskew:angle]", "info:"],
                             capture_output=True, text=True, timeout=60).stdout
        a = float(out.strip() or 0)
    finally:
        os.unlink(p)
    # 実測で、deskew:angle は内容の傾き(反時計回り正)と同じ符号だった
    return a


def est_hough_lines(img, long_side=1200):
    """NDLOCR deskew_HT に近い、確率的ハフ変換で検出した直線の角度の多数決。"""
    g, bw, s = prep(img, long_side)
    mask, *_ = clean_components(bw)
    # 行をつなげるため横・縦それぞれに膨張
    best = []
    for kx, ky in ((15, 1), (1, 15)):
        m = cv2.dilate(mask, np.ones((ky, kx), np.uint8))
        edges = cv2.Canny(m * 255, 50, 150)
        lines = cv2.HoughLinesP(edges, 1, np.pi / 1800, threshold=80, minLineLength=min(m.shape) // 6, maxLineGap=10)
        if lines is None:
            continue
        for x1, y1, x2, y2 in np.asarray(lines).reshape(-1, 4):
            a = math.degrees(math.atan2(-(y2 - y1), x2 - x1))
            a = ((a + 45) % 90) - 45
            best.append((a, math.hypot(x2 - x1, y2 - y1)))
    if not best:
        return 0.0
    a = np.array(best)
    hist, edges = np.histogram(a[:, 0], bins=300, range=(-15, 15), weights=a[:, 1])
    i = int(np.argmax(hist))
    c = (edges[i] + edges[i + 1]) / 2
    sel = np.abs(a[:, 0] - c) < 0.3
    return float(np.average(a[sel, 0], weights=a[sel, 1])) if sel.any() else float(c)


TESS_BASELINE = re.compile(r"baseline (-?[\d.]+) (-?[\d.]+)")


def est_tesseract_baseline(img, lang="jpn+eng"):
    """Tesseract の hOCR の行ベースライン傾きの中央値(横書きのみ意味がある)。"""
    with tempfile.TemporaryDirectory() as d:
        p = os.path.join(d, "in.png")
        g, _ = downscale(to_gray(img), 2000)
        cv2.imwrite(p, g)
        subprocess.run(["tesseract", p, os.path.join(d, "out"), "-l", lang, "--psm", "1", "hocr"],
                       capture_output=True, timeout=180)
        try:
            txt = open(os.path.join(d, "out.hocr"), encoding="utf-8").read()
        except FileNotFoundError:
            return 0.0
    slopes = [float(m.group(1)) for m in TESS_BASELINE.finditer(txt)]
    if not slopes:
        return 0.0
    return float(math.degrees(math.atan(np.median(slopes))))


# ------------------------------------------------------------------ NDLOCR-Lite のレイアウト検出(行bbox)

_deim = None
DEIM_MEAN = np.array([123.675, 116.28, 103.53], np.float32)
DEIM_STD = np.array([58.395, 57.12, 57.375], np.float32)
LINE_CLASSES = {1, 2, 3, 4, 5, 16}  # label-1 後。ebook-maker の ocrConfig と同じ


def deim_session(path=os.environ.get("DEIM_MODEL", "deim-s-1024x1024.onnx")):
    global _deim
    if _deim is None:
        import onnxruntime as ort

        so = ort.SessionOptions()
        so.intra_op_num_threads = int(os.environ.get("ORT_THREADS", "1"))
        _deim = ort.InferenceSession(path, so, providers=["CPUExecutionProvider"])
    return _deim


def detect_lines(img, size=800, thr=0.3):
    """ebook-maker と同じ前処理(長辺を size に、左上寄せで黒パディング)で DEIM を回し、行bboxを返す。
    戻り値: (N,6) [x1,y1,x2,y2,score,class] 原本座標。"""
    rgb = cv2.cvtColor(img, cv2.COLOR_BGR2RGB) if img.ndim == 3 else cv2.cvtColor(img, cv2.COLOR_GRAY2RGB)
    h, w = rgb.shape[:2]
    scale = size / max(h, w)
    r = cv2.resize(rgb, (min(size, round(w * scale)), min(size, round(h * scale))), interpolation=cv2.INTER_AREA)
    t = np.zeros((size, size, 3), np.float32)
    t[:] = 0
    t = (t - DEIM_MEAN) / DEIM_STD
    t[: r.shape[0], : r.shape[1]] = (r.astype(np.float32) - DEIM_MEAN) / DEIM_STD
    t = np.ascontiguousarray(t.transpose(2, 0, 1)[None])
    s = deim_session()
    out = s.run(None, {s.get_inputs()[0].name: t, s.get_inputs()[1].name: np.array([[size, size]], np.int64)})
    labels, boxes, scores = out[0].reshape(-1), out[1].reshape(-1, 4), out[2].reshape(-1)
    keep = scores > thr
    res = []
    for (x1, y1, x2, y2), sc, lb in zip(boxes[keep], scores[keep], labels[keep]):
        res.append([x1 / scale, y1 / scale, x2 / scale, y2 / scale, float(sc), int(lb) - 1])
    return np.array(res, np.float64).reshape(-1, 6)


def _line_boxes(dets, img_shape, min_aspect=2.5):
    """行クラスのうち細長いものだけを (box, 向き) にする。向きは縦横比で決める。"""
    out = []
    for x1, y1, x2, y2, sc, c in dets:
        if int(c) not in LINE_CLASSES:
            continue
        w, h = x2 - x1, y2 - y1
        if w <= 2 or h <= 2:
            continue
        if w / h >= min_aspect:
            out.append(((x1, y1, x2, y2), "h"))
        elif h / w >= min_aspect:
            out.append(((x1, y1, x2, y2), "v"))
    return out


def _ransac_line(px, py, tol, iters=200, rng=None):
    """点群に y = a x + b を RANSAC で当て、最大合意集合で最小二乗し直す。"""
    rng = rng or np.random.default_rng(0)
    n = len(px)
    best_in = None
    for _ in range(iters):
        i, j = rng.choice(n, 2, replace=False)
        if abs(px[j] - px[i]) < 1e-6:
            continue
        a = (py[j] - py[i]) / (px[j] - px[i])
        if abs(a) > 0.3:  # ±17度を超える傾きは探さない
            continue
        b = py[i] - a * px[i]
        inl = np.abs(py - (a * px + b)) < tol
        if best_in is None or inl.sum() > best_in.sum():
            best_in = inl
    if best_in is None or best_in.sum() < 4:
        return None, 0
    a, b = np.polyfit(px[best_in], py[best_in], 1)
    return float(a), int(best_in.sum())


def est_bbox_linefit(img, dets, long_side=1600, return_info=False):
    """行bboxごとに、bbox内の文字(連結成分)の中心を RANSAC で直線に当て、その傾きの重み付き中央値をとる。
    bboxは軸に平行なので、傾いた行では隣の行の一部が入り込む。RANSACで一番長く続く1行だけを拾う。"""
    g, bw, s = prep(img, long_side)
    mask, stats, cent, keep = clean_components(bw, min_area=4)
    ok = keep.copy()
    pts = cent[ok]
    hts = np.maximum(stats[ok, cv2.CC_STAT_HEIGHT], stats[ok, cv2.CC_STAT_WIDTH]).astype(float)
    lines = _line_boxes(dets, img.shape)
    angs, wts = [], []
    rng = np.random.default_rng(0)
    for (x1, y1, x2, y2), o in lines:
        X1, Y1, X2, Y2 = x1 * s, y1 * s, x2 * s, y2 * s
        sel = (pts[:, 0] >= X1) & (pts[:, 0] <= X2) & (pts[:, 1] >= Y1) & (pts[:, 1] <= Y2)
        if sel.sum() < 6:
            continue
        p = pts[sel]
        tol = max(1.5, 0.35 * float(np.median(hts[sel])))
        if o == "h":
            a, n = _ransac_line(p[:, 0], p[:, 1], tol, rng=rng)
            length = X2 - X1
        else:
            a, n = _ransac_line(p[:, 1], p[:, 0], tol, rng=rng)
            length = Y2 - Y1
        if a is None or n < 6:
            continue
        ang = math.degrees(math.atan(a))
        # 横: θ = -atan(dy/dx)。縦: dx/dy = tanθ → θ = +atan
        angs.append(-ang if o == "h" else ang)
        wts.append(n)
    if len(angs) < 2:
        return (None, {"n": len(angs)}) if return_info else None
    angs, wts = np.array(angs), np.array(wts, float)
    order = np.argsort(angs)
    cw = np.cumsum(wts[order])
    med = float(angs[order][np.searchsorted(cw, cw[-1] / 2)])
    spread = float(np.median(np.abs(angs - med)))
    if return_info:
        return med, {"n": len(angs), "spread": spread}
    return med


def bbox_mask_and_axis(dets, img_shape, pad=0.15):
    lines = _line_boxes(dets, img_shape)
    if not lines:
        return None, None, 0
    h, w = img_shape[:2]
    mask = np.zeros((h, w), np.uint8)
    nh = sum(1 for _, o in lines if o == "h")
    nv = len(lines) - nh
    lh = sum((b[2] - b[0]) for b, o in lines if o == "h")
    lv = sum((b[3] - b[1]) for b, o in lines if o == "v")
    axis = "h" if lh >= lv else "v"
    for (x1, y1, x2, y2), o in lines:
        if o != axis:
            continue
        px = (x2 - x1) * pad * 0.1
        py = (y2 - y1) * pad * 0.1
        mask[max(0, int(y1 - py)):int(y2 + py), max(0, int(x1 - px)):int(x2 + px)] = 1
    return mask, axis, (nh if axis == "h" else nv)


def est_bbox_masked_pp(img, dets, long_side=1200, return_info=False):
    """行bboxの和集合をマスクにして、行の向き(縦横比から決めた)だけで射影プロファイルを探す。"""
    mask, axis, n = bbox_mask_and_axis(dets, img.shape)
    if mask is None or n < 2:
        return (None, {"n": n}) if return_info else None
    a, info = est_pp(img, axes=(axis,), long_side=long_side, mask=mask, return_info=True)
    info["n"] = n
    if return_info:
        return a, info
    return a
