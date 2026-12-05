"""Print a PDF's reconstructed visual lines, with cell x-positions.

The quickest way to see what the extractor sees when adding support for a new
invoice layout.

    python tools/dump_layout.py invoice_pdfs/INV-1573.pdf
"""
import io
import os
import sys

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")
sys.path.insert(0, os.getcwd())

from app.config import Settings
from app.pdf.loader import load_document

path = sys.argv[1]
settings = Settings(ocr_engine=os.environ.get("OCR_ENGINE", "auto"))
doc = load_document(open(path, "rb").read(), filename=os.path.basename(path),
                    settings=settings)

for page in doc.pages:
    print(f"===== PAGE {page.number}  ({page.source})  "
          f"{round(page.width)}x{round(page.height)} =====")
    for line in page.lines:
        cells = " | ".join(
            f"[{round(x0)}]{text}" for text, x0, _x1 in line.cells(gap=10.0)
        )
        print(f"y={line.mid_y:6.1f}  {cells}")
