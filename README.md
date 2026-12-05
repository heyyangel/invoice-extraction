# Deterministic Invoice Extraction

A FastAPI service that converts unstructured PDF invoices into structured JSON
using **only** PDF geometry, table structure, contextual labels and regex.
No LLM is called anywhere in this pipeline.

Scanned PDFs fall back to conventional OCR. The output schema in
`app/schemas/invoice.py` is the shared contract, intended to be emitted
identically by an independent LLM pipeline so the two can be diffed field by
field.

---

## 1. Setup

```bash
python -m venv .venv
.venv\Scripts\activate          # Windows
# source .venv/bin/activate     # macOS / Linux

pip install -r requirements.txt
cp .env.example .env            # optional; sensible defaults apply
```

Run:

```bash
uvicorn app.main:app --reload
```

Interactive docs: <http://127.0.0.1:8000/docs>

### OCR

A page whose text layer yields fewer than `SCANNED_CHAR_THRESHOLD` characters
is treated as scanned and routed through OCR.

* **Tesseract** is the preferred engine. `pip install pytesseract` plus the
  Tesseract binary on `PATH`.
* **RapidOCR** is the fallback (`rapidocr-onnxruntime`), pip-installable with
  no system dependency, so the scanned path still works where Tesseract is
  absent. `OCR_ENGINE=auto` tries Tesseract first, then RapidOCR.
* `OCR_ENGINE=none` disables OCR; scanned PDFs then return a clear
  **422 `no_text_layer`** instead of a silently empty result.

---

## 2. API

| Method | Path                     | Purpose                                 |
| ------ | ------------------------ | --------------------------------------- |
| `GET`  | `/health`                | Liveness and the active OCR engine      |
| `POST` | `/extract/deterministic` | Extract one PDF                         |

`multipart/form-data` with a single `file` field.

```bash
curl -F "file=@invoice_pdfs/INV-1573.pdf" \
     http://127.0.0.1:8000/extract/deterministic
```

### Response

```jsonc
{
  "meta": {
    "method": "deterministic",
    "filename": "INV-1573.pdf",
    "page_count": 1,
    "ocr_pages": [],
    "text_source": "text_layer",      // text_layer | ocr | mixed | none
    "layout_hint": "columns:amount,cgst,description,hsn,...",
    "duration_ms": 118,
    "warnings": []
  },
  "invoices": [
    {
      "invoice": {
        "number": "TESNAV0052501573",
        "date": "2025-12-03",            // ISO-8601
        "date_raw": "03/Dec/2025",       // exactly as printed
        "currency": "INR",
        "document_type": "TAX INVOICE",
        "place_of_supply": null,
        "reverse_charge": null,
        "purchase_order": { "number": "VERBAL", "date": "2025-11-30",
                            "date_raw": "30/Nov/2025" }
      },
      "seller": { "name": "TARANJOT ENERGY SOLUTIONS PRIVATE LIMITED",
                  "address": "602, RAJHANS MONTESSA, DUMAS ROAD, MAGDALLA, ...",
                  "gstin": "24AAHCT7415L1Z2", "pan": "AAHCT7415L",
                  "state": "Gujarat", "state_code": "24",
                  "email": null, "phone": null },
      "buyer":  { "...": "..." },
      "consignee": { "...": "..." },
      "items": [
        { "serial_number": 1,
          "description": "Steam (Non Coking) Coal (00mm-50mm)",
          "hsn_sac": "27011920", "quantity": "41.130", "unit": "MT",
          "rate": "5625.000", "amount": "231356.00",
          "cgst_rate": "9.0", "cgst_amount": "20822.000",
          "sgst_rate": "9.0", "sgst_amount": "20822.000",
          "igst_rate": "0.0", "igst_amount": "0.000" }
      ],
      "taxes": {
        "cgst": { "rate": "9.0", "amount": "20822.000" },
        "sgst": { "rate": "9.0", "amount": "20822.000" },
        "igst": { "rate": "0.0", "amount": "0.000" },
        "compensation_cess": { "rate": "0.00", "amount": "0.00" },
        "tcs":  { "rate": "1.00", "amount": "2730.00" },
        "total_tax": null
      },
      "totals": { "subtotal": "231356.00", "taxable_amount": "231356.00",
                  "round_off": null, "grand_total": "275730.00",
                  "amount_in_words": "Rupees Two Lakh ... Thirty Only" },
      "transport": { "vehicle_number": "GJ12BV2576", "eway_bill_number": null,
                     "dispatched_from": "NAVLAKHI", "destination": "Ahmedabad",
                     "lr_rr_number": "NAV062501648", "...": "..." },
      "einvoice": { "irn": "ed4049daca21054d...", "ack_number": "162522819411358",
                    "ack_date": null },
      "payment": { "terms": null, "due_date": null, "due_date_raw": null },
      "bank_details": { "bank_name": "HDFC BANK LTD.", "ifsc": "HDFC0006679",
                        "account_number": "50200085738933", "branch": "Surat" },
      "additional_fields": { "challan_no": "NAV062501648" },
      "source_pages": [1]
    }
  ],
  "validation": []
}
```

