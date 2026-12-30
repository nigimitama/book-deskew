"""DISE 2021 (±15°) のテスト画像で、推奨手法(射影プロファイル縦横 × jdeskew の組み合わせ)を評価する。

データ: DISE 2021 15度版 (dise2021_15.zip, 約1.7GB, CC BY 4.0。元データ DISEC 2013 / RDCL 2017 / RVL-CDIP のライセンスにも従う)
  入手先(どれか1つ): https://zenodo.org/records/12570649
                       https://huggingface.co/datasets/phamquiluan/DISE-2021
  展開すると dise2021_15/dise2021_test/ に 1491 枚。正解角はファイル名の [ ] の中(jdeskew の reproduce.ipynb と同じ読み方)。
  符号はこのリポジトリの向き(反時計回りが正)と同じ。jdeskew の get_angle の返り値(補正角)とは逆向き。
  (2026-12-31 実データで確認: 射影プロファイルと jdeskew の両方がラベルと同じ符号の値を返す)

使い方:
  pip install opencv-python numpy jdeskew
  python eval_dise.py path/to/dise2021_15/dise2021_test  [--out dise_results.md] [--workers 4] [--limit N]

計算量の目安: 1枚あたり射影プロファイル約0.06秒 + jdeskew約0.07秒(画像の大きさ次第)。4並列なら1491枚で数分。
"""
import argparse
import glob
import json
import os
import sys
import time
from multiprocessing import Pool

import cv2
import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import estimators as E  # noqa: E402
from combine import combine_classical  # noqa: E402

EXTS = (".png", ".jpg", ".jpeg", ".tif", ".tiff", ".bmp")


def gt_from_name(path):
    name = os.path.basename(path)
    i, j = name.find("["), name.find("]")
    if i < 0 or j < i:
        return None
    # ファイル名の角度は画像の傾きそのもので、このリポジトリの向き(反時計回りが正)と同じ。
    # jdeskew の get_angle が返すのは補正角(= -ラベル)なので、そちらを反転して比べる。
    return float(name[i + 1 : j])


def work(path):
    img = cv2.imread(path, cv2.IMREAD_COLOR)
    if img is None:
        return {"path": path, "error": "unreadable"}
    r = {"path": os.path.basename(path), "gt": gt_from_name(path), "h": img.shape[0], "w": img.shape[1]}
    t = time.time()
    a, info = E.est_pp(img, return_info=True)
    r["pp_hv2"], r["pp_hv2_info"] = a, {k: v for k, v in info.items() if k != "all"} | {
        "all": {ax: [float(v[0]), float(v[1])] for ax, v in (info.get("all") or {}).items()}
    }
    r["t_pp"] = time.time() - t
    t = time.time()
    r["jdeskew"] = E.est_jdeskew(img)
    r["t_jd"] = time.time() - t
    for mode in ("jd", "abstain"):
        a, why = combine_classical(r, pp_key="pp_hv2", on_disagree=mode)
        r[f"combo_{mode}"], r[f"why_{mode}"] = a, why
    return r


def metrics(err, gt):
    err = np.asarray(err)
    gt = np.abs(np.asarray(gt))
    s = np.sort(err)
    return {
        "n": len(err),
        "AED": err.mean(),
        "TOP80": s[: int(len(s) * 0.8)].mean(),
        "CE(<=0.1)": (err <= 0.1).mean(),
        "<0.25": (err < 0.25).mean(),
        "<0.5": (err < 0.5).mean(),
        "fail(>1)": (err > 1).mean(),
        "worse": (err > gt + 0.1).mean(),
        "WE": err.max(),
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("data_dir")
    ap.add_argument("--out", default="dise_results.md")
    ap.add_argument("--workers", type=int, default=max(1, (os.cpu_count() or 2) - 1))
    ap.add_argument("--limit", type=int, default=0)
    a = ap.parse_args()

    paths = sorted(p for p in glob.glob(os.path.join(a.data_dir, "*")) if p.lower().endswith(EXTS))
    paths = [p for p in paths if gt_from_name(p) is not None]
    if a.limit:
        paths = paths[: a.limit]
    if not paths:
        sys.exit(f"正解角つきの画像が見つかりません: {a.data_dir}")
    print(f"{len(paths)} images, {a.workers} workers", file=sys.stderr)

    rows = []
    with Pool(a.workers) as pool:
        for i, r in enumerate(pool.imap_unordered(work, paths, chunksize=4), 1):
            rows.append(r)
            if i % 100 == 0:
                print(f"  {i}/{len(paths)}", file=sys.stderr)
    rows = [r for r in rows if "error" not in r]

    base = os.path.splitext(a.out)[0]
    with open(base + "_per_image.jsonl", "w") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")

    gt = [r["gt"] for r in rows]
    methods = [
        ("no_correction", "補正しない", [abs(g) for g in gt]),
        ("pp_hv2", "射影プロファイル 縦横(+細線除去)", [abs(r["pp_hv2"] - r["gt"]) for r in rows]),
        ("jdeskew", "jdeskew(長辺1500)", [abs(r["jdeskew"] - r["gt"]) for r in rows]),
        ("combo_jd", "組み合わせ(不一致はフーリエ)=推奨", [abs(r["combo_jd"] - r["gt"]) for r in rows]),
        ("combo_abstain", "組み合わせ(不一致は回さない)", [abs(r["combo_abstain"] - r["gt"]) for r in rows]),
    ]
    cols = ["AED", "TOP80", "CE(<=0.1)", "<0.25", "<0.5", "fail(>1)", "worse", "WE"]
    lines = [
        f"# DISE 2021 (±15°) テスト {len(rows)} 枚での評価",
        "",
        "| 手法 | " + " | ".join(cols) + " |",
        "|---|" + "---|" * len(cols),
    ]
    for _, label, err in methods:
        m = metrics(err, gt)
        lines.append(f"| {label} | " + " | ".join(f"{m[c]:.3f}" for c in cols) + " |")
    unc = np.mean([r["why_jd"].startswith("uncertain") for r in rows])
    tpp, tjd = np.median([r["t_pp"] for r in rows]), np.median([r["t_jd"] for r in rows])
    lines += [
        "",
        f"要確認(2つの推定が0.5°以上食い違い)の割合: {unc:.3f}",
        f"処理時間の中央値: 射影プロファイル {tpp:.3f} 秒、jdeskew {tjd:.3f} 秒(並列実行中の値)",
        "",
        "参考(jdeskew README 掲載、同じテストデータ): jdeskew 1500 は AED 0.09 / TOP80 0.05 / CE 0.78 / WE 1.13、"
        "LRDE-EPITA-a は AED 0.14 / CE 0.66。",
    ]
    open(a.out, "w").write("\n".join(lines) + "\n")
    print("\n".join(lines))


if __name__ == "__main__":
    main()
