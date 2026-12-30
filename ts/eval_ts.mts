// TypeScript 版の評価。node --experimental-strip-types eval_ts.mts DATA_DIR OUT.jsonl [START] [STEP] [--rotcheck]
// JPEG の読み込みには jpeg-js を使う(評価専用。アプリでは decodeImage を使う)。
// jpeg-js は npm install jpeg-js したディレクトリ(既定はカレント、JPEGJS_DIR で変更)から読む。
import { createRequire } from 'node:module'
import { readFileSync, appendFileSync, writeFileSync } from 'node:fs'
import { estimateSkew } from './estimateSkew.ts'
import { deskewImage } from './rotateImage.ts'

const require = createRequire((process.env.JPEGJS_DIR ?? process.cwd()) + '/')
const jpeg = require('jpeg-js')
const [data, out, start = '0', step = '1', flag] = process.argv.slice(2)
const labels = readFileSync(`${data}/labels.jsonl`, 'utf8').trim().split('\n').map((l) => JSON.parse(l))
writeFileSync(out, '')
for (let i = Number(start); i < labels.length; i += Number(step)) {
  const r = labels[i]
  const img = jpeg.decode(readFileSync(`${data}/${r.file}`), { useTArray: true, maxMemoryUsageInMB: 2048 })
  const t0 = performance.now()
  const res = estimateSkew(img)
  const dt = performance.now() - t0
  const row: Record<string, unknown> = { id: r.id, ts: res.angle, ts_uncertain: res.uncertain, ts_source: res.source,
    ts_pp: res.details.pp.angle, ts_pp_conf: res.details.pp.confidence, ts_pp_other: res.details.ppOther.angle,
    ts_fourier: res.details.fourier, t_ts: dt / 1000 }
  if (flag === '--rotcheck') {
    const fixed = deskewImage(img, r.angle) // 正解角度で直したら、推定は0付近になるはず
    row.ts_after_gt_fix = estimateSkew(fixed).details.pp.angle
  }
  appendFileSync(out, JSON.stringify(row) + '\n')
}
