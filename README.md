# Invoice Extraction API

Two completely independent extraction pipelines behind one shared JSON schema.

* **Flow 1 — deterministic.** Rule-based: PDF geometry, table structure, label
  anchors and regex, with conventional OCR for scanned pages. No LLM is called
  anywhere on this path.
* **Flow 2 — LLM.** The **original PDF bytes** are uploaded to a PDF-capable
  model (Gemini), which returns JSON against a predefined schema.

Both return the identical `ExtractionResult` shape, so their outputs can be
diffed field by field.

---

## 1. Setup

```bash
python -m venv .venv
.venv\Scripts\activate          # Windows
# source .venv/bin/activate     # macOS / Linux

pip install -r requirements.txt
cp .env.example .env            # then fill in GEMINI_API_KEY for Flow 2
```

Run the API:

```bash
uvicorn app.main:app --reload
```

Interactive docs: <http://127.0.0.1:8000/docs>

Flow 1 needs no credentials. Flow 2 returns **503 `llm_not_configured`** until
`GEMINI_API_KEY` is set, which keeps the deterministic path fully usable in a
credential-free environment.

### OCR

Scanned pages are detected automatically (a page whose text layer yields fewer
than `SCANNED_CHAR_THRESHOLD` characters) and routed through OCR.

* **RapidOCR** (default) installs from pip with no system dependency.
* **Tesseract** is supported behind the same interface: `pip install
  pytesseract`, install the Tesseract binary, and set `OCR_ENGINE=tesseract`.
* `OCR_ENGINE=none` disables OCR; scanned PDFs then return a clear **422
  `no_text_layer`** rather than an empty result.

---

## 2. API

| Method | Path                      | Purpose                                |
| ------ | ------------------------- | -------------------------------------- |
| `GET`  | `/health`                 | Liveness plus which pipelines are usable |
| `POST` | `/extract/deterministic`  | Flow 1 — rule-based, no LLM            |
| `POST` | `/extract/llm`            | Flow 2 — PDF sent directly to the model |

Both endpoints take `multipart/form-data` with a single `file` field.

```bash
curl -F "file=@invoice_pdfs/INV-1573.pdf" \
     http://127.0.0.1:8000/extract/deterministic

curl -F "file=@invoice_pdfs/INV-1573.pdf" \
     http://127.0.0.1:8000/extract/llm
```

### Response shape

```jsonc
{
  "meta": {
    "method": "deterministic",
    "filename": "INV-1573.pdf",
    "page_count": 1,
    "scanned_pages": [],
    "text_source": "text_layer",     // text_layer | ocr | mixed | none
    "layout_hint": "columns:amount,cgst,description,hsn,...",
    "duration_ms": 118,
    "model": null,                   // populated by Flow 2
    "warnings": []
  },
  "invoices": [
    {
      "invoice_number": "TESNAV0052501573",
      "invoice_date": "2025-12-03",          // ISO-8601
      "raw_invoice_date": "03/Dec/2025",     // exactly as printed
      "invoice_type": "TAX INVOICE",
      "place_of_supply": null,
      "seller":  { "name": "...", "address": "...", "gstin": "24AAHCT7415L1Z2",
                   "pan": "AAHCT7415L", "state": "Gujarat", "state_code": "24" },
      "buyer":   { "...": "..." },
      "consignee": { "...": "..." },
      "purchase_order": { "number": "VERBAL", "date": "2025-11-30" },
      "line_items": [
        { "serial_number": 1, "description": "Steam (Non Coking) Coal",
          "hsn_sac": "27011920", "quantity": "41.130", "unit": "MT",
          "rate": "5625.000", "amount": "231356.00",
          "cgst_rate": "9.0", "cgst_amount": "20822.000" }
      ],
      "taxes": {
        "cgst": { "rate": "9.0", "amount": "20822.000" },
        "sgst": { "...": "..." }, "igst": { "...": "..." },
        "compensation_cess": { "...": "..." }, "tcs": { "...": "..." }
      },
      "totals": { "taxable_amount": "231356.00", "subtotal": "231356.00",
                  "round_off": null, "grand_total": "275730.00",
                  "amount_in_words": "Rupees Two Lakh ... Only", "currency": "INR" },
      "transport": { "vehicle_number": "GJ12BV2576", "eway_bill_number": null,
                     "dispatched_from": "NAVLAKHI", "destination": "Ahmedabad" },
      "bank_details": { "...": "..." },
      "e_invoice": { "irn": "ed4049...", "ack_number": "162522819411358" },
      "additional_fields": { "challan_no": "NAV062501648" },
      "source_pages": [1]
    }
  ],
  "validation": []
}
```

