import sys, os, hashlib, json
import fitz

d = "invoice_pdfs"
rows = []
for fn in sorted(os.listdir(d)):
    if not fn.lower().endswith(".pdf"): continue
    p = os.path.join(d, fn)
    raw = open(p, "rb").read()
    doc = fitz.open(p)
    total_chars = 0
    total_imgs = 0
    pages = []
    for pg in doc:
        t = pg.get_text("text")
        total_chars += len(t.strip())
        total_imgs += len(pg.get_images(full=True))
        pages.append({"chars": len(t.strip()), "w": round(pg.rect.width), "h": round(pg.rect.height), "rot": pg.rotation})
    rows.append({
        "file": fn, "md5": hashlib.md5(raw).hexdigest()[:10], "pages": doc.page_count,
        "chars": total_chars, "imgs": total_imgs,
        "scanned": total_chars < 200,
        "producer": (doc.metadata or {}).get("producer"),
        "page_info": pages,
    })
    doc.close()
print(json.dumps(rows, indent=1))
