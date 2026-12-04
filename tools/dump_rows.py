import sys, io, pymupdf
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")

def rows(page, tol=2.5):
    words = page.get_text("words")  # x0,y0,x1,y1,word,block,line,wordno
    words.sort(key=lambda w: (round(w[1],1), w[0]))
    out = []
    for w in words:
        placed = False
        for r in out:
            if abs((w[1]+w[3])/2 - r["c"]) <= tol:
                r["w"].append(w); r["c"] = sum((x[1]+x[3])/2 for x in r["w"])/len(r["w"]); placed=True; break
        if not placed:
            out.append({"c": (w[1]+w[3])/2, "w": [w]})
    out.sort(key=lambda r: r["c"])
    for r in out:
        r["w"].sort(key=lambda w: w[0])
    return out

doc = pymupdf.open(sys.argv[1])
for i, pg in enumerate(doc):
    print(f"===== PAGE {i+1} =====")
    for r in rows(pg):
        parts=[]
        prev=None
        for w in r["w"]:
            if prev is not None and w[0]-prev > 6: parts.append(f" |{round(w[0])}| ")
            parts.append(w[4]); prev=w[2]
        print(f"[y={r['c']:6.1f}] " + " ".join(parts))
