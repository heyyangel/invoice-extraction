"""Run the deterministic pipeline over the sample PDFs and summarise."""
import io, json, os, sys, traceback
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")
sys.path.insert(0, os.getcwd())

from app.extraction.deterministic import pipeline

SRC, OUT = "invoice_pdfs", "outputs"
os.makedirs(OUT, exist_ok=True)
only = sys.argv[1] if len(sys.argv) > 1 else None

for fn in sorted(os.listdir(SRC)):
    if not fn.lower().endswith(".pdf"):
        continue
    if only and only.lower() not in fn.lower():
        continue
    try:
        result = pipeline.extract(open(os.path.join(SRC, fn), "rb").read(), filename=fn)
    except Exception as exc:
        print(json.dumps({"file": fn, "ERROR": f"{type(exc).__name__}: {exc}"}))
        traceback.print_exc()
        continue

    with open(os.path.join(OUT, fn + ".json"), "w", encoding="utf-8") as fh:
        json.dump(result.model_dump(mode="json"), fh, indent=2, ensure_ascii=False)

    for d in result.invoices:
        it = d.items[0] if d.items else None
        print(json.dumps({
            "file": fn, "pages": result.meta.page_count, "src": result.meta.text_source,
            "no": d.invoice.number, "date": d.invoice.date,
            "po": d.invoice.purchase_order.number,
            "seller": d.seller.name, "s_gstin": d.seller.gstin, "s_pan": d.seller.pan,
            "buyer": d.buyer.name, "b_gstin": d.buyer.gstin,
            "n_items": len(d.items),
            "desc": it.description if it else None,
            "hsn": it.hsn_sac if it else None,
            "qty": str(it.quantity) if it else None,
            "unit": it.unit if it else None,
            "rate": str(it.rate) if it else None,
            "amt": str(it.amount) if it else None,
            "taxable": str(d.totals.taxable_amount),
            "cgst": str(d.taxes.cgst.amount), "sgst": str(d.taxes.sgst.amount),
            "igst": str(d.taxes.igst.amount), "cess": str(d.taxes.compensation_cess.amount),
            "tcs": str(d.taxes.tcs.amount), "round": str(d.totals.round_off),
            "grand": str(d.totals.grand_total),
            "veh": d.transport.vehicle_number, "eway": d.transport.eway_bill_number,
            "irn": (d.einvoice.irn or "")[:10] or None,
            "bank": d.bank_details.ifsc,
            "pay": d.payment.terms,
            "issues": "; ".join(i.check for i in result.validation),
        }, ensure_ascii=False))
