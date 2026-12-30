# 細線除去つき射影プロファイル(pp_hv2)だけを計算し直す。python rerun_pp.py DATA_DIR OUT.jsonl [WORKERS]
import sys, json, time, os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import estimators as E, cv2
from multiprocessing import Pool
data, out = sys.argv[1], sys.argv[2]
L=[json.loads(l) for l in open(f'{data}/labels.jsonl')]
def f(r):
    img=cv2.imread(f"{data}/{r['file']}")
    t=time.time(); a,info=E.est_pp(img,return_info=True); dt=time.time()-t
    info['all']={k:list(v) for k,v in info.get('all',{}).items()}
    return {'id':r['id'],'pp_hv2':a,'pp_hv2_info':info,'t_pp_hv2':dt}
with Pool(int(sys.argv[3]) if len(sys.argv)>3 else 2) as p, open(out,'w') as fo:
    for x in p.imap_unordered(f,L,chunksize=4): fo.write(json.dumps(x)+'\n')
