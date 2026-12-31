合成データ(書籍風ページ、傾きの正解つき)。GitHub Actions(`.github/workflows/release-data.yml`)で `generator/bookgen.py` をシード固定で作り直し、`results/` の評価に使った画像とバイト単位で一致することを確かめてから添付している。

- `synth-test-seed0.zip`:テスト用 1800 枚(`--n 1800 --seed 0`)
- `synth-dev-seed1.zip`:開発用 360 枚(`--n 360 --seed 1`)
- `SHA256SUMS`:上の2つのチェックサム

展開すると `test/` `dev/` に `images/*.jpg` と `labels.jsonl` が入る。画像に描いた本文は GNOME ヘルプ日本語版(CC BY-SA 3.0)、Debian Policy 日本語訳(GPL-2.0 以降)、fortunes(BSD)から取っている。詳しくは各 zip 内とリポジトリの `DATA_LICENSES.md`。
