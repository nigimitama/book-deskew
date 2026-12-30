"""複数の推定結果を組み合わせる。run_eval.py の出力1行(dict)を受けて (角度, 理由) を返す。

方針(書籍の一括処理向け):
- 間違った方向に回すと、回さないより悪い。自信がないときは 0 を返して「補正しない」(棄権)。
- 主役は縦横両方向の射影プロファイル(pp)。精度が高い(誤差0.1°以内が約9割)。
- ppの弱点(スキャナの筋・のどの影・図の多いページで、別の方向や0°に引っ張られる)は、
  性質の違う推定器(jdeskew: フーリエ、OCR行bbox)との一致で見抜く。
- 一致しないときは、行bboxの手法どうしの一致があればそれを使う。
- それでも決まらないページ(開発データで約4%)は「要確認」。on_disagree で扱いを選ぶ:
  "jd" = jdeskew の値を使う(大外しが減る。回さないより悪くなる率は少し増える)
  "abstain" = 回さない(悪化はほぼゼロ。その代わり大きく傾いたページが残る)
  どちらでも UI で「要確認」の印をつけ、手で直せるようにするのがよい。
"""


def agree(a, b, tol):
    return a is not None and b is not None and abs(a - b) <= tol


def _pp(r, key):
    info = r.get(key + "_info") or {}
    best = r.get(key)
    allv = info.get("all") or {}
    other = None
    for ax, v in allv.items():
        if ax != info.get("axis"):
            other = v[0]
    return best, other, info.get("conf", 0.0)


def combine_classical(r, tol=0.5, pp_key="pp_hv", on_disagree="jd"):
    """OCRなし: pp(縦横) と jdeskew の一致で決める。"""
    pp, other, conf = _pp(r, pp_key)
    jd = r.get("jdeskew")
    if pp is None:
        return 0.0, "none"
    if agree(pp, jd, tol):
        return pp, "pp=jd"
    if agree(other, jd, tol):
        return other, "pp_other=jd"
    return _disagree(jd, on_disagree)


def _disagree(jd, on_disagree):
    if on_disagree == "jd" and jd is not None:
        return jd, "uncertain:jd"
    return 0.0, "uncertain:abstain"


def combine_with_ocr(r, tol=0.5, min_lines=3, pp_key="pp_hv", on_disagree="jd"):
    """OCRの行bboxも使える場合。"""
    a, why = combine_classical(r, tol=tol, pp_key=pp_key, on_disagree="abstain")
    if not why.startswith("uncertain"):
        return a, why
    pp, other, conf = _pp(r, pp_key)
    jd = r.get("jdeskew")
    n = (r.get("bbox_pp_info") or {}).get("n", 0)
    if n < min_lines:
        return _disagree(jd, on_disagree)
    bpp, bfit = r.get("bbox_pp"), r.get("bbox_linefit")
    if agree(bpp, bfit, tol):
        return bpp, "bpp=bfit"
    for name, v in (("pp", pp), ("pp_other", other), ("jd", jd)):
        if agree(bpp, v, tol):
            return bpp, "bpp=" + name
        if agree(bfit, v, tol):
            return bfit, "bfit=" + name
    return _disagree(jd, on_disagree)
