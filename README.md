# book-deskew

スキャンした本のページの傾き(数度以内の小さな傾き)を推定・補正する手法と、その評価一式。
日本語の縦書き・横書きと英語を対象に、[ebook-maker](https://github.com/nigimitama/ebook-maker) に組み込むために作った。

- **合成データ生成器**:傾きの正解つきで、書籍らしいページ(本文・図版・章扉・目次など)をスキャン風に作る(`generator/`)
- **推定手法**:縦横両方向の射影プロファイルとフーリエ法(jdeskew)の組み合わせ。Python 版(`methods/`)と依存なしの TypeScript 版(`ts/`)
- **評価**:合成データ(開発 360 枚・テスト 1800 枚)と、実スキャンの DISE 2021(テスト 1491 枚)

## 結論

- **日本語(縦書き・横書き)の書籍ページで、傾きの正解つきの公開データセットは見つからなかった。** 英語中心の DISEC 2013 / DISE 2021 はあるが、縦書きや章扉・図版ページの多い「本」の分布とは違う。そこで書籍らしいページの合成データ生成器を作り、開発用 360 枚・テスト用 1800 枚で評価した。
- **推奨は「縦横両方向の射影プロファイル」と「フーリエ法(jdeskew)」の組み合わせ。** 2つが 0.5° 以内で一致すればプロファイルの値を使い、一致しなければ「要確認」にする。テスト 1800 枚で、誤差 0.25° 未満が 95.7%、1° を超える大外しが 0.4%。単独で最良だった jdeskew(大外し 0.6%、0.25° 未満 93.6%)や Leptonica 相当(0.25° 未満 91.5%)より良い。
- **実スキャン(DISE 2021 のテスト 1491 枚、英語中心)でも推奨手法が一番よかった**。誤差の平均 0.083°、0.1° 以内 79%、0.25° 未満 93.2%、1° を超える大外し 0.2%(3枚)。jdeskew の公式の数字(長辺1500で平均 0.09°、0.1° 以内 78%)と同じくらい。
- **OCR の行 bbox を足しても良くならなかった。** 単独では 0.25° 未満 87〜89% で、組み合わせに入れても変わらない。行検出(DEIM)は1ページ約2秒かかるので、deskew のためだけに使う理由はない。むしろ、傾きを直してから OCR にかけるほうがよい。
- **ブラウザで動く TypeScript 版を書いた**(`ts/estimateSkew.ts`、依存なし)。テスト 1800 枚で Python 版とほぼ同じ精度(0.25° 未満 95.4%、大外し 0.6%)。Node で1ページ約0.6秒。

## 使い方

### 準備

Python 3.10 以降で:

```bash
pip install -r requirements.txt
```

合成データを自分で作る場合は、フォントも必要(Ubuntu / Debian):

```bash
sudo apt install fonts-noto-cjk fonts-noto-cjk-extra fonts-ipafont-mincho fonts-ipafont-gothic fonts-liberation fonts-dejavu-core
```

### 合成データを手に入れる

どちらか一方でよい。

1. **Releases から落とす**:[`data-v1`](https://github.com/nigimitama/book-deskew/releases/tag/data-v1) に `synth-test-seed0.zip`(テスト 1800 枚)と `synth-dev-seed1.zip`(開発 360 枚)がある。

   ```bash
   mkdir -p data && cd data
   for f in synth-test-seed0.zip synth-dev-seed1.zip; do
     curl -LO https://github.com/nigimitama/book-deskew/releases/download/data-v1/$f && unzip -q -o $f
   done
   ```

   `SHA256SUMS` も同じ場所にある。

2. **シードから作り直す**:

   ```bash
   python generator/bookgen.py --out data/test --n 1800 --seed 0 --workers 4
   python generator/bookgen.py --out data/dev  --n 360  --seed 1 --workers 4
   ```

   1800 枚で 4 並列 4 分ほど。正解角(`labels.jsonl` の `angle`)は乱数だけで決まるので、どの環境でも同じになる。画像の画素は OpenCV・Pillow・フォントの版で変わりうるので、Ubuntu 24.04 の上記フォントと `requirements.txt` の版(Python 3.13)で作ると `results/` の評価に使った画像とバイト単位で一致する。確かめるには:

   ```bash
   (cd data/test && sha256sum --quiet -c ../../generator/checksums/test-seed0.sha256)
   (cd data/dev  && sha256sum --quiet -c ../../generator/checksums/dev-seed1.sha256)
   sha256sum -c generator/checksums/fonts.sha256   # フォントファイルが同じか
   ```

どちらも `DIR/images/*.jpg` と `DIR/labels.jsonl`(1行1ページ。`angle` は度で、内容が反時計回りに回っている向きが正。補正は `-angle` 回転)になる。

### Releases の作り方(メンテナー向け)

Releases の zip は GitHub Actions のワークフロー `.github/workflows/release-data.yml` で作る。Actions タブの「Release synthetic data」→「Run workflow」でタグ(既定 `data-v1`)を指定して実行すると、Ubuntu 24.04 上でフォントと Python パッケージを入れ、画像をシードから作り直し、記録済みのチェックサム(`generator/checksums/`)と推定値(`results/test_pp2.jsonl`)が一致することを確かめてから、zip と `SHA256SUMS` をそのタグのリリースに添付する(リリースが無ければ作り、あれば同名のファイルを置き換える)。一致しないときは添付せずに止まる。

### 評価する

推奨手法だけの軽い評価(OCR モデル不要):

```bash
python methods/eval_synth.py data/test --out test_eval.md --compare results/test_pp2.jsonl
```

全推定器の比較(`results/test_results.md` を作ったもの)。OCR の行検出に NDLOCR-Lite の DEIM モデル(`deim-s-1024x1024.onnx`、環境変数 `DEIM_MODEL` で場所を指定)、ImageMagick、PyPI の `deskew` が要る:

```bash
python methods/run_eval.py --data data/test --out test_raw.jsonl --workers 4
python methods/rerun_pp.py data/test test_pp2.jsonl 4
python methods/analyze.py --data data/test --res test_raw.jsonl --md test_results.md
```

TypeScript 版(Node 22 以降):

```bash
npm install jpeg-js
node --experimental-strip-types ts/eval_ts.mts data/test test_ts.jsonl
```

### DISE 2021(実スキャン)で確かめる

データはこのリポジトリに入れていない。配布元から落として展開する(1.7GB):

```bash
bash scripts/download_dise.sh data/dise
python methods/eval_dise.py data/dise/dise2021_15/dise2021_test --out dise_results.md
```

## 評価結果(合成テスト 1800 枚、`results/test_results.md`)

指標:AED は平均誤差。「悪化」は、補正後の誤差が「回さない」より 0.1° 以上大きいページの割合。

| 手法 | 平均誤差 | 誤差 0.1° 未満 | 0.25° 未満 | 1° 超の大外し | 回さないより悪化 |
|---|---|---|---|---|---|
| 補正しない | 2.28° | 13.6% | 19.7% | 60.9% | 0% |
| minAreaRect(よくある OpenCV のレシピ) | 2.06° | 41.4% | 52.3% | 35.3% | 26.5% |
| deskew(PyPI) | 0.36° | 35.2% | 78.4% | 3.1% | 3.3% |
| ImageMagick `-deskew` | 0.72° | 74.0% | 83.6% | 11.4% | 5.9% |
| Hough(NDLOCR deskew_HT 風) | 0.65° | 46.2% | 69.9% | 13.4% | 2.7% |
| jdeskew(フーリエ) | 0.11° | 72.2% | 93.6% | 0.6% | 3.4% |
| 射影プロファイル 横のみ(Leptonica 相当) | 0.16° | 84.3% | 91.5% | 2.9% | 2.8% |
| 射影プロファイル 縦横 | 0.13° | 88.1% | 93.8% | 2.2% | 2.6% |
| 最近傍連結成分(docstrum) | 1.57° | 19.7% | 44.1% | 17.4% | 23.7% |
| OCR 行 bbox + RANSAC 直線 | 0.35° | 74.2% | 87.2% | 8.0% | 3.4% |
| OCR 行 bbox のマスク + 射影 | 0.29° | 83.7% | 89.0% | 7.4% | 1.6% |
| **組み合わせ(OCR なし)= 推奨** | **0.054°** | **89.8%** | **95.7%** | **0.4%** | **1.5%** |
| 組み合わせ(OCR あり) | 0.057° | 89.8% | 95.6% | 0.7% | 1.4% |
| 組み合わせ(一致しないときは回さない) | 0.095° | 88.6% | 94.3% | 1.8% | 1.2% |
| **TypeScript 版(推奨の移植)** | **0.058°** | **88.7%** | **95.4%** | **0.6%** | **1.4%** |

- Tesseract の行のベースラインから角度を取る方法は、ほぼ使えなかった(Tesseract が内部で先に傾きを直してから行を出すため、と考えている)。
- 言語別の 0.25° 未満(推奨):英語 99%、日本語横書き 97%、**日本語縦書き 91%**。ページ別では本文・表・2段組・図は 99〜100%、**見出しだけの章扉 77%**、全面写真 90%、文字の少ないページ 90%。文字の少ない縦書きのページが一番難しい。
- 単独の手法の比較では、**縦書きに対応させた射影プロファイル**が Leptonica 相当(横のみ)より縦書きで 0.82 → 0.89 に上がる。
- 開発データでの調整は、組み合わせの「一致」とみなす幅(0.5°)と、スキャナの筋を消す処理だけ。テストデータは最後に1回だけ評価した。
- 処理時間(1 プロセス、開発データの中央値):射影プロファイル 0.06 秒、jdeskew 0.07 秒(いずれも Python + OpenCV)、ImageMagick 0.43 秒、OCR の行検出 2.1 秒。TypeScript 版は Node で 1 ページ 0.6 秒(射影 0.4 秒+フーリエ 0.25 秒)。

参考:DISEC 2013 の上位手法は CE 77%(データが違うので直接は比べられない)。

## 実スキャンでの確認(DISE 2021、`results/dise_results.md`)

DISE 2021 の ±15° 版(Zenodo レコード 12570649、`dise2021_15.zip` 1.7GB、CC BY 4.0。元の DISEC 2013 / RDCL 2017 / RVL-CDIP のライセンスにも従う)のテスト 1491 枚で、合成データで決めた設定を変えずに評価した。画像は中央値で 904×1097 px と小さめ。

| 手法 | 平均誤差 | 上位80%の平均 | 0.1°以内 | 0.25°未満 | 0.5°未満 | 1°超 | 最悪 |
|---|---|---|---|---|---|---|---|
| 補正しない | 7.97 | 6.52 | 0% | 1.3% | 2.7% | 94.2% | 14.8 |
| 射影プロファイル 縦横 | 0.091 | 0.030 | 79.1% | 92.3% | 96.8% | 0.4% | 7.0 |
| jdeskew(長辺1500) | 0.131 | 0.080 | 55.0% | 90.6% | 98.3% | 0.2% | 14.6 |
| **組み合わせ(不一致はフーリエ)=推奨** | **0.083** | **0.030** | **79.2%** | **93.2%** | **98.2%** | **0.2%** | 14.6 |
| 組み合わせ(不一致は回さない) | 0.266 | 0.031 | 78.5% | 92.0% | 96.8% | 2.1% | 14.6 |

- 推奨手法は jdeskew の README に載っている DISE 2021 の数字(15°版か45°版かは書かれていない)(長辺1500で平均 0.09°、上位80% 0.05°、0.1° 以内 78%、最悪 1.13°)と同じくらいで、DISEC 2013 の優勝手法 LRDE-EPITA-a(平均 0.14°、0.1° 以内 66%)よりよい。
- 2つの推定が一致したページ(97.8%)の平均誤差は 0.068°、1° を超えたのは1枚だけ。要確認は 2.2%(33枚)で、そのうちフーリエの値で 0.5° 未満に収まったのは 64%(プロファイルなら 39%)。「不一致はフーリエで回す」という決定は実データでも妥当。
- 最悪の1枚(14.6°ずれ)は手描きの漫画(コマ割りと吹き出しのページ)で、プロファイルは正しく 14.95° と出したが、jdeskew が 0° を返して不一致になり、フーリエ側を採った。要確認の印が付くので、手で直せる。
- **合成データとの違い**:推奨手法の平均誤差は合成 0.054° に対し実スキャン 0.083°、0.1° 以内は 89.8% → 79.2%、0.25° 未満は 95.7% → 93.2% と、実スキャンのほうが少し粗い。一方、1° を超える大外しは合成 0.4%、実スキャン 0.2% でほぼ同じ。実スキャンのにじみ・2値化・写真で細かい精度は落ちるが、大きく外す失敗は増えていない。DISE には合成データで一番難しかった縦書きや見出しだけの章扉がないので、日本語縦書きの実スキャンでの確認はまだない。
- 単独の jdeskew は、私たちの呼び方(長辺1500、角度の上限 15°)だと README の値より悪かった(0.1° 以内 55% 対 78%)。DISE の画像は長辺1100px前後なので1500への拡大が効いている可能性があるが、原因は確かめていない。組み合わせではプロファイルの値を優先するので、推奨手法の結果には大きく響かない。
- 漫画のページは本でもありうるので、要確認の一覧で目に付くようにしておく価値がある。

## 推奨アルゴリズム(`ts/estimateSkew.ts`、`methods/estimators.py` + `methods/combine.py`)

1. 長辺 1200px に縮小 → 背景で割って照明むらをならし大津で2値化 → 紙の外の暗い部分を除く → 文字くらいの大きさの連結成分だけ残す → 画像の軸にぴったり平行な細く長い線(スキャナの筋)と縁の帯を消す。
2. 残った黒画素で、±15° を 0.5° 刻み → 0.05° 刻みで、行方向(横書き)と列方向(縦書き)の両方の射影プロファイル(Postl のスコア)を調べ、鋭いほうの向きを採る。
3. 長辺 1024px でフーリエ法(jdeskew と同じ。FFT の大きさは2のべき乗)。
4. 2 と 3 が 0.5° 以内なら 2 の値。2 の「もう一方の向き」と 3 が一致すればその値。どちらでもなければ「要確認」の印を付けたうえで 3 の値で回す(`onDisagree: 'fourier'`、既定値)。テストで要確認になったのは 3.7%。

TypeScript 版の使い方:

```ts
import { estimateSkew } from './estimateSkew'
import { deskewImage } from './rotateImage'

const res = estimateSkew(imageData)          // { angle, uncertain, source, details }
const fixed = deskewImage(imageData, res.angle)
```

## 合成データの中身(`generator/`)

- `bookgen.py`:書籍ページを描いて、スキャンらしく傾けて汚す。
  - 言語:日本語縦書き・日本語横書き・英語を 1/3 ずつ。縦書きは約物の回転・位置ずらし、ルビ、ぶら下げ、柱・ノンブルつき。
  - ページの種類(割合):本文 24%、図や写真入り 16%、表 8%、章の扉(凝った見出し+本文)14%、見出しだけの章扉 6%、文字の少ないページ 10%、全面写真 7%、目次 7%、2段組 8%。
  - 判型:文庫・新書・B6・A5・英語のペーパーバック 2 種。200〜300 dpi。
  - スキャンらしさ:中身だけが傾く/紙ごと傾く(暗い背景・明るい背景)、裏写り、紙のうねり、紙の色と地合い、照明むら、のどの影、ゴミ、スキャナの筋(5%)、ぼけ、ノイズ、JPEG。カラー・グレー・白黒。
  - 角度:0° が 8%、0〜0.5° が 22%、0.5〜3° が 50%、3〜8° が 15%、8〜15° が 5%。符号はランダム。
- 本文テキストは自由ライセンスの文書(GNOME ヘルプの日本語版と Debian Policy の日本語訳、英語は fortunes)から `prep_corpus.py` で作った `corpus.json`。フォントは Noto CJK・IPA・Liberation・DejaVu。ライセンスは [DATA_LICENSES.md](DATA_LICENSES.md)。
- 見本:`samples/`(開発データから 12 枚と正解、一覧画像 `overview.jpg`)。
- 限界:文章は技術文書で、小説の地の文や漢文、手書きの書き込みはない。図は手続き的に描いたもので、本物の写真ではない。のど元の大きな湾曲(厚い本を開いて撮ったような歪み)は入れていない。

## 先行研究・公開データ

| 名前 | 内容 | 使えるか |
|---|---|---|
| [DISEC 2013](https://doi.org/10.1109/ICDAR.2013.291)(ICDAR の傾き推定コンテスト) | 175 文書を回転させた 1550 枚、±15°。多言語で、縦書きも一部含む。指標 AED・TOP80・CE(誤差0.1°未満の割合)はここが元。 | 評価指標はそのまま借りた。データは本の分布と違う |
| [Fabrizio, ICIP 2014](https://www.lre.epita.fr/dload/papers/fabrizio.14.icip.pdf)(LRDE-EPITA) | KNN でまとめた領域の凸包にフーリエ変換。DISEC 2013 で首位(AED 0.072°, CE 77.5%) | 遅い(O(n²))のでブラウザ向きでない |
| [DISE 2021](https://zenodo.org/records/12570649) と [jdeskew](https://arxiv.org/abs/2603.05942)(Pham ら) | DISEC・RDCL・RVL-CDIP から作った ±15°(開発3399/テスト1491枚)と ±45°のデータ。CC BY 4.0(元データのライセンスにも従う)。jdeskew はフーリエ振幅の放射投影で、MIT ライセンス | 手法は比較対象と2つ目の推定器に採用。データは英語文書が中心 |
| [Bao ら, Sensors 2022](https://pmc.ncbi.nlm.nih.gov/articles/PMC9610931/) | ページを文章・表・複雑の3種に分けて手法を切り替える | 「ページの種類で得意な手法が違う」という点は本評価でも同じ |
| [Leptonica の傾き測定](https://tpgit.github.io/UnOfficialLeptDocs/leptonica/skew-measurement.html)(Postl の方法) | 角度を変えた射影の「隣接行の差の二乗和」が最大になる角度。4倍縮小で約0.05°の精度。Tesseract が使う | 本命の手法の土台。横書き前提なので縦にも拡張した |
| [NDLOCR の deskew_HT](https://huggingface.co/spaces/tomofi/NDLOCR/blob/bf5361b59aaf82eafc02ef19be292a359a98f61d/src/deskew_HT/README.md) | 直線検出(Hough)で傾きを推定。既定は ±4°、0.5°刻み。CC BY 4.0 | 比較対象に入れた(Hough 風の実装) |
| [Synth-JDoc](https://arxiv.org/pdf/2608.28248) | 日本語の合成文書 17,970 枚。縦書き・多段組あり。回転は「ノイズ」としてかけていて、角度の正解は公開していない | 傾きの評価には使えない |

## ebook-maker への組み込み案

今のコードでは、自動補正は `autoAdjustAllPages`(サムネイルで明るさ・コントラストを推定)、書き出しは Worker の `applyAdjustment`、OCR は**加工前の原本**を `ocrWorker` に渡している。

1. `src/lib/deskew/estimateSkew.ts` と `rotateImage.ts` を置く(`ts/` の2ファイルをほぼそのまま。純粋関数なので vitest で単体テストできる)。
2. `AdjustmentParams` に `rotation?: number`(打ち消す傾き、度。未指定は 0)と `rotationUncertain?: boolean` を足す。旧データは未指定で今と同じ動き。
3. 推定は `PREVIEW_MAX_EDGE`(1200px)の縮小画像で十分(推定器が内部で 1200px にするため、精度は同じ)。サムネイル(320px)では足りない。別の「傾きを自動補正」ボタンで全ページを一括推定する(`autoAdjustAllPages` と同じく一括前のスナップショットで元に戻せるようにする)。重いので Worker で回すのがよい(300 ページで単純計算 3 分、Worker 4 本なら 1 分弱)。
4. `applyAdjustment` の先頭(リサイズ前)で `deskewImage(image, rotation)` をかける。空いた角は紙の色で埋める(大きさは変えない)。プレビュー・ZoomModal・書き出しが同じ関数を通るので、それだけで全部に効く。ページ一覧のサムネイルは CSS の `transform: rotate(...)` で見た目を合わせられる。
5. 要確認のページには一覧で印を出し、調整画面に「傾き」スライダー(0.05° 刻み程度)を置いて手で直せるようにする。
6. OCR には傾きを直した画像を渡す。今は `useOcr` の `processPage` が原本の blob をそのまま `recognizePage` に渡しているので、ページに `rotation` があればデコード → `deskewImage` → 再エンコードしてから渡す。
   - OCR の座標(`src/lib/ocr/types.ts` の `Box`、今は「原本画像のpx座標」)は補正後の画像の座標になる。`OcrResult` に使った角度(例:`rotation?: number`)を持たせ、オーバーレイは補正後のプレビューに重ねる。
   - OCR のあとで角度を変えたら、結果の角度とページの角度が食い違うので「OCR が古い」と分かる。再実行を促すか、小さい角度なら行の矩形を中心まわりに回して付け替える(手で直した行 `edited` を消さないため)。
   - 傾き補正のボタンは OCR より先に押す流れを想定する。

## ファイル

- `generator/`:合成データ生成器(`bookgen.py`)、本文コーパス(`corpus.json`)とその作成スクリプト(`prep_corpus.py`)。
- `methods/`:Python の推定器(`estimators.py`)、組み合わせ(`combine.py`)、評価(`eval_synth.py`、`run_eval.py`、`rerun_pp.py`、DISE 2021 用の `eval_dise.py`)、集計(`analyze.py`)、時間計測(`bench.py`)。
- `ts/`:TypeScript 版(`estimateSkew.ts`、`rotateImage.ts`)と評価用スクリプト(`eval_ts.mts`)。
- `results/`:テスト・開発データの集計表(`*_results.md`)とページごとの結果(CSV・jsonl)、DISE 2021 の集計(`dise_results.md`、`dise_results_per_image.jsonl`)、TypeScript 版の集計(`test_ts_summary.json`)。
- `samples/`:合成データの見本。
- `scripts/`:DISE 2021 のダウンロード。
- `.github/workflows/release-data.yml`:合成データを作り直して Releases に添付するワークフロー。`generator/checksums/` はその照合に使う画像とフォントのチェックサム。

## ライセンス

コードは MIT([LICENSE](LICENSE))。本文コーパス `corpus.json` と、それを描いた合成画像(`samples/` と Releases の zip)は元の文書のライセンスに従う([DATA_LICENSES.md](DATA_LICENSES.md))。
