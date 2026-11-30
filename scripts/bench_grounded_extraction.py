"""Manual benchmark: Gemini card extraction on live BBC Arabic RSS, graded by claim_grounding.
Usage: GEMINI_API_KEY=... python scripts/bench_grounded_extraction.py 0 24
Makes real provider calls (free tier); not part of the test suite."""
import json,re,time,urllib.request,urllib.error,sys,os
sys.path.insert(0,os.getcwd())
from app.domain.claim_grounding import check_card
t=os.environ['GEMINI_API_KEY']
rss=urllib.request.urlopen(urllib.request.Request('https://feeds.bbci.co.uk/arabic/rss.xml',headers={'User-Agent':'Mozilla/5.0'}),timeout=30).read().decode()
items=re.findall(r'<item>.*?<title><!\[CDATA\[(.*?)\]\]>.*?<description><!\[CDATA\[(.*?)\]\]>',rss,re.S)
print('rss items',len(items))
PROMPT="""أنت مستخرج معرفة. من النص التالي استخرج بطاقات، كل بطاقة تحتوي ادعاء واحداً فقط (حقيقة واحدة). أعد مصفوفة JSON، كل عنصر: title (قصير), claim (جملة واحدة), source_quote (مقتطف حرفي منسوخ كما هو من النص، 6 كلمات أو أكثر), entities (أسماء كما وردت حرفياً في النص), topic.
لا تضف أي معلومة أو اسم غير موجود في النص. إن لم تجد مادة أعد []."""
CHAIN=['gemini-3.1-flash-lite','gemini-3.5-flash']
def call(text):
    body=json.dumps({'contents':[{'parts':[{'text':PROMPT+"\n\n"+text}]}],'generationConfig':{'responseMimeType':'application/json','temperature':0.1}}).encode()
    for m in CHAIN:
        for a in range(2):
            r=urllib.request.Request(f'https://generativelanguage.googleapis.com/v1beta/models/{m}:generateContent',data=body,headers={'x-goog-api-key':t,'Content-Type':'application/json'})
            s=time.time(); pass
            try:
                d=json.load(urllib.request.urlopen(r,timeout=100))
                return m,time.time()-s,d['usageMetadata'].get('totalTokenCount',0),json.loads(d['candidates'][0]['content']['parts'][0]['text']),None
            except urllib.error.HTTPError as e:
                pass
                if e.code in (429,500,503): time.sleep(1); continue
                return m,time.time()-s,0,[],f'HTTP{e.code}'
            except Exception as e: time.sleep(2)
    return None,0,0,[],'chain_exhausted'
tot={'calls':0,'ok':0,'cards':0,'grounded':0,'tokens':0,'sec':0.0}; rej={}; models={}; keep=[]
S=int(sys.argv[1]); E=int(sys.argv[2])
for i in range(S,min(len(items),E),4):
    batch=items[i:i+4]; text="\n".join(f"- {a}: {b}" for a,b in batch)
    m,sec,tok,cards,err=call(text); tot['calls']+=1
    if err: print('batch',i,err); continue
    tot['ok']+=1; tot['sec']+=sec; tot['tokens']+=tok; models[m]=models.get(m,0)+1
    for c in cards:
        tot['cards']+=1; r=check_card(text,c)
        if r.grounded: tot['grounded']+=1; keep.append(c)
        else:
            for x in r.reasons: rej[x.split(':')[0]]=rej.get(x.split(':')[0],0)+1
print(json.dumps(tot),models,rej)
json.dump({'tot':tot,'models':models,'rej':rej,'keep':keep},open(f'/tmp/bench_{S}.json','w'),ensure_ascii=False,indent=1)
if keep: print(json.dumps(keep[0],ensure_ascii=False)[:500])