**Missing values are `null`, never guessed.** `null` means "not found on the
document"; `0.00` means the document printed a zero. Money and quantities are
`Decimal`, serialised as exact strings so nothing passes through a float.

### Errors

| Status | `code`              | Meaning                                  |
| ------ | ------------------- | ---------------------------------------- |
| 400    | `invalid_pdf`       | Empty, non-PDF, or unopenable file       |
| 413    | `payload_too_large` | Over the byte or page limit              |
| 422    | `no_text_layer`     | Scanned page and no OCR engine available |
| 500    | `internal_error`    | Unexpected failure (detail only if `DEBUG`) |

---

## 3. Layout of the code

```
app/
  main.py                      FastAPI app factory
  config.py                    Settings from env / .env
  errors.py                    Domain exceptions -> HTTP status codes
  api/routes.py                Routing, upload limits, error translation

  schemas/invoice.py           THE shared schema

  pdf/
    layout.py                  Word -> visual Line -> Page -> Document
    loader.py                  Open, validate, text-layer vs OCR decision
    ocr.py                     Tesseract / RapidOCR behind one interface

  extraction/deterministic/
    patterns.py                Regex + label vocabulary (main extension point)
    locator.py                 Generic label -> value resolution
    parties.py                 Seller / buyer / consignee
    header.py                  Number, dates, PO, e-invoice, payment, bank
    line_items.py              Goods table via header-derived columns
    totals.py                  Tax components and totals
    transport.py               Vehicle, e-way bill, dispatch
    pipeline.py                Orchestration + multi-page grouping

  normalize/                   Indian numbers, dates, text clean-up
  validation/financial.py      Cross-checks that report, never repair

tests/                         pytest suite
tools/run_batch.py             Run every sample, write outputs/*.json
```

Dependencies flow one way: `api` → `extraction` → `pdf` / `normalize` →
`schemas`.

---

## 4. The sample PDFs

Seven distinct layout families, identified by producer:

| Family        | Files                        | Notes                                   |
| ------------- | ---------------------------- | --------------------------------------- |
| Crystal       | `INV-1573`, `INV-1598`, `INVOICE3715` | IGST columns; per-line GST     |
| Haru          | `SalesBill_GT_*`             | Right-hand totals column; two variants  |
| MS Print      | `6934`                       | "Details of Receiver" buyer block       |
| Adobe XFA     | `GJ03BV6630*`                | Taxes as rows inside the goods table    |
| PDFsharp      | `Invoice_VGIL*`              | 2 pages; seller only in the footer      |
| Tally         | `Sales_2775`, `Sales_2946`   | 2 pages; e-way bill annexure            |
| Scanned       | `13203`, `highlighted`       | No text layer at all                    |

`highlighted.pdf` is the reference: its two pages are **two different**
invoices, with the expected fields marked.

---

## 5. Technical decisions

### 5.1 A geometry model, not `page.get_text()`

`get_text("text")` returns PDF **content-stream order**, not reading order. On
the Tally sample one goods row comes out as

```
2,01,600.00 / MTS / 4,500.00 / 44.800 MTS / 27011920
```

— amount first, HSN last, with the column headers on an entirely different
line. Regex over that string reads noise.

