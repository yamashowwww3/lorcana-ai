"""Write a model as JSON (float32 arrays in base64) for the play page."""
import base64
import json
import sys

import numpy as np

sys.path.insert(0, __file__.rsplit("/web/", 1)[0] if "/web/" in __file__ else "..")
from model import Model  # noqa: E402

src, dst = sys.argv[1], sys.argv[2]
m = Model.load(src)
arrs = {}
for s in ("ES", "RS"):
    for k, v in m.nets[s].get().items():
        arrs[f"{s}_{k}"] = v
    for k, v in m.mnets[s].get().items():
        arrs[f"mull_{s}_{k}"] = v
out = {"fv": m.fv, "source": src.split("/")[-1],
       "arrays": {k: {"shape": list(v.shape), "b64": base64.b64encode(np.ascontiguousarray(v, np.float32).tobytes()).decode()}
                  for k, v in arrs.items()}}
json.dump(out, open(dst, "w"))
print("wrote", dst, m.fv)