**Missing values are `null`, never guessed.** `null` means "not found on the
document"; `0.00` means the document printed a zero.

### Errors

| Status | `code`                | Meaning                                    |
| ------ | --------------------- | ------------------------------------------ |
| 400    | `invalid_pdf`         | Empty, non-PDF, or unopenable file         |
| 413    | `payload_too_large`   | Over the byte or page limit                |
| 422    | `no_text_layer`       | Scanned page and no OCR engine available   |
| 502    | `llm_request_failed`  | Model unreachable after retries            |
| 502    | `llm_invalid_response`| Model replied, but not with usable JSON    |
| 503    | `llm_not_configured`  | No `GEMINI_API_KEY`                        |

---

## 3. Architecture

```
app/
  main.py                      FastAPI app factory
  config.py                    Settings from env / .env
  errors.py                    Domain exceptions -> HTTP status codes
  api/routes.py                Routing, upload limits, error translation

  schemas/invoice.py           THE shared contract (both flows emit this)

  pdf/
    layout.py                  Word -> visual Line -> Page -> Document model
    loader.py                  Open, validate, decide text-layer vs OCR
    ocr.py                     RapidOCR / Tesseract behind one interface

  extraction/
    deterministic/
      patterns.py              Regex + label vocabulary (the only place to
                               extend for a new layout)
      locator.py               Generic label -> value resolution
      parties.py               Seller / buyer / consignee
      header.py                Number, dates, PO, e-invoice, bank
      line_items.py            Goods table via header-derived columns
      totals.py                Tax components and totals
      transport.py             Vehicle, e-way bill, logistics
      pipeline.py              Orchestration + multi-page grouping
    llm/
      prompt.py                System prompt + response JSON schema
      client.py                Gemini transport, retries, JSON parsing
      pipeline.py              Orchestration + normalisation + validation

  normalize/                   Indian numbers, dates, text clean-up
  validation/financial.py      Cross-checks that report, never repair

tests/                         pytest suite
```

The dependency direction is one-way: `api` → `extraction` → `pdf`/`normalize`
→ `schemas`. The two pipelines never import each other; their only shared
surface is `schemas/invoice.py` and `validation/financial.py`.

---

## 4. Technical decisions

### 4.1 Why a geometry model instead of `page.get_text()`

`get_text("text")` returns PDF **content-stream order**, not reading order. On
the Tally sample it emits a goods row as

```
2,01,600.00 / MTS / 4,500.00 / 44.800 MTS / 27011920
```

— amount first, HSN last, with the header on a different line entirely. Regex
over that string is reading noise.

