"""全推定器を合成データに当てて結果を jsonl に書く。

python run_eval.py --data /path/to/dataset --out results.jsonl [--workers 4] [--tesseract-every 0]
"""
import argparse
import json
import os
import sys
import time
import traceback

os.environ.setdefault("OMP_NUM_THREADS", "1")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import cv2  # noqa: E402

cv2.setNumThreads(1)
import numpy as np  # noqa: E402

import estimators as E  # noqa: E402


def timed(f):
    t = time.perf_counter()
    try:
        v = f()
    except Exception:
        traceback.print_exc()
        v = None
    return v, time.perf_counter() - t


def run_one(args):
    rec, data, cache, tess = args
    img = cv2.imread(os.path.join(data, rec["file"]))
    out = {"id": rec["id"], "gt": rec["angle"]}
    cpath = os.path.join(cache, rec["id"] + ".npy")
    if os.path.exists(cpath):
        dets, tdet = np.load(cpath), None
    else:
        dets, tdet = timed(lambda: E.detect_lines(img))
        np.save(cpath, dets)
    out["t_detect"] = tdet
    out["n_dets"] = int(len(dets))
    r, t = timed(lambda: E.est_pp(img, return_info=True))
    out["pp_hv"] = r[0]
    out["pp_hv_info"] = {"conf": r[1]["conf"], "axis": r[1].get("axis"),
                         "h": r[1].get("all", {}).get("h"), "v": r[1].get("all", {}).get("v")}
    out["t_pp_hv"] = t
    out["pp_h"] = r[1].get("all", {}).get("h", (0.0, 0))[0]  # Leptonica 相当(横の行だけ)
    r, t = timed(lambda: E.est_cc_nn(img, return_info=True))
    out["cc_nn"], out["cc_nn_conf"], out["t_cc_nn"] = r[0], r[1]["conf"], t
    for name, f in [("minarearect", E.est_minarearect), ("pypi_deskew", E.est_pypi_deskew),
                    ("jdeskew", E.est_jdeskew), ("imagemagick", E.est_imagemagick), ("hough", E.est_hough_lines)]:
        v, t = timed(lambda: f(img))
        out[name], out["t_" + name] = v, t
    r, t = timed(lambda: E.est_bbox_linefit(img, dets, return_info=True))
    out["bbox_linefit"], out["bbox_linefit_info"], out["t_bbox_linefit"] = r[0], r[1], t
    r, t = timed(lambda: E.est_bbox_masked_pp(img, dets, return_info=True))
    out["bbox_pp"], out["t_bbox_pp"] = r[0], t
    out["bbox_pp_info"] = {k: v for k, v in r[1].items() if k in ("conf", "axis", "n")}
    if tess and int(rec["id"][1:]) % tess == 0:
        lang = "eng" if rec["lang"] == "en" else "jpn"
        v, t = timed(lambda: E.est_tesseract_baseline(img, lang))
        out["tesseract"], out["t_tesseract"] = v, t
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--tesseract-every", type=int, default=0)
    a = ap.parse_args()
    cache = os.path.join(a.data, "dets_cache")
    os.makedirs(cache, exist_ok=True)
    recs = [json.loads(line) for line in open(os.path.join(a.data, "labels.jsonl"), encoding="utf-8")]
    from multiprocessing import Pool

    with Pool(a.workers) as pool, open(a.out, "w", encoding="utf-8") as f:
        for k, r in enumerate(pool.imap_unordered(run_one, [(r, a.data, cache, a.tesseract_every) for r in recs], chunksize=2)):
            f.write(json.dumps(r) + "\n")
            f.flush()
            if k % 100 == 0:
                print(k, file=sys.stderr, flush=True)


if __name__ == "__main__":
    main()
