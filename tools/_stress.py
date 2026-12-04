import sys, time, os
sys.path.insert(0, ".")
from app.config import Settings
from app.extraction.deterministic import pipeline
s = Settings(ocr_engine="none")
data = open("invoice_pdfs/INV-1573.pdf", "rb").read()
n = int(sys.argv[1])
t0 = time.time()
for i in range(n):
    pipeline.extract(data, settings=s)
print(f"{n} extractions in {time.time()-t0:.1f}s", flush=True)
print("about to exit", flush=True)
