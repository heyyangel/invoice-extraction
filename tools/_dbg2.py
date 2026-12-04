import io, sys
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")
sys.path.insert(0, ".")
from app.pdf.loader import load_document
from app.extraction.deterministic import patterns as P, line_items as LI
from app.extraction.deterministic.locator import find_label, value_right_of, value_below

d = load_document(open(sys.argv[1], "rb").read())
print("== PO label hits")
for hit in find_label(d.pages, P.PO_NUMBER_LABELS):
    print(f"  {hit.label!r} p{hit.page.number} x={round(hit.label_x0)}-{round(hit.label_x1)} y={round(hit.mid_y)}")
    print(f"     right={value_right_of(hit)!r} below={value_below(hit)!r}")
print("== line items")
for pg in d.pages:
    h = LI.find_table_header(pg)
    if not h: continue
    print(f"  page {pg.number} cols={[(c.key, round(c.x0), round(c.x1)) for c in h.columns]}")
    for it in LI.extract_line_items(pg, h):
        print("   ", it.model_dump(exclude_none=True))
