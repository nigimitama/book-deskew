"""合成データ(bookgen.py の出力)で、推奨手法(射影プロファイル縦横 × jdeskew の組み合わせ)だけを評価する。

OCR モデルも tesseract も要らない軽い評価。全推定器の比較は run_eval.py + analyze.py。

使い方:
  python eval_synth.py data/test [--out synth_results.md] [--workers 4] [--compare results/test_pp2.jsonl [--strict]]

--compare には results/ にある元の評価結果(test_pp2.jsonl / dev は無し)を渡すと、
作り直した画像で射影プロファイルの値が元と一致するかを確かめる。
"""
import argparse
import json
import os
import sys
from collections import defaultdict
from multiprocessing import Pool

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from eval_dise import metrics, work as _work  # noqa: E402

COLS = ["AED", "TOP80", "CE(<=0.1)", "<0.25", "<0.5", "fail(>1)", "worse", "WE"]


def work(args):
    data, rec = args
    r = _work(os.path.join(data, rec["file"]))
    r.update(id=rec["id"], gt=rec["angle"], lang=rec["lang"], ptype=rec["ptype"])
    return r


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("data_dir")
    ap.add_argument("--out", default="synth_results.md")
    ap.add_argument("--workers", type=int, default=max(1, (os.cpu_count() or 2) - 1))
    ap.add_argument("--compare", default="")
    ap.add_argument("--strict", action="store_true", help="--compare で1枚でも 0.01° を超えて違えば終了コード 1")
    a = ap.parse_args()
    recs = [json.loads(line) for line in open(os.path.join(a.data_dir, "labels.jsonl"), encoding="utf-8")]
    with Pool(a.workers) as pool:
        rows = [r for r in pool.imap_unordered(work, [(a.data_dir, x) for x in recs], chunksize=4) if "error" not in r]
    rows.sort(key=lambda r: r["id"])
    os.makedirs(os.path.dirname(os.path.abspath(a.out)), exist_ok=True)
    base = os.path.splitext(a.out)[0]
    with open(base + "_per_page.jsonl", "w") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")

    gt = [r["gt"] for r in rows]
    methods = [
        ("補正しない", [abs(g) for g in gt]),
        ("射影プロファイル 縦横(+細線除去)", [abs(r["pp_hv2"] - r["gt"]) for r in rows]),
        ("jdeskew(長辺1500)", [abs(r["jdeskew"] - r["gt"]) for r in rows]),
        ("組み合わせ(不一致はフーリエ)=推奨", [abs(r["combo_jd"] - r["gt"]) for r in rows]),
        ("組み合わせ(不一致は回さない)", [abs(r["combo_abstain"] - r["gt"]) for r in rows]),
    ]
    lines = [f"# 合成データ {len(rows)} 枚での評価({a.data_dir})", "",
             "| 手法 | " + " | ".join(COLS) + " |", "|---|" + "---|" * len(COLS)]
    for label, err in methods:
        m = metrics(err, gt)
        lines.append(f"| {label} | " + " | ".join(f"{m[c]:.3f}" for c in COLS) + " |")
    lines += ["", "推奨手法の言語別:", "", "| 言語 | n | AED | <0.25 | fail(>1) |", "|---|---|---|---|---|"]
    by = defaultdict(list)
    for r in rows:
        by[r["lang"]].append(r)
    for lang, rs in sorted(by.items()):
        m = metrics([abs(r["combo_jd"] - r["gt"]) for r in rs], [r["gt"] for r in rs])
        lines.append(f"| {lang} | {m['n']} | {m['AED']:.3f} | {m['<0.25']:.3f} | {m['fail(>1)']:.3f} |")
    unc = np.mean([r["why_jd"].startswith("uncertain") for r in rows])
    lines += ["", f"要確認(2つの推定が0.5°以上食い違い)の割合: {unc:.3f}"]

    if a.compare:
        ref = {}
        for line in open(a.compare):
            x = json.loads(line)
            ref[x["id"]] = x
        d = np.array([abs(r["pp_hv2"] - ref[r["id"]]["pp_hv2"]) for r in rows if r["id"] in ref])
        lines += ["", f"元の評価結果({os.path.basename(a.compare)})との比較: {len(d)} 枚、"
                  f"射影プロファイルの値が 0.01° 以内で一致 {np.mean(d <= 0.01):.3f}、差の最大 {d.max():.3f}°"]
    open(a.out, "w").write("\n".join(lines) + "\n")
    print("\n".join(lines))
    if a.compare and a.strict and not np.all(d <= 0.01):
        sys.exit(1)


if __name__ == "__main__":
    main()
