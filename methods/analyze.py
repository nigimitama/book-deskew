"""結果の集計。python analyze.py --data DIR --res results.jsonl [--md out.md]"""
import argparse
import json
import os
import sys

import numpy as np
import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import combine  # noqa: E402

METHODS = ["no_correction", "minarearect", "pypi_deskew", "imagemagick", "hough", "jdeskew", "pp_h", "pp_hv", "pp_hv2", "cc_nn",
           "bbox_linefit", "bbox_pp", "combo_classic", "combo_ocr", "combo_ocr_abstain", "tesseract"]
LABEL = {
    "no_correction": "補正しない",
    "minarearect": "minAreaRect(よくあるOpenCVレシピ)",
    "pypi_deskew": "deskew(PyPI, Hough)",
    "imagemagick": "ImageMagick -deskew",
    "hough": "確率的Hough(NDLOCR deskew_HT 風)",
    "jdeskew": "jdeskew(Fourier, DISE2021首位)",
    "pp_h": "射影プロファイル 横のみ(Leptonica相当)",
    "pp_hv": "射影プロファイル 縦横",
    "pp_hv2": "射影プロファイル 縦横+軸平行な細線除去",
    "cc_nn": "最近傍連結成分(docstrum)",
    "bbox_linefit": "OCR行bbox+RANSAC直線",
    "bbox_pp": "OCR行bboxマスク+射影",
    "combo_classic": "組合せ(OCRなし・不一致はjdeskew)",
    "combo_ocr": "組合せ(OCRあり・不一致はjdeskew)",
    "combo_ocr_abstain": "組合せ(OCRあり・不一致は回さない)",
    "tesseract": "Tesseract ベースライン(1/12標本)",
}


def load(data, res, extra=None):
    ext = {}
    for path in (extra or []):
        for line in open(path, encoding="utf-8"):
            x = json.loads(line)
            ext.setdefault(x["id"], {}).update(x)
    labels = {}
    for line in open(os.path.join(data, "labels.jsonl"), encoding="utf-8"):
        r = json.loads(line)
        labels[r["id"]] = r
    rows = []
    for line in open(res, encoding="utf-8"):
        r = json.loads(line)
        r.update(ext.get(r["id"], {}))
        lab = labels[r["id"]]
        r["no_correction"] = 0.0
        key = "pp_hv2" if "pp_hv2" in r else "pp_hv"
        r["combo_classic"], r["why_classic"] = combine.combine_classical(r, pp_key=key)
        r["combo_ocr"], r["why_ocr"] = combine.combine_with_ocr(r, pp_key=key)
        r["combo_ocr_abstain"], _ = combine.combine_with_ocr(r, pp_key=key, on_disagree="abstain")
        row = {"id": r["id"], "gt": lab["angle"], "lang": lab["lang"], "ptype": lab["ptype"], "skew_mode": lab["skew_mode"],
               "color": lab["color"], "why_ocr": r["why_ocr"], "why_classic": r["why_classic"],
               "abs_gt": abs(lab["angle"])}
        for m in METHODS:
            v = r.get(m, np.nan)
            row[m] = np.nan if v is None else v
            row["t_" + m] = r.get("t_" + m, np.nan)
        rows.append(row)
    return pd.DataFrame(rows)


def metrics(df, m):
    sub = df[~df[m].isna()] if m == "tesseract" else df
    est = sub[m].fillna(0.0)  # 推定できなかったら補正しない扱い
    err = (est - sub["gt"]).abs()
    return pd.Series({
        "n": len(sub),
        "AED": err.mean(),
        "median": err.median(),
        "TOP80": np.sort(err.values)[: int(len(err) * 0.8)].mean() if len(err) else np.nan,
        "CE<0.1": (err < 0.1).mean(),
        "<0.25": (err < 0.25).mean(),
        "<0.5": (err < 0.5).mean(),
        "fail>1": (err > 1).mean(),
        "worse": (err > sub["abs_gt"] + 0.1).mean(),  # 回さないより0.1度以上悪化
        "max": err.max(),
    })


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", required=True)
    ap.add_argument("--res", required=True)
    ap.add_argument("--md")
    ap.add_argument("--extra", nargs="*", help="追加の推定結果(rerun_pp.py の出力など)")
    a = ap.parse_args()
    df = load(a.data, a.res, a.extra)
    out = []
    pd.set_option("display.width", 250)
    pd.set_option("display.max_columns", 30)
    tab = pd.DataFrame({LABEL[m]: metrics(df, m) for m in METHODS}).T
    print(tab.round(3))
    out.append("## 全体\n\n" + tab.round(3).to_markdown())
    for key in ["lang", "ptype", "skew_mode", "color"]:
        t = pd.DataFrame({LABEL[m]: df.groupby(key).apply(lambda g: metrics(g, m)["<0.25"]) for m in METHODS if m != "tesseract"}).T
        print("\n== <0.25度 の割合 by", key)
        print(t.round(2))
        out.append(f"\n## 誤差0.25度未満の割合({key}別)\n\n" + t.round(2).to_markdown())
        t = pd.DataFrame({LABEL[m]: df.groupby(key).apply(lambda g: metrics(g, m)["worse"]) for m in METHODS if m != "tesseract"}).T
        out.append(f"\n## 回さないより悪化した割合({key}別)\n\n" + t.round(2).to_markdown())
    # 角度の大きさ別
    bins = pd.cut(df["abs_gt"], [-0.01, 0.0001, 0.5, 3, 8, 16], labels=["0", "0-0.5", "0.5-3", "3-8", "8-15"])
    t = pd.DataFrame({LABEL[m]: df.groupby(bins, observed=True).apply(lambda g: metrics(g, m)["<0.25"]) for m in METHODS if m != "tesseract"}).T
    print("\n== by |angle|")
    print(t.round(2))
    out.append("\n## 誤差0.25度未満の割合(正解角度の大きさ別)\n\n" + t.round(2).to_markdown())
    print(df["why_ocr"].value_counts())
    out.append("\n## 組合せ(OCRあり)の判断の内訳\n\n" + df["why_ocr"].value_counts().to_frame().to_markdown())
    if a.md:
        open(a.md, "w", encoding="utf-8").write("\n".join(out) + "\n")
    df.to_csv(os.path.splitext(a.md or a.res)[0] + "_per_page.csv", index=False)


if __name__ == "__main__":
    main()
