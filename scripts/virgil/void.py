import json, os, sys
import numpy as np
from PIL import Image
Image.MAX_IMAGE_PIXELS = None
OUT = str(__import__("pathlib").Path(__file__).resolve().parents[2] / "out") + "/"
rows = []
for l in open(OUT + "manifest.jsonl"):
    r = json.loads(l)
    if "inlay" not in r.get("pdf", "") or r.get("status") == "rejected":
        continue
    t = OUT + "_thumbs/" + os.path.splitext(r["file"])[0] + ".jpg"
    p = t if os.path.exists(t) else OUT + r["file"]
    im = Image.open(p); im.draft("L", (256, 256)); g = np.asarray(im.convert("L").resize((128, 128)), np.float32)
    b = g.reshape(16, 8, 16, 8).transpose(0, 2, 1, 3).reshape(256, 64)
    m, s = b.mean(1), b.std(1)
    flat = s < 12
    black = (flat & (m < 50)).mean(); white = (flat & (m > 215)).mean()
    # need real drawing too: penalise near-empty images
    score = black + white if 0.25 < black + white < 0.8 else 0
    rows.append((r["id"], float(score), float(black), float(white)))
rows.sort(key=lambda x: -x[1])
json.dump(rows, open(sys.argv[1], "w"))
print(sum(1 for x in rows if x[1] > 0), "with 25-80% flat area; top:", rows[:3])
