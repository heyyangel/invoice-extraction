import sys, os
import pymupdf
src, outdir, dpi = sys.argv[1], sys.argv[2], int(sys.argv[3]) if len(sys.argv)>3 else 150
os.makedirs(outdir, exist_ok=True)
doc = pymupdf.open(src)
base = os.path.splitext(os.path.basename(src))[0].replace(" ","_")
for i, pg in enumerate(doc):
    pix = pg.get_pixmap(dpi=dpi)
    out = os.path.join(outdir, f"{base}_p{i+1}.png")
    pix.save(out)
    print(out, pix.width, pix.height)
