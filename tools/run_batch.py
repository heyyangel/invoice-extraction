"""Run the deterministic pipeline over every sample PDF and summarise."""
import io, json, os, sys, traceback
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")
sys.path.insert(0, os.getcwd())

from app.extraction.deterministic import pipeline

SRC = "invoice_pdfs"
OUT = "outputs/deterministic"
os.makedirs(OUT, exist_ok=True)
only = sys.argv[1] if len(sys.argv) > 1 else None

rows = []
for fn in sorted(os.listdir(SRC)):
    if not fn.lower().endswith(".pdf"):
        continue
    if only and only.lower() not in fn.lower():
        continue
    path = os.path.join(SRC, fn)
    try:
        result = pipeline.extract(open(path, "rb").read(), filename=fn)
    except Exception as exc:
        rows.append({"file": fn, "ERROR": f"{type(exc).__name__}: {exc}"})
        traceback.print_exc()
        continue
    payload = result.model_dump(mode="json")
    with open(os.path.join(OUT, fn + ".json"), "w", encoding="utf-8") as fh:
        json.dump(payload, fh, indent=2, ensure_ascii=False)
    for inv in result.invoices:
        rows.append({
            "file": fn,
            "pages": result.meta.page_count,
            "src": result.meta.text_source,
            "inv_no": inv.invoice_number,
            "date": inv.invoice_date,
            "seller": (inv.seller.name or "")[:28],
            "s_gstin": inv.seller.gstin,
            "buyer": (inv.buyer.name or "")[:28],
            "b_gstin": inv.buyer.gstin,
            "po": inv.purchase_order.number,
            "items": len(inv.line_items),
            "hsn": inv.line_items[0].hsn_sac if inv.line_items else None,
            "qty": str(inv.line_items[0].quantity) if inv.line_items else None,
            "rate": str(inv.line_items[0].rate) if inv.line_items else None,
            "amt": str(inv.line_items[0].amount) if inv.line_items else None,
            "taxable": str(inv.totals.taxable_amount),
            "cgst": str(inv.taxes.cgst.amount),
            "sgst": str(inv.taxes.sgst.amount),
            "igst": str(inv.taxes.igst.amount),
            "cess": str(inv.taxes.compensation_cess.amount),
            "tcs": str(inv.taxes.tcs.amount),
            "round": str(inv.totals.round_off),
            "grand": str(inv.totals.grand_total),
            "vehicle": inv.transport.vehicle_number,
            "eway": inv.transport.eway_bill_number,
            "issues": "; ".join(i.check for i in result.validation),
        })

for r in rows:
    print(json.dumps(r, ensure_ascii=False))
