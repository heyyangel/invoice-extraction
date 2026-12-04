import io, sys
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")
sys.path.insert(0, ".")
from app.pdf.loader import load_document
from app.extraction.deterministic import patterns as P
from app.extraction.deterministic import parties as PA
from app.extraction.deterministic.locator import find_label

d = load_document(open(sys.argv[1], "rb").read())
gst = PA.collect_gstins(d)
print("GSTINs:", [(g.value, g.page, round(g.x), round(g.y)) for g in gst])
for name, anchors in (("BUYER", P.BUYER_ANCHORS), ("SELLER", P.SELLER_ANCHORS), ("CONSIGNEE", P.CONSIGNEE_ANCHORS)):
    print("==", name)
    for hit in find_label(d.pages, anchors):
        blk = PA._anchor_block(hit, d)
        party = PA._party_from_lines(blk, gst)
        print(f"  label={hit.label!r} p{hit.page.number} x={round(hit.label_x0)}-{round(hit.label_x1)} y={round(hit.mid_y)} score={PA._score_party(party, hit):.1f}")
        print(f"    block={[ (l.text or '')[:55] for l in blk ]}")
        print(f"    -> name={party.name!r} gstin={party.gstin}")

print("== TO-PREFIX HITS")
for hit in PA._to_prefix_hits(d):
    blk = PA._anchor_block(hit, d)
    party = PA._party_from_lines(blk, gst)
    print(f"  p{hit.page.number} x={round(hit.label_x0)} y={round(hit.mid_y)} inline={hit.value_inline!r} score={PA._score_party(party, hit):.1f}")
    print(f"    -> name={party.name!r} gstin={party.gstin}")
