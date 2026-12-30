# corpus.json を作り直す(Ubuntu/Debian で gnome-user-docs-ja, debian-policy, fortunes を apt で入れてから)。
# python prep_corpus.py [OUT.json]
import re, glob, html, json, random, sys
from xml.etree import ElementTree as ET
ja=[]
for f in glob.glob('/usr/share/help/ja/gnome-help/*.page'):
    try:
        t=ET.parse(f).getroot()
    except Exception: continue
    for el in t.iter():
        if el.tag.endswith('}p'):
            s=''.join(el.itertext()).strip()
            s=re.sub(r'\s+','',s)
            if len(s)>=15 and re.search(r'[ぁ-ん]',s) and not re.search(r'[A-Za-z]{6,}',s):
                ja.append(s)
for f in glob.glob('/usr/share/doc/debian-policy/ja/policy.html/_sources/*.txt'):
    for para in open(f,encoding='utf-8').read().split('\n\n'):
        s=re.sub(r'\s+','',para)
        s=re.sub(r'[`*:_]','',s)
        if len(s)>=20 and re.search(r'[ぁ-ん]',s) and len(re.findall(r'[A-Za-z]',s))<len(s)*0.15:
            ja.append(s)
en=[]
for f in ['literature','wisdom','people','education','science','definitions','humorists','work','art','computers']:
    try: txt=open('/usr/share/games/fortunes/'+f,encoding='utf-8',errors='ignore').read()
    except Exception: continue
    for q in txt.split('\n%\n'):
        q=re.sub(r'\s+',' ',q).strip()
        q=re.sub(r'\s*--\s.*$','',q)
        if 40<=len(q)<=900 and q.isascii(): en.append(q)
ja=list(dict.fromkeys(ja)); en=list(dict.fromkeys(en))
print(len(ja), sum(map(len,ja)), len(en), sum(map(len,en)))
json.dump({'ja':ja,'en':en},open(sys.argv[1] if len(sys.argv) > 1 else 'corpus.json','w'),ensure_ascii=False)
print(random.sample(ja,3)); print(random.sample(en,2))
