import json, sys
from pathlib import Path
import numpy as np
from pulpscrape import embed
from pulpscrape.manifest import Manifest

OUT = Path(__file__).resolve().parents[2] / "out"
TOP = int(sys.argv[1]) if len(sys.argv) > 1 else 40
MOTIFS = {
  "style:swirls": ["an ink illustration with swirling spiral patterns", "swirling smoke and whorls drawn in ink", "flowing swirling hair and curling tendrils, pen and ink"],
  "style:rings": ["concentric circles radiating around a figure, ink illustration", "concentric rings and ripples, stippled ink drawing", "a figure inside a large circle of concentric rings"],
  "style:bubbles": ["a field of bubbles and floating orbs, ink illustration", "many small bubbles and droplets, stippled drawing", "floating spheres and bubbles around a figure"],
  "style:stars": ["a star field with sparkling stars, black and white illustration", "scattered white stars on a black sky, ink drawing", "a figure among stars and cosmic dust"],
  "style:radiating": ["rays of light radiating from a bright center, ink illustration", "radiating lines bursting outward, engraving", "a glowing figure with beams of light radiating out"],
  "style:border": ["an ornamental decorative border framing the illustration", "an organic frame of vines and patterns around the picture", "an illustration framed by an ornate patterned edge"],
  "style:void": ["a single figure isolated against a solid black background", "a small figure in a large empty white space", "white lines on a black background, scratchboard"],
}
recs = [r for r in Manifest(OUT).records if "inlay" in r.get("pdf", "") and r.get("status") != "rejected"]
idx = embed.Index.load(OUT)
cand = {r["id"] for r in recs}
print(len(cand), "finlay crops,", len(cand & set(idx.ids)), "indexed")
res = {}
for tag, prompts in MOTIFS.items():
    q = np.mean([embed.encode_text(p) for p in prompts], axis=0)
    ranked = idx.rank(q, cand)
    res[tag] = ranked[:TOP]
    print(tag, "top", round(ranked[0][1], 3), "cut", round(ranked[TOP - 1][1], 3))
json.dump(res, open(sys.argv[2], "w"))
