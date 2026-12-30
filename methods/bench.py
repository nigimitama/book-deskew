# 1プロセスで各手法の処理時間を測る(並列評価の時間は取り合いで膨らむため)
# 使い方: python bench.py data/dev
import os, sys, json, time, statistics; sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import estimators as E, cv2
DATA = sys.argv[1] if len(sys.argv) > 1 else 'data/dev'
L=[json.loads(l) for l in open(os.path.join(DATA, 'labels.jsonl'))][::12]
fns={'pp_hv2':lambda im:E.est_pp(im),'jdeskew1500':E.est_jdeskew,'pypi_deskew':E.est_pypi_deskew,'hough':E.est_hough_lines,'minarearect':E.est_minarearect,'imagemagick':E.est_imagemagick,'cc_nn':E.est_cc_nn}
sess=None
T={k:[] for k in fns}; T['deim_detect']=[]
for r in L:
    im=cv2.imread(os.path.join(DATA, r['file']))
    for k,f in fns.items():
        t=time.time(); f(im); T[k].append(time.time()-t)
    t=time.time(); E.detect_lines(im); T['deim_detect'].append(time.time()-t)
print(json.dumps({k:round(statistics.median(v),3) for k,v in T.items()}))
