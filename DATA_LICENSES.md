# データのライセンス

コード(`*.py`、`*.ts`、`*.mts`、`scripts/`)は [LICENSE](LICENSE) のとおり MIT。
以下のデータは、それぞれ元の文書のライセンスに従う。

## 本文コーパス `generator/corpus.json`

`generator/prep_corpus.py` で、Ubuntu / Debian のパッケージに入っている文書から段落を抜き出したもの。

| 部分 | 出典 | ライセンス |
|---|---|---|
| `ja` の一部 | GNOME ヘルプ日本語版(パッケージ `gnome-user-docs-ja`、<https://gitlab.gnome.org/GNOME/gnome-user-docs>)© 2010-2014 Shaun McCance ほか | [CC BY-SA 3.0](https://creativecommons.org/licenses/by-sa/3.0/) |
| `ja` の一部 | Debian Policy Manual 日本語訳(パッケージ `debian-policy`、<https://salsa.debian.org/dbnpolicy/policy>)© Ian Jackson, Christian Schwarz ほか Debian の貢献者 | GPL-2.0 以降 |
| `en` | fortunes(パッケージ `fortunes`、`fortunes-min`。BSD fortune(6) のデータ)© The Regents of the University of California ほか | BSD |

コーパスには段落単位の抜き出しを、元の文の順序を保たずに入れている。元の全文は上の出典から入手できる。

## 合成画像(`samples/`、Releases の `synth-*.zip`)

上のコーパスの文章を、次のフォントで描いた画像。文章部分には上の表のライセンスがそのまま及ぶ。

- Noto Serif CJK / Noto Sans CJK(SIL Open Font License 1.1)
- IPA明朝 / IPAゴシック(IPA フォントライセンス v1.0)
- Liberation Serif / Sans(SIL Open Font License 1.1)
- DejaVu Serif(Bitstream Vera ライセンス系の自由ライセンス)

図・写真・表はすべてプログラムで描いたもので、外部の画像は使っていない。正解ラベル(`labels.jsonl`)は乱数から作った値。

## DISE 2021

このリポジトリには入れていない。`scripts/download_dise.sh` で配布元(<https://zenodo.org/records/12570649>、CC BY 4.0。元データ DISEC 2013 / RDCL 2017 / RVL-CDIP のライセンスにも従う)から落とす。`results/dise_results_per_image.jsonl` には画像ファイル名と推定値だけを入れている。
