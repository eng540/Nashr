"""Manual benchmark: Gemini extraction on real Arabic PDF pages, graded by claim_grounding.
Usage: GEMINI_API_KEY=... python scripts/bench_pdf_grounding.py book.pdf FIRST_PAGE LAST_PAGE
Real provider call (free tier); not part of the test suite."""
import base64, io, json, os, re, sys, time, urllib.error, urllib.request
sys.path.insert(0, os.getcwd())
from pypdf import PdfReader, PdfWriter
from app.adapters.extraction.gemini import GeminiExtractor
from app.domain.claim_grounding import apply_policy, grade_ideas
from app.domain.extraction import ExtractedIdea

path, a, b = sys.argv[1], int(sys.argv[2]), int(sys.argv[3])
reader = PdfReader(path)
pages = [(p.extract_text() or "") for p in reader.pages]
dens = sum(len(t.strip()) >= GeminiExtractor.MIN_PAGE_CHARS for t in pages) / len(pages)
w = PdfWriter()
for p in reader.pages[a - 1:b]:
    w.add_page(p)
buf = io.BytesIO(); w.write(buf)
body = json.dumps({
    "contents": [{"parts": [{"text": GeminiExtractor.SYSTEM_PROMPT + os.environ.get("EXTRA_RULE", "") + "\nأعد JSON: مصفوفة عناصر بالحقول position,title,content,original_text,source_reference,kind."},
                            {"inline_data": {"mime_type": "application/pdf", "data": base64.b64encode(buf.getvalue()).decode()}}]}],
    "generationConfig": {"responseMimeType": "application/json", "temperature": 0.1}}).encode()
key = os.environ["GEMINI_API_KEY"]
for model in ("gemini-3.1-flash-lite", "gemini-3.5-flash", "gemini-3.8-flash"):
    for attempt in range(2):
        req = urllib.request.Request(f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent", data=body,
                                     headers={"x-goog-api-key": key, "Content-Type": "application/json"})
        t0 = time.time()
        try:
            d = json.load(urllib.request.urlopen(req, timeout=100)); break
        except urllib.error.HTTPError as e:
            print("http", model, e.code); d = None; time.sleep(1)
    if d: break
if not d: sys.exit("chain exhausted")
raw = json.loads(d["candidates"][0]["content"]["parts"][0]["text"])
ideas = [ExtractedIdea(i + 1, x.get("title", ""), x.get("content", ""), x.get("original_text"), x.get("source_reference"), x.get("kind")) for i, x in enumerate(raw)]
json.dump([i.__dict__ for i in ideas], open("/tmp/bench_ideas_"+os.path.basename(path)+".json","w"), ensure_ascii=False)
res = grade_ideas("\n".join(pages), ideas)
keep, rep = apply_policy(ideas, res)
print(json.dumps({"book": os.path.basename(path), "pages_total": len(pages), "pages_sent": f"{a}-{b}", "text_page_share": round(dens, 2), "model": model,
                  "sec": round(time.time() - t0, 1), "tokens": d["usageMetadata"].get("totalTokenCount"), "report": rep.as_dict(),
                  "reasons": [r.reasons for r in res if r.reasons][:6]}, ensure_ascii=False))
