"""Seller / buyer / consignee resolution.

The hard part is telling seller from buyer without hardcoding either. The
strategy, in order of confidence:

1. **Anchored blocks.** Find explicit anchors ("Buyer (Bill to)", "SUPPLIER",
   "Consignee (Ship to)", "Details of Receiver") and read the text block each
   one introduces.
2. **Letterhead fallback for the seller.** Every sample prints the seller's
   name as the largest text at the top of page 1, above the document title. If
   no seller anchor exists, that block is the seller.
3. **GSTIN disambiguation.** Collect every GSTIN on the page with its position;
   assign to a party by proximity to that party's block. Whatever GSTIN is left
   over after the buyer is resolved belongs to the seller -- which is what
   makes the "Company's GST No." footer layout work.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Optional

from app.extraction.deterministic import patterns as P
from app.extraction.deterministic.locator import (
    LabelHit,
    block_below,
    find_label,
    value_right_of,
)
from app.normalize.text import fix_ligatures, join_lines, squeeze
from app.pdf.layout import DocumentLayout, Line, PageLayout
from app.schemas.invoice import Party

# Lines that terminate a party block.
_BLOCK_TERMINATORS = tuple(
    s.lower()
    for s in (
        "buyer", "consignee", "ship to", "bill to", "supplier", "seller",
        "description of goods", "sl ", "sr ", "srno", "s.no", "sl no",
        "hsn", "particulars", "product name", "terms",
        "declaration", "bank", "invoice no", "tax invoice",
        "amount chargeable", "e-way", "eway", "l r no", "l.r no", "lr no",
        "shipped to", "despatch", "dispatch", "consignor", "consignee",
        "vehicle no", "transport", "total", "sub total", "note :",
        "udyam", "terms & condition",
    )
)

# Noise that is never part of a company name.
_NAME_REJECT = re.compile(
    r"^(m/s\.?|to,?|:|gstin|gst|pan|state|city|pin|address|email|e-mail|"
    r"phone|tel|mobile|contact|cin|place of supply)\b",
    re.IGNORECASE,
)
_COMPANY_SUFFIX = re.compile(
    r"\b(pvt|private|ltd|limited|llp|inc|corporation|corp|company|co|"
    r"industries|enterprises|traders|trading|resources|solutions|"
    r"services|exports?|imports?|agencies|associates|international)\b",
    re.IGNORECASE,
)


@dataclass(slots=True)
class GstinHit:
    value: str
    page: int
    x: float
    y: float


def collect_gstins(doc: DocumentLayout) -> list[GstinHit]:
    """Every GSTIN in the document, with its position, de-duplicated by value."""
    seen: dict[str, GstinHit] = {}
    for page in doc.pages:
        for line in page.lines:
            # Some layouts split a GSTIN across words; match the joined form.
            joined = "".join(w.text for w in line.words).upper()
            spaced = line.text.upper()
            for text in (spaced, joined):
                for match in P.GSTIN_RE.finditer(text):
                    value = match.group(1)
                    if value in seen:
                        continue
                    anchor = next(
                        (w for w in line.words if value[:6] in w.text.upper().replace(" ", "")),
                        line.words[-1],
                    )
                    seen[value] = GstinHit(value, page.number, anchor.mid_x, line.mid_y)
    return list(seen.values())


def _is_terminator(line: Line) -> bool:
    text = squeeze(line.text) or ""
    low = fix_ligatures(text).lower().strip()
    if not low:
        return False
    if any(low.startswith(t) for t in _BLOCK_TERMINATORS):
        return True
    return _is_table_header(line)


def _is_table_header(line: Line) -> bool:
    """A goods-table header always ends the party region above it."""
    from app.extraction.deterministic.line_items import _match_column

    keys = {
        key for text, _x0, _x1 in line.cells(gap=5.0)
        if (key := _match_column(text))
    }
    return len(keys) >= 2


def _party_from_lines(lines: list[Line]) -> Party:
    """Parse a party block: name, address lines, and embedded identifiers."""
    party = Party()
    texts = [squeeze(ln.text) or "" for ln in lines]
    address_lines: list[str] = []

    for raw in texts:
        if not raw:
            continue
        text = fix_ligatures(raw)
        low = text.lower()

        # Identifiers are pulled out and never left in the address.
        gstin = P.GSTIN_RE.search(text.upper().replace(" ", ""))
        if gstin and any(k in low for k in ("gstin", "gst", "uin")) or (
            gstin and not party.gstin
        ):
            party.gstin = party.gstin or gstin.group(1)
            if P.GSTIN_RE.sub("", text).strip(" :/-").lower() in (
                "gstin", "gstin/uin", "gstin no", "gst no", "uin", "party gst no",
                "gstin no.", "company's gst no.",
            ):
                continue

        if any(k in low for k in ("pan",)):
            pan = P.PAN_RE.search(text.upper())
            if pan:
                party.pan = party.pan or pan.group(1)
            # Either way this line is an identifier caption, never a name or
            # an address line -- a clipped "Company's PAN No." whose value sits
            # outside the column must not become the party name.
            continue

        if _is_identifier_caption(low):
            continue

        if "state" in low:
            party.state, party.state_code = _parse_state(text, party.state, party.state_code)
            if low.startswith("state"):
                continue

        email = P.EMAIL_RE.search(text)
        if email:
            party.email = party.email or email.group(1)
            if low.startswith(("e-mail", "email")):
                continue

        if low.startswith(("contact", "phone", "tel", "mobile")):
            phone = P.PHONE_RE.search(text)
            if phone:
                party.phone = party.phone or phone.group(1)
            continue

        if party.name is None and not _NAME_REJECT.match(text):
            party.name = _clean_name(text)
            continue

        if party.name is None and _NAME_REJECT.match(text):
            # "M/s. : Sanmati Coal & Cokes Private Limited" -- strip the prefix.
            stripped = re.sub(
                r"^(m/s\.?|to,?)\s*[:.]?\s*", "", text, flags=re.IGNORECASE
            ).strip()
            if stripped and not _NAME_REJECT.match(stripped):
                party.name = _clean_name(stripped)
                continue

        cleaned = squeeze(text)
        if cleaned and not _NAME_REJECT.match(cleaned):
            address_lines.append(cleaned)

    party.address = join_lines(address_lines)
    if party.pan is None and party.gstin:
        party.pan = party.gstin[2:12]
    return party


_IDENTIFIER_CAPTION_RE = re.compile(
    r"^(gstin|gst|uin|cin|pan|tan|state|place of supply|contact|phone|tel|"
    r"mobile|e-?mail)[^0-9a-z]*$",
    re.IGNORECASE,
)


def _is_identifier_caption(low: str) -> bool:
    """A caption whose value was clipped away with the neighbouring column."""
    return bool(_IDENTIFIER_CAPTION_RE.match(low.strip()))


def _clean_name(text: str) -> Optional[str]:
    cleaned = re.sub(r"^(m/s\.?|to,?)\s*[:.]?\s*", "", text, flags=re.IGNORECASE)
    cleaned = re.sub(r"\s*[:：]\s*$", "", cleaned)
    return squeeze(cleaned)


def _parse_state(
    text: str, state: Optional[str], code: Optional[str]
) -> tuple[Optional[str], Optional[str]]:
    """Parse "State Name : Gujarat, Code : 24" and its many spellings."""
    code_match = re.search(r"code\s*[:\-]?\s*(\d{1,2})", text, re.IGNORECASE)
    if code_match:
        code = code or code_match.group(1)
    body = re.sub(r"state\s*(name|code)?\s*[:\-]?", "", text, flags=re.IGNORECASE)
    body = re.sub(r",?\s*code\s*[:\-]?\s*\d{1,2}", "", body, flags=re.IGNORECASE)
    candidate = squeeze(body.strip(" ,:-"))
    if candidate:
        # "24-Gujarat" / "Gujarat"
        candidate = re.sub(r"^\d{1,2}\s*[-:]\s*", "", candidate)
        if candidate.lower() in P.INDIAN_STATES:
            state = state or candidate
    return state, code


def _anchor_block(hit: LabelHit, doc: DocumentLayout, max_lines: int = 14) -> list[Line]:
    """Block under an anchor, bounded to the anchor's own column.

    The right boundary is the midpoint between this anchor and the next party
    anchor to its right. Using the neighbouring *anchor* rather than the
    neighbouring *caption* matters: in the "Buyer To Party | Ship To Party"
    layout the ship-to block's own "GSTIN No." sits far to the left of its
    heading, so a boundary drawn at the heading would pull the consignee's
    GSTIN into the buyer.
    """
    siblings = [
        other for other in _anchor_positions(hit.page)
        if abs(other.mid_y - hit.mid_y) < 160
    ]
    right_neighbours = [
        o.label_x0 for o in siblings if o.label_x0 > hit.label_x1 + 20
    ]
    left_neighbours = [
        o.label_x1 for o in siblings if o.label_x1 < hit.label_x0 - 20
    ]

    if right_neighbours:
        right = max((hit.label_x0 + min(right_neighbours)) / 2.0, hit.label_x1 + 20)
    else:
        right = hit.page.width
        for word in hit.line.words:
            if word.x0 > hit.label_x1 + 60:
                right = word.x0 - 5
                break

    # A caption is often *centred* over its block rather than left-aligned
    # ("Buyer To Party" starts at x=115 above content starting at x=23), so
    # the left edge comes from the neighbouring anchor, not from the caption.
    left = (
        (hit.label_x0 + max(left_neighbours)) / 2.0
        if left_neighbours else 0.0
    )

    lines = block_below(
        hit, max_lines=max_lines, left_margin=left, right_margin=right,
        stop_predicate=lambda ln: _is_terminator(ln),
    )
    # Some layouts put the name on the anchor's own line ("Bill To : NAME").
    # But a two-column header prints the *next* section's caption there
    # ("SUPPLIER        Ship To"), which must not become the party name.
    inline = value_right_of(hit)
    if inline and _is_anchor_text(inline):
        inline = None
    if inline and len(inline) > 4 and not P.GSTIN_RE.search(inline):
        from app.pdf.layout import Word

        synthetic = Line(
            words=[Word(text=inline, x0=hit.label_x1, y0=hit.line.y0,
                        x1=hit.label_x1 + 1, y1=hit.line.y1)],
            page_number=hit.page.number,
        )
        lines = [synthetic, *lines]
    return lines


def _fallback_buyer(doc: DocumentLayout, seller: Party) -> Optional[Party]:
    """Buyer resolution for layouts that print no buyer caption at all.

    Several real invoices simply start the bill-to block with "M/s. : <name>"
    or "To, <name>" under the document title. The rule: the first
    company-looking block below the title on page 1 that is not the seller's
    own letterhead is the buyer. The block is clipped at the first wide
    horizontal gap, which is where the right-hand header column begins.
    """
    page = doc.pages[0]

    title_y = -1.0
    for line in page.lines:
        if P.DOC_TITLE_RE.search(fix_ligatures(line.text) or ""):
            title_y = line.mid_y
            break
    if title_y < 0:
        return None

    for index, line in enumerate(page.lines):
        if line.mid_y <= title_y + 1:
            continue
        cells = line.cells(gap=10.0)
        if not cells:
            continue

        text = squeeze(cells[0][0]) or ""
        candidate = _clean_name(text)
        if not candidate or not _COMPANY_SUFFIX.search(candidate):
            continue
        if seller.name and candidate.lower() == seller.name.lower():
            continue
        if _is_anchor_text(candidate):
            continue

        # Right boundary: the start of the next column, if the gap is wide.
        right = page.width
        for _cell_text, x0, _x1 in cells[1:]:
            if x0 > cells[0][2] + 30:
                right = x0 - 2
                break

        block: list[Line] = []
        for follower in page.lines[index:]:
            spans = [
                (x0, x1) for _t, x0, x1 in follower.cells(gap=10.0)
                if x0 <= right
            ]
            words = [
                w for w in follower.words
                if any(a - 0.5 <= w.x0 <= b + 0.5 for a, b in spans)
            ]
            if not words:
                continue
            sub = Line(words=words, page_number=follower.page_number)
            if block and _is_terminator(sub):
                break
            block.append(sub)
            if len(block) >= 12:
                break

        party = _party_from_lines(block)
        if party.name or party.gstin:
            return party
    return None


def _signature_name(doc: DocumentLayout) -> Optional[str]:
    """Seller name from the "For, <COMPANY>" line above the signature block."""
    best: Optional[str] = None
    for line in doc.lines:
        text = squeeze(line.text) or ""
        match = P.SIGNATURE_FOR_RE.search(text)
        if not match:
            continue
        name = squeeze(match.group("name"))
        if not name or _is_anchor_text(name):
            continue
        if not _COMPANY_SUFFIX.search(name):
            continue
        if best is None or len(name) > len(best):
            best = name
    return best


def _letterhead_party(page: PageLayout) -> Party:
    """Seller fallback: the letterhead block above the document title.

    Clipped to its own column. On boxed layouts the company name shares a
    visual row with the header grid to its right ("HONESTFALCON RESOURCES PVT
    LTD  |  Invoice No.  |  e-Way Bill No.  |  Dated"), and without clipping
    those captions and their values end up inside the seller's name and
    address.
    """
    title_y = page.height
    for line in page.lines:
        if P.DOC_TITLE_RE.search(fix_ligatures(line.text) or ""):
            title_y = line.mid_y
            break

    header = [ln for ln in page.lines if ln.mid_y < title_y]
    if len(header) < 3:
        # The title banner can be the very first row; fall back to the top of
        # the page and let the company-name search locate the block.
        header = page.lines[:20]

    start = 0
    right = page.width
    for index, line in enumerate(header):
        cells = line.cells(gap=10.0)
        if not cells:
            continue
        text = squeeze(cells[0][0]) or ""
        if _COMPANY_SUFFIX.search(text) and not _NAME_REJECT.match(text):
            start = index
            for _cell_text, x0, _x1 in cells[1:]:
                if x0 > cells[0][2] + 25:
                    right = x0 - 2
                    break
            break

    # When no document title was found the window above is the whole page, so
    # the first party caption below the letterhead ("Buyer", "Bill To") is the
    # real end of the block -- without this stop the letterhead swallows the
    # buyer's address and GSTIN.
    top_y = header[start].mid_y if start < len(header) else 0.0
    stop_y = min(
        (hit.mid_y for hit in _anchor_positions(page) if hit.mid_y > top_y + 1),
        default=page.height,
    )

    block: list[Line] = []
    for line in header[start:start + 12]:
        if line.mid_y >= stop_y or _is_terminator(line):
            break
        spans = [
            (x0, x1) for _t, x0, x1 in line.cells(gap=10.0) if x0 <= right
        ]
        words = [
            w for w in line.words
            if any(a - 0.5 <= w.x0 <= b + 0.5 for a, b in spans)
        ]
        if words:
            block.append(Line(words=words, page_number=line.page_number))
    return _party_from_lines(block)


def _anchor_positions(page: PageLayout) -> list[LabelHit]:
    """Every party anchor on a page, used to derive column boundaries."""
    hits = page.cache.get("party_anchors")
    if hits is None:
        hits = find_label([page], _ALL_ANCHORS, all_per_line=True)
        page.cache["party_anchors"] = hits
    return hits


_ALL_ANCHORS = tuple(
    set(P.SELLER_ANCHORS) | set(P.BUYER_ANCHORS) | set(P.CONSIGNEE_ANCHORS)
)


def _is_anchor_text(text: str) -> bool:
    """True when a string is just a section caption, not a party name."""
    key = re.sub(r"[^a-z0-9]", "", (text or "").lower())
    if not key:
        return True
    return any(key == re.sub(r"[^a-z0-9]", "", a.lower()) for a in _ALL_ANCHORS)


# "ORIGINAL FOR BUYER" / "DUPLICATE FOR TRANSPORTER" is the GST copy marker,
# not a party heading -- but it does contain the word "Buyer".
_COPY_MARKER_RE = re.compile(
    r"(original|duplicate|triplicate|extra)\s+(for|copy)", re.IGNORECASE
)


def _score_party(party: Party, hit: LabelHit) -> float:
    """How convincingly a parsed block looks like a real party block.

    Picking the anchor by *outcome* rather than by label text is what keeps the
    rules layout-independent: whichever candidate actually yields a company
    name, a GSTIN and an address wins, regardless of which synonym matched.
    """
    if _COPY_MARKER_RE.search(squeeze(hit.line.text) or ""):
        return float("-inf")

    score = 0.0
    if party.name:
        score += 2.0
        if _COMPANY_SUFFIX.search(party.name):
            score += 3.0
        if _is_anchor_text(party.name):
            score -= 8.0
        if len(party.name) < 5:
            score -= 2.0
    if party.gstin:
        score += 3.0
    if party.address:
        score += min(len(party.address) / 60.0, 2.0)
    if party.state or party.state_code:
        score += 0.5
    # A caption occupying most of its own line is a real section header.
    line_length = len(squeeze(hit.line.text) or "")
    if line_length <= len(hit.label) + 30:
        score += 1.0
    # Earlier on page 1 is more likely to be the real block.
    score -= hit.page.number * 0.5
    return score


# "To," / "To :" as its own cell, with or without the name in the same cell.
_TO_PREFIX_RE = re.compile(r"^To\s*[,:](\s*\S|\s*$)")


def _to_prefix_hits(doc: DocumentLayout) -> list[LabelHit]:
    """Buyer anchors of the form "To, <NAME>" or "To : <NAME>".

    Matched structurally rather than through the label vocabulary: label
    matching strips punctuation, so a bare "to" synonym would also fire on
    "Shipped to Party" and "To Place". Requiring "To" to open its own cell and
    be followed by a comma or colon makes it specific.
    """
    hits: list[LabelHit] = []
    for page in doc.pages:
        for line in page.lines:
            cells = line.cells(gap=10.0)
            if not cells:
                continue
            text, _x0, x1 = cells[0]
            if not _TO_PREFIX_RE.match(squeeze(text) or ""):
                continue
            marker = line.words[0]

            # The name may share the "To," cell or sit in the next one; take
            # the next cell only when it follows closely, so a far-right
            # header column is never mistaken for the buyer's name.
            tail = [w for w in line.words[1:] if w.x1 <= x1 + 0.5]
            value = squeeze(
                re.sub(r"^[,:]\s*", "", " ".join(w.text for w in tail))
            )
            # The separator may be the only thing sharing the "To" cell, with
            # the name in the next one. Take it only when it follows closely,
            # so a far-right header column is never read as the buyer's name.
            if not value and len(cells) > 1 and cells[1][1] - x1 < 40:
                value = squeeze(cells[1][0])

            hits.append(LabelHit(
                line=line, page=page, label="to,",
                label_x0=marker.x0, label_x1=marker.x1,
                value_inline=value or None,
            ))
    return hits


def _best_party(
    doc: DocumentLayout,
    anchors: tuple[str, ...],
    extra_hits: Optional[list[LabelHit]] = None,
) -> tuple[Optional[Party], Optional[LabelHit]]:
    """Evaluate every anchor hit and return the best-scoring party block."""
    hits = find_label(doc.pages, anchors) + list(extra_hits or [])
    best: tuple[float, Optional[Party], Optional[LabelHit]] = (float("-inf"), None, None)
    for hit in hits:
        try:
            party = _party_from_lines(_anchor_block(hit, doc))
        except Exception:  # noqa: BLE001 - a bad candidate is just a bad score
            continue
        score = _score_party(party, hit)
        if score > best[0]:
            best = (score, party, hit)
    # Below this, the "block" is noise -- better no party than a wrong one.
    if best[0] < 2.0:
        return None, None
    return best[1], best[2]


def _nearest_gstin(
    gstins: list[GstinHit], page: int, y: float, x: float, used: set[str]
) -> Optional[str]:
    """GSTIN closest to a block, preferring ones below it in the same column."""
    candidates = [g for g in gstins if g.value not in used and g.page == page]
    if not candidates:
        candidates = [g for g in gstins if g.value not in used]
    if not candidates:
        return None

    def distance(g: GstinHit) -> float:
        dy = g.y - y
        # Below the anchor is strongly preferred; above is penalised.
        vertical = dy if dy >= 0 else abs(dy) * 4
        return vertical + abs(g.x - x) * 0.6

    return min(candidates, key=distance).value


def extract_parties(doc: DocumentLayout) -> tuple[Party, Party, Optional[Party]]:
    """Return ``(seller, buyer, consignee)``."""
    gstins = collect_gstins(doc)
    first = doc.pages[0]

    buyer, buyer_hit = _best_party(
        doc, P.BUYER_ANCHORS, extra_hits=_to_prefix_hits(doc)
    )
    consignee, consignee_hit = _best_party(doc, P.CONSIGNEE_ANCHORS)
    seller, _seller_hit = _best_party(doc, P.SELLER_ANCHORS)

    # Buyer and consignee anchors can resolve to the same physical block when
    # a layout labels it only once; keep the buyer and drop the duplicate.
    if (
        buyer_hit and consignee_hit
        and buyer_hit.line is consignee_hit.line
        and abs(buyer_hit.label_x0 - consignee_hit.label_x0) < 1
    ):
        consignee, consignee_hit = None, None

    letterhead = _letterhead_party(first)
    signature_name = _signature_name(doc)

    # The letterhead probe can latch onto an e-invoice header box that sits
    # above the company name. A signature line is unambiguous, so it wins.
    if signature_name and (
        not letterhead.name or not _COMPANY_SUFFIX.search(letterhead.name)
    ):
        letterhead.name = signature_name

    if seller is None:
        # No explicit supplier caption: the letterhead is the seller. This is
        # the common case -- most layouts simply print the issuer at the top.
        seller = letterhead
    elif not seller.name or _is_anchor_text(seller.name):
        seller.name = letterhead.name
        seller.address = seller.address or letterhead.address

    if buyer is None or (not buyer.name and not buyer.gstin):
        buyer = _fallback_buyer(doc, seller) or buyer or Party()

    # The letterhead block must not also be returned as the buyer.
    if (
        buyer.gstin and seller.gstin and buyer.gstin == seller.gstin
        and buyer.name and seller.name
        and buyer.name.lower() == seller.name.lower()
    ):
        buyer = Party()

    used: set[str] = {p.gstin for p in (buyer, consignee, seller) if p and p.gstin}

    if buyer_hit and not buyer.gstin:
        buyer.gstin = _nearest_gstin(
            gstins, buyer_hit.page.number, buyer_hit.mid_y, buyer_hit.label_x0, used
        )
        if buyer.gstin:
            used.add(buyer.gstin)

    if not seller.gstin:
        remaining = [g for g in gstins if g.value not in used]
        if remaining:
            page_one = [g for g in remaining if g.page == 1] or remaining
            # The seller's GSTIN is the one printed highest on page 1.
            seller.gstin = min(page_one, key=lambda g: g.y).value
            used.add(seller.gstin)

    if consignee and not consignee.gstin and consignee_hit:
        consignee.gstin = _nearest_gstin(
            gstins, consignee_hit.page.number, consignee_hit.mid_y,
            consignee_hit.label_x0, set(),
        )

    if seller.name and not _COMPANY_SUFFIX.search(seller.name) and signature_name:
        seller.name = signature_name
    if not seller.name and signature_name:
        seller.name = signature_name

    for party in (seller, buyer, consignee):
        if party and party.gstin and not party.pan:
            party.pan = party.gstin[2:12]
        if party and party.name and _is_anchor_text(party.name):
            party.name = None

    if consignee and not consignee.name and not consignee.gstin:
        consignee = None

    return seller, buyer, consignee
