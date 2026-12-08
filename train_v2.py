"""Supervised training of version-2 value nets from recorded games.

Reads the .npz files written by play_lib (features of the position after
each decision, the game result and the final lore margin) and fits one net
per side. Label = 0.8 * win + 0.2 * lore margin (scaled to 0..1), as before.
Files are split into train / validation by file (games in a file never
appear on both sides of the split).

Usage:
  python3 train_v2.py OUT.npz [--init MODEL.npz] [--mull-from MODEL.npz] GLOB [GLOB ...]
"""
import blas1  # noqa: F401  (one BLAS thread per process; must come before numpy)
import argparse
import glob
import os
import random
import time
import zlib

import numpy as np

from agent import SIDES
from model import Model

HERE = os.path.dirname(os.path.abspath(__file__))


def label(win, margin, margin_w=0.2):
    """margin_w = 0: the label is the game result only (pure win probability)."""
    return ((1 - margin_w) * win + margin_w * np.clip((margin + 20) / 40, 0, 1)).astype(np.float32)


def load_files(files, teacher_w=0.0, key="X", margin_w=0.2):
    """teacher_w: weight of the teacher's value in the label, for files
    recorded with a teacher (knowledge carried over from an older model).
    key: "X" for version-2 features, "X1" for version 1 (files recorded
    before both were kept have only "X" and are skipped for version 1)."""
    data = {s: {"X": [], "y": []} for s in SIDES}
    for f in files:
        z = np.load(f)
        for s in SIDES:
            if key + "_" + s not in z.files:
                continue
            X = z[key + "_" + s]
            if len(X) == 0:
                continue
            y = label(z["win_" + s], z["margin_" + s], margin_w)
            if teacher_w > 0 and ("tv_" + s) in z.files:
                y = (1 - teacher_w) * y + teacher_w * z["tv_" + s]
            data[s]["X"].append(X)
            data[s]["y"].append(y.astype(np.float32))
    out = {}
    for s in SIDES:
        if data[s]["X"]:
            out[s] = (np.concatenate(data[s]["X"]), np.concatenate(data[s]["y"]))
        else:
            out[s] = (None, None)
    return out


def logloss(net, X, y, bs=8192):
    ps = []
    for i in range(0, len(y), bs):
        ps.append(net.predict(X[i:i + bs].astype(np.float32)))
    p = np.clip(np.concatenate(ps), 1e-6, 1 - 1e-6)
    return float(-(y * np.log(p) + (1 - y) * np.log(1 - p)).mean())


def fit(net, X, y, Xv, yv, epochs=6, lr=1e-3, bs=512, seed=0, log=print, lr_min=1e-4, l2=1e-5, keep_start=True):
    """Returns the best validation loss; the net ends with the weights of the
    best epoch. keep_start: the starting weights count as a candidate too
    (with keep_start=False the net always ends trained, and the gate judges)."""
    rng = np.random.default_rng(seed)
    n = len(y)
    steps = max(1, n // bs)
    v0 = logloss(net, Xv, yv) if Xv is not None else None
    best = (v0, net.get()) if keep_start else (None, None)
    log(f"  start val {v0}")
    for ep in range(epochs):
        # cosine decay from lr to lr_min over all epochs
        perm = rng.permutation(n)
        t = time.time()
        losses = []
        for k in range(steps):
            frac = (ep * steps + k) / (epochs * steps)
            cur = lr_min + 0.5 * (lr - lr_min) * (1 + np.cos(np.pi * frac))
            idx = perm[k * bs:(k + 1) * bs]
            losses.append(net.train_batch(X[idx].astype(np.float32), y[idx], lr=cur, l2=l2))
        v = logloss(net, Xv, yv) if Xv is not None else None
        log(f"  epoch {ep + 1}: train {np.mean(losses[-200:]):.4f} val {v} ({time.time() - t:.0f}s)")
        if v is not None and (best[0] is None or v < best[0]):
            best = (v, net.get())
    if best[1] is not None:
        net.set(best[1])
    return best[0]


def train_model(model, files, epochs=6, lr=1e-3, val_frac=0.05, seed=0, log=print, teacher_w=0.0, lr_min=1e-4, l2=1e-5,
                val_only=None, keep_start=True, margin_w=0.2):
    """val_only: a substring of the paths of the files that may be validation
    files (the games of the running loop: no net has trained on them yet).
    Older files then all go to training."""
    key = "X" if model.fv == 2 else "X1"
    files = sorted(files)
    # A file is a validation file or a training file for good, decided by a
    # hash of its path. (The loops used to draw a new split every
    # generation: files the net had trained on came back as validation, the
    # untrained net looked best on them, and most generations ended with the
    # weights they started with.)
    k = max(2, round(1 / val_frac)) if val_frac > 0 else 0
    if k and len(files) > 4:
        def is_val(f):
            if val_only and val_only not in os.path.abspath(f):
                return False
            return zlib.crc32(os.path.relpath(f, HERE).encode()) % k == 0
        vfiles = [f for f in files if is_val(f)]
        tfiles = [f for f in files if not is_val(f)]
    else:
        vfiles, tfiles = [], files
    tr = load_files(tfiles, teacher_w, key, margin_w)
    va = load_files(vfiles, teacher_w, key, margin_w) if vfiles else {s: (None, None) for s in SIDES}
    res = {}
    for s in SIDES:
        X, y = tr[s]
        Xv, yv = va[s]
        if X is None:
            log(f"{s}: no data with {key} features, net left as it was")
            res[s] = None
            continue
        log(f"{s}: {len(y)} train positions, {0 if yv is None else len(yv)} validation")
        res[s] = fit(model.nets[s], X, y, Xv, yv, epochs=epochs, lr=lr, seed=seed, log=log, lr_min=lr_min, l2=l2,
                     keep_start=keep_start)
    return res


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("out")
    ap.add_argument("globs", nargs="+")
    ap.add_argument("--init", default="")
    ap.add_argument("--mull-from", default="checkpoints/model_s10000.npz")
    ap.add_argument("--epochs", type=int, default=6)
    ap.add_argument("--lr", type=float, default=1e-3)
    ap.add_argument("--h", default="256,128")
    args = ap.parse_args()
    files = sorted({f for g in args.globs for f in glob.glob(g)})
    print(len(files), "files")
    if args.init:
        model = Model.load(args.init)
    else:
        h1, h2 = (int(x) for x in args.h.split(","))
        model = Model.new(2, h1, h2)
    src = Model.load(args.mull_from)
    model.mnets = src.mnets
    res = train_model(model, files, epochs=args.epochs, lr=args.lr)
    print("validation loss", res)
    model.save(args.out, trained_on=len(files), val_loss=res)
    print("saved", args.out)


if __name__ == "__main__":
    main()