So every pipeline works on `pdf/layout.py` instead: words carry bounding boxes,
words are grouped into **visual lines** by vertical-centre proximity (tolerance
derived from the page's own median word height, so it adapts to font size), and
each line is read left-to-right by x. This reconstruction is what lets a single
set of rules work across all seven layout families in the sample set.

### 4.2 Anchor-based extraction, not per-vendor templates

Indian GST invoices are label-driven: nearly every scalar is `<label> : <value>`
with the value to the right or directly beneath. `locator.py` implements
exactly those two rules plus column-bounded search; every field module is then
expressed purely as **label vocabulary** in `patterns.py`.

Adding a new vendor layout normally means adding a synonym to a tuple, not
writing a new code path. No invoice-specific value is hardcoded anywhere.

Two refinements proved necessary on real documents:

* **A value that is itself a caption is not a value.** Two-column headers print
  the next field's label exactly where this field's value would be
  (`Buyer's Order No | Other References`). Without the guard, an empty PO box
  silently becomes the string `"Other"`. Truncation of an inline value is done
  by testing the words before the next `:` against the known caption
  vocabulary, not by walking back a fixed number of words.
* **Party blocks are clipped by whole cells, not by word.** Word-level clipping
  splits a company name in half, and because two columns interleave once their
  words are re-sorted by x, it can braid two parties into one unusable string.

### 4.3 Choosing seller vs buyer without hardcoding

The hardest part, since both parties look alike structurally. Resolution order:

1. **Anchored blocks** — `Buyer (Bill to)`, `SUPPLIER`, `Consignee (Ship to)`,
   `Details of Receiver`, and a structural `To, <NAME>` / `To : <NAME>` rule.
2. **Score by outcome, not by label.** Every anchor hit is parsed into a
   candidate party and scored on whether it actually yielded a company-suffixed
   name, a GSTIN, and address lines. The best-scoring candidate wins. This is
   what keeps the rules layout-independent, and it is also how
   `ORIGINAL FOR BUYER` (a GST copy marker that contains the word "Buyer") is
   rejected — it scores `-inf`.
3. **Letterhead fallback** for the seller: the block above the document title.
4. **`For, <COMPANY>` signature line** — a near-universal convention, used when
   the letterhead probe latches onto an e-invoice header box instead.
5. **GSTIN by elimination.** Whatever GSTIN remains unclaimed after the buyer
   resolves belongs to the seller, which is what makes the
   `Company's GST No.` footer layout work.

### 4.4 Line items from the table's own header row

pdfplumber's ruling-line table finder fails on the several sample layouts that
draw no internal verticals. Instead we locate the **header row**
(`Sl | Description of Goods | HSN/SAC | Quantity | Rate | per | Amount`), expand
each header cell into a column *band* (boundaries at the midpoints between
adjacent headers, because data is often right-aligned under a centred header),
and assign every word beneath by its horizontal centre.

This is robust because the header row is the one thing every goods table has,
and it degrades gracefully: a column absent from the header is simply never
populated. Tax rows printed inside the goods table (`OUTPUT CGST`, `CESS`,
`TCS`) are recognised as non-item rows and routed to `taxes`, not `line_items`.

### 4.5 Multi-page without duplicate invoices

A multi-page PDF may be one invoice plus annexures, one invoice continuing, or
several distinct invoices. A page starts a new invoice only if it has a goods
table **and** an invoice number different from the previous page's.

Annexure detection is structural, not textual: a page is an annexure if it
mentions e-way-bill / transportation / address-details markers **and** has no
goods table carrying an *amount* column. Text alone is not enough — an invoice
face prints "e-Way Bill No." in its header box, and an annexure prints
"Doc No. : Tax Invoice - 2775" in its own. The priced goods table is what
actually separates the document that charges money from the one restating it.

Monetary fields are then read from the invoice **face only**. The e-way-bill
annexure restates the same figures under different captions
(`Tot.Taxable Amt`, `Other Amt`, `Total Inv Amt`) in a layout that merges
across columns; letting it compete produced a taxable amount of ₹2,31,896
instead of the correct ₹2,01,600.

### 4.6 Indian currency and dates

`normalize/numbers.py` handles lakh/crore grouping, `₹`, `Rs.`, parenthesised
and trailing-minus negatives, and `CR`/`DR` suffixes. One subtlety worth
calling out: the grouped-number branch of the regex **requires** at least one
comma group. Without that, `275730.00` matched as `275` + `730.00` and a grand
total of ₹2,75,730 came back as ₹730.

`normalize/dates.py` normalises to ISO-8601 and always keeps the raw string
alongside. Day-first formats are tried before month-first (India), and
two-digit years are forced into the 2000s — `strptime` maps `69`–`99` to the
1900s, which is never right on a GST-era invoice.

### 4.7 Validation reports, it never repairs

`validation/financial.py` checks that line amounts equal quantity × rate, that
line amounts sum to the taxable amount, that taxable + CGST + SGST + IGST +
cess + TCS + round-off equals the grand total, and that each GSTIN's embedded
PAN and state code agree with the extracted ones.

Every failure becomes a `ValidationIssue`; **no extracted figure is ever
overwritten.** Silently "fixing" a total would destroy exactly the signal an
invoice-ingestion system needs. A ₹1.00 tolerance absorbs the normal practice
of rounding each component to two decimals and the total to the nearest rupee.

### 4.8 Why Flow 2 sends the PDF, not the text

A PDF-native model sees the page as a human reviewer does — column alignment,
table rules, stamps, and scanned content with no text layer at all. Feeding it
`page.get_text()` would discard exactly the signal that makes Flow 2 an
*independent* second opinion on Flow 1, and would make it useless on the
scanned samples.

The transport is injectable, so the prompt plumbing, JSON parsing, value
normalisation, schema validation, de-duplication and retry logic are all
exercised by tests without credentials or network access. The model's output
is never trusted as-is: it passes through the **same** normalisation helpers
and the **same** financial validator as Flow 1.

---

## 5. Tests

```bash
pip install -r requirements-dev.txt
pytest -q
```

Coverage:

* `test_normalize.py` — Indian number and date formats, including the two
  regressions above.
* `test_patterns.py` — GSTIN/vehicle shapes, the caption guard, signature line.
* `test_deterministic.py` — runs Flow 1 over every text-layer sample and
  asserts one invoice per file, distinct seller/buyer, well-formed GSTINs,
  line items present, and **that the totals reconcile**. That last check is
  the strongest correctness signal available without hand-labelling every
  field: it can only hold if the taxable base, every tax component and the
  payable total were all read correctly.
* `test_llm.py` — Flow 2 against a stub transport: asserts the original PDF
  bytes are what gets sent, that values are normalised into the shared schema,
  that bad figures are reported rather than corrected, and that malformed
  responses, transient failures and missing credentials are handled distinctly.
* `test_api.py` — status codes, error bodies, and that both endpoints declare
  the same response model.
* `test_errors.py` — upload validation, page limits, and the scanned-without-OCR
  path.

---

## 6. Known limitations

* **Flow 2 has not been run against a live model.** No API credentials were
  available in the build environment. The Gemini client is implemented
  (inline upload under ~15 MB, Files API above it, structured-output schema,
  timeout, exponential-backoff retries) and the full response-handling path is
  tested through a stub transport, but no real Gemini response has been
  observed. Treat live behaviour as unverified until a key is supplied.
* **OCR accuracy caps the scanned path.** RapidOCR returns one box per text
  *line*; words are split within a box by proportional character width, which
  preserves ordering and column assignment but not exact word boundaries.
  Figures recovered from a scan can differ in the last digit — in the sample
  scan the taxable amount read as `227525.50` where the printed value is
  `227526.00`. Deskewing and per-page confidence scoring are not implemented.
* **Single-currency.** Indian formatting and GST semantics are assumed
  throughout. `currency` is reported as `INR` rather than detected.
* **One goods table per page.** A page containing two separate priced tables
  would have only the larger one read.
* **Handwritten annotations are ignored**, as are QR codes — the IRN is read
  from its printed text, not decoded from the QR.
* **`consignee` is populated only when a ship-to block is distinguishable.**
  Where a layout labels the block once and uses it for both roles, the
  consignee is reported as `null` rather than duplicated.
* **No persistence, no auth, no rate limiting.** Out of scope by design; the
  service is stateless and request-scoped.

---

## 7. Extending to a new invoice layout

1. Run the deterministic endpoint and read `meta.layout_hint` and
   `validation` to see which fields failed.
2. Add the missing caption to the relevant tuple in
   `extraction/deterministic/patterns.py` — that is the intended extension
   point and covers most cases.
3. If the goods table uses an unseen column name, add it to
   `COLUMN_SYNONYMS`.
4. Add the PDF to `tests/conftest.py::TEXT_LAYER_SAMPLES`; the existing
   reconciliation tests then apply to it automatically.