So everything works on `pdf/layout.py` instead: words carry bounding boxes,
words are grouped into **visual lines** by vertical-centre proximity (tolerance
derived from the page's own median word height, so it adapts to font size), and
each line is read left-to-right by x. That one reconstruction is what lets a
single rule set cover all seven families.

### 5.2 Generic rules first, anchored on labels

Indian GST invoices are label-driven: nearly every scalar is
`<label> : <value>`, with the value to the right or directly beneath.
`locator.py` implements exactly those two rules plus a column-bounded search.
Field modules are then expressed purely as **label vocabulary** in
`patterns.py`.

Adding a vendor layout normally means adding a synonym to a tuple, not writing
a code path. No invoice-specific value is hardcoded anywhere.

Two refinements that real documents forced:

* **A value that is itself a caption is not a value.** Two-column headers print
  the next field's label exactly where this field's value would be
  (`Buyer's Order No | Other References`). Without the guard an empty PO box
  silently becomes the string `"Other"`. Inline values are truncated by testing
  the words before the next `:` against the known caption vocabulary, not by
  walking back a fixed number of words.
* **Party blocks are clipped by whole cells, not by word.** Word-level clipping
  cuts a company name in half, and because two columns interleave once their
  words are re-sorted by x, it can braid two parties into one unusable string.

### 5.3 Seller vs buyer without hardcoding

Structurally the two blocks look identical. Resolution order:

1. **Anchored blocks** — `Buyer (Bill to)`, `SUPPLIER`, `Consignee (Ship to)`,
   `Details of Receiver`, plus a structural `To, <NAME>` / `To : <NAME>` rule.
   (A bare `to` synonym is deliberately *not* used: punctuation is stripped
   before matching, so it would fire on "Shipped **to** Party" and win.)
2. **Score by outcome, not by label.** Every anchor hit is parsed into a
   candidate party and scored on whether it actually produced a
   company-suffixed name, a GSTIN and address lines. Best score wins. This is
   what keeps the rules layout-independent — and it is how `ORIGINAL FOR BUYER`
   (a GST copy marker containing the word "Buyer") is rejected.
3. **Letterhead fallback** for the seller: the block above the document title.
4. **`For, <COMPANY>` signature line**, used when the letterhead probe latches
   onto an e-invoice header box instead (the PDFsharp family).
5. **Unanchored buyer fallback** for layouts that print no buyer caption at
   all and simply open with `M/s. : <name>` under the title.
6. **GSTIN by elimination.** Whatever GSTIN is unclaimed after the buyer
   resolves belongs to the seller — which is what makes the
   `Company's GST No.` footer layout work. Multiple GSTIN occurrences on one
   page are attributed by column and proximity, not by order of appearance.

### 5.4 Line items from the table's own header row

Ruling-line table detection fails on the several samples that draw no internal
verticals. Instead we locate the **header row**
(`Sl | Description of Goods | HSN/SAC | Quantity | Rate | per | Amount`),
expand each header cell into a column *band* (boundaries at the midpoints
between adjacent headers, since data is often right-aligned under a centred
header), and assign every word beneath by its horizontal centre.

* Stacked two-row headers (`HSN` / `Code`) are merged.
* **Multiline descriptions**: a row with text only in the description column
  and nothing elsewhere is folded into the preceding item.
* Tax rows printed *inside* the goods table (`OUTPUT CGST`, `CESS`, `TCS`) are
  recognised as non-item rows and routed to `taxes`.
* One family lists e-way-bill movements in its table and prints the goods
  identity once in the header (`Description : Imported Coal`,
  `HSN Code : 27011920`); when no item carries a description or HSN, those
  header fields fill them.

### 5.5 Multi-page without duplicate invoices

A page starts a new invoice only if it has a goods table **and** an invoice
number different from the previous page's.

Annexure detection is structural rather than textual: a page is an annexure if
it mentions e-way-bill / transportation / address-details markers **and** has
no goods table carrying an *amount* column. Text alone is not enough — an
invoice face prints "e-Way Bill No." in its header box, and an annexure prints
"Doc No. : Tax Invoice - 2775" in its own. The priced goods table is what
actually separates the document that charges money from the one restating it.

Monetary fields are then read from the invoice **face only**. The annexure
restates the same figures under different captions (`Tot.Taxable Amt`,
`Other Amt`, `Total Inv Amt`) in a layout that merges across columns; letting
it compete produced a taxable amount of ₹2,31,896 instead of ₹2,01,600.

### 5.6 Indian currency and dates

`normalize/numbers.py` handles lakh/crore grouping, `₹`, `Rs.`, parenthesised
and trailing-minus negatives, and `CR`/`DR` suffixes. One subtlety worth
calling out: the grouped-number branch of the regex **requires** at least one
comma group. Without it, `275730.00` matched as `275` + `730.00`, and a grand
total of ₹2,75,730 came back as ₹730.

`normalize/dates.py` emits ISO-8601 and always keeps the printed string in a
`*_raw` field. Day-first is tried before month-first (India), and two-digit
years are forced into the 2000s — `strptime` maps `69`–`99` to the 1900s,
which is never right on a GST-era invoice. The samples alone contain
`03/Dec/2025`, `01/12/2025`, `1-Jun-25`, `08-Feb-2024` and `05-08-2025`.

Everything financial is `Decimal` end to end; no value passes through a float.

### 5.7 Validation reports, it never repairs

`validation/financial.py` checks that

* each line amount equals quantity × rate,
* line amounts sum to the taxable amount,
* taxable + CGST + SGST + IGST + cess + TCS + round-off equals the grand total,
* each GSTIN's embedded PAN and state code agree with the extracted ones,
* seller and buyer did not resolve to the same GSTIN.

Every failure becomes a `ValidationIssue` with `expected`, `found` and
`difference`. **No extracted figure is ever overwritten.** Silently "fixing" a
total would destroy exactly the signal an ingestion system needs. A ₹1.00
tolerance absorbs the normal practice of rounding components to two decimals
and the total to the nearest rupee.

### 5.8 Performance

Label matching compares a punctuation-free form of every label against every
line. Done naively that was ~18 s per single-page invoice, dominated by
`re.sub` calls. Normalised forms are now memoised on both sides (per line and
per label), column synonyms and caption keys are built once at import, and a
single substring test rejects most labels before the quadratic span scan.
Same output, ~0.3 s per invoice.

---

## 6. Tests

```bash
pip install -r requirements-dev.txt
pytest -q
```

194 tests, ~8 s (OCR tests are in `tests/test_ocr.py`, run separately; they
take minutes and skip when no OCR engine is installed).

* `test_normalize.py` — Indian number and date formats, including both
  regressions above.
* `test_patterns.py` — GSTIN / PAN / vehicle shapes, the caption guard, the
  signature line.
* `test_deterministic.py` — runs the pipeline over every text-layer sample and
  asserts one invoice per file, distinct seller/buyer, well-formed
  identifiers, items present, Decimal types, and **that the totals
  reconcile**. That last check is the strongest correctness signal available
  without hand-labelling every field: it can only hold if the taxable base,
  every tax component and the payable total were all read correctly. It
  currently passes for all 11 text-layer samples.
* `test_api.py` — status codes, error bodies, schema shape, null handling.
* `test_errors.py` — upload validation, page limits, scanned-without-OCR.

`tools/run_batch.py` runs every sample and writes full JSON to `outputs/`,
which is the quickest way to eyeball a change.

---

## 7. Results on the provided invoices

All 11 text-layer PDFs extract **one** invoice each with seller, buyer, both
GSTINs, invoice number, date, line item (description, HSN, quantity, rate,
amount), every tax component, grand total and vehicle number — and all 11
reconcile arithmetically with **zero validation issues**.

The clean scan (`13203.pdf`) also extracts end to end through OCR and
reconciles.

`highlighted.pdf` is partial. It is a photographed, skewed scan with
highlighter marks over the fields; it is correctly split into its two separate
invoices, and invoice number, date, buyer GSTIN, vehicle, e-way bill and
several tax figures come through, but the goods table and seller block do not.
See the limitations below.

---

## 8. Known limitations

* **OCR accuracy caps the scanned path.** Figures recovered from a scan can
  differ in the last digit — in `13203.pdf` the taxable amount read as
  `227525.50` where the printed value is `227526.00`. On the heavily
  degraded `highlighted.pdf`, column structure is lost and the goods table is
  not recovered. Deskewing, contrast normalisation and per-page confidence
  scoring are not implemented; they are the obvious next step for scans.
* **RapidOCR returns one box per text *line*.** Words are split within a box
  by proportional character width, which preserves ordering and column
  assignment but not exact word boundaries. Tesseract gives true per-word
  boxes and is preferred for that reason.
* **Single-currency.** Indian formatting and GST semantics are assumed
  throughout; `currency` is reported as `INR` rather than detected.
* **One goods table per page.** A page with two separate priced tables would
  have only the larger one read.
* **`consignee` is `null` when a layout labels one block for both roles**,
  rather than being duplicated from the buyer.
* **QR codes are not decoded.** The IRN is read from its printed text.
* **`payment.terms` / `due_date` are sparsely populated** — most samples do
  not print them in a labelled form.
* **No persistence, auth or rate limiting.** Out of scope; the service is
  stateless and request-scoped.
* **Environment note.** On Python 3.14 the PyMuPDF build in use occasionally
  emits a faulthandler dump at interpreter shutdown after many documents have
  been opened. It happens after all work completes and does not affect
  results; tests cache extractions per file partly to avoid it.

---

## 9. Extending to a new layout

1. Run the endpoint and read `meta.layout_hint` and `validation` to see which
   fields failed.
2. Add the missing caption to the relevant tuple in `patterns.py` — the
   intended extension point, and enough for most cases.
3. If the goods table uses an unseen column name, add it to `COLUMN_SYNONYMS`.
4. Add the PDF to `tests/conftest.py::TEXT_LAYER_SAMPLES`; the reconciliation
   tests then apply to it automatically.
