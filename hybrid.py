"""Combine the value nets of two models side by side.

Usage: python3 hybrid.py OUT.npz ES_FROM.npz RS_FROM.npz
The ES value net comes from the first model, the RS value net and the
mulligan nets from the second (both must use the same feature version).
In the second loop the candidates kept doing better as ES than as RS
against the best, so the candidate's ES net with the best's RS net is
worth a test.
"""
import blas1  # noqa: F401
import sys

from model import Model

out, es_from, rs_from = sys.argv[1:4]
a, b = Model.load(es_from), Model.load(rs_from)
assert a.fv == b.fv, "both models must use the same features"
m = b.copy()
m.nets["ES"] = a.copy().nets["ES"]
m.meta.update(hybrid={"ES": es_from, "RS": rs_from})
m.save(out)
print("saved", out)
