import sys, io, pymupdf
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")
doc = pymupdf.open(sys.argv[1])
for i, pg in enumerate(doc):
    print(f"===== PAGE {i+1} ({round(pg.rect.width)}x{round(pg.rect.height)}) =====")
    print(pg.get_text("text"))
