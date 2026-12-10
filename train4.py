"""Training of the four-deck model (Model4) on games recorded by play4.

  python train4.py OUT GLOB [GLOB...] [--init MODEL] [--epochs 4]

Value net: every recorded position of every deck and matchup, labelled
with the game result of the player to judge (and a little of the lore
margin, margin_w). Mulligan net: the recorded mulligans (kept cards,
matchup, who starts) -> won or lost.
"""
import argparse
import glob
import json
import os
import zlib

import numpy as np

import engine4 as E
import envdecks4
from features4 import MULL4_DIM, mull_feat4
from model4 import Model4
from train_v2 import fit, logloss

HERE = os.path.dirname(os.path.abspath(__file__))


def label(win, margin, margin_w):
    return ((1 - margin_w) * win + margin_w * np.clip((margin + 20) / 40, 0, 1)).astype(np.float32)


def split(files, val_frac=0.1, val_only=None):
    """A file is a validation file for good, by a hash of its path; with
    val_only, only files whose path contains it can be (new games)."""
    k = max(2, round(1 / val_frac))

    def is_val(f):
        if val_only and val_only not in os.path.abspath(f):
            return False
        return zlib.crc32(os.path.relpath(f, HERE).encode()) % k == 0
    return [f for f in files if not is_val(f)], [f for f in files if is_val(f)]


def load(files, margin_w, teacher_w=0.0):
    """teacher_w: weight of a teacher's value (z["T"], NaN where none) in the label.
    The positions go straight into one array (the sizes are read first from
    the small "win" arrays): a list of arrays plus their concatenation held
    twice the memory, and the four-deck loop's 1,200 files are about 4.4 GB."""
    sizes = []
    for f in files:
        with np.load(f) as z:
            sizes.append(len(z["win"]))
    n = sum(sizes)
    if n == 0:
        return None, None
    X = y = None
    i = 0
    for f, k in zip(files, sizes):
        if k == 0:
            continue
        with np.load(f) as z:
            x = z["X"]
            if X is None:
                X = np.empty((n, x.shape[1]), x.dtype)
                y = np.empty(n, np.float32)
            X[i:i + k] = x
            lab = label(z["win"], z["margin"], margin_w)
            if teacher_w > 0 and "T" in z.files:
                t = z["T"]
                m = ~np.isnan(t)
                lab[m] = (1 - teacher_w) * lab[m] + teacher_w * t[m]
            y[i:i + k] = lab
        i += k
    return X, y


def load_teacher(files):
    """The positions that carry a teacher's value (z["T"]): X, teacher value, game result."""
    X, T, Y = [], [], []
    for f in files:
        z = np.load(f)
        if "T" not in z.files:
            continue
        t = z["T"]
        k = ~np.isnan(t)
        if k.any():
            X.append(z["X"][k]); T.append(t[k]); Y.append(z["win"][k])
    if not X:
        return None, None, None
    return np.concatenate(X), np.concatenate(T).astype(np.float32), np.concatenate(Y)


def load_mulls(files):
    X, y = [], []
    for f in files:
        js = f[:-4] + ".json" if f.endswith(".npz") else f
        if not os.path.exists(js):
            continue
        for m in json.load(open(js)).get("mulls", []):
            s_me, s_op, hand, put, first, won = m[:6]
            if s_me not in E.SIDES:
                continue        # an environment deck's own mulligan: not ours to learn
            if s_op not in E.DECKS:
                envdecks4.ensure(s_op)
            X.append(mull_feat4(s_me, s_op, hand, put, first))
            y.append(won)
    if not X:
        return None, None
    return np.asarray(X, np.float32), np.asarray(y, np.float32)


def train(model, files, epochs=4, lr=1e-3, lr_min=1e-4, l2=1e-4, margin_w=0.0, val_only=None, seed=0,
          keep_start=False, log=print, mull=True, teacher_w=0.0, distil_epochs=0):
    """distil_epochs: after the training on every position, a second pass on
    the positions that carry a teacher's value only, with that value as the
    label (the ES/RS champion's judgement of ES vs RS positions: a soft label
    the net cannot learn by heart, unlike a game result)."""
    tf, vf = split(sorted(files), val_only=val_only)
    X, y = load(tf, margin_w, teacher_w)
    Xv, yv = load(vf, margin_w) if vf else (None, None)      # validation: the game results only
    log(f"value: {len(y)} train positions, {0 if yv is None else len(yv)} validation ({len(tf)}+{len(vf)} files)")
    v = fit(model.net, X, y, Xv, yv, epochs=epochs, lr=lr, lr_min=lr_min, l2=l2, seed=seed, log=log,
            keep_start=keep_start)
    del X
    if distil_epochs:
        Xt, Tt, _ = load_teacher(tf)
        Xtv, Ttv, Ytv = load_teacher(vf) if vf else (None, None, None)
        if Xt is not None and len(Tt) > 1000:
            log(f"distil: {len(Tt)} positions with the teacher's value as label, {0 if Ttv is None else len(Ttv)} validation")
            if Xtv is not None:
                Xtv = Xtv.astype(np.float32)
                log(f"  before: result loss {logloss(model.net, Xtv, Ytv):.4f} on those validation positions")
            fit(model.net, Xt, Tt, Xtv, Ttv, epochs=distil_epochs, lr=lr, lr_min=lr_min, l2=l2, seed=seed,
                log=log, keep_start=False)
            if Xtv is not None:
                log(f"  after: result loss {logloss(model.net, Xtv, Ytv):.4f} on those validation positions")
            if Xv is not None:
                v = logloss(model.net, Xv.astype(np.float32), yv)
                log(f"  all validation positions after distil: {v}")
        del Xt, Xtv
    del Xv
    vm = None
    if mull:
        mX, my = load_mulls(tf)
        mXv, myv = load_mulls(vf) if vf else (None, None)
        if mX is not None and len(my) > 200:
            log(f"mulligan: {len(my)} train, {0 if myv is None else len(myv)} validation")
            vm = fit(model.mnet, mX, my, mXv, myv, epochs=max(4, epochs * 2), lr=lr, lr_min=lr_min, l2=l2,
                     bs=256, seed=seed, log=log, keep_start=keep_start)
    return v, vm


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("out")
    ap.add_argument("globs", nargs="+")
    ap.add_argument("--init", default="")
    ap.add_argument("--epochs", type=int, default=4)
    ap.add_argument("--lr", type=float, default=1e-3)
    ap.add_argument("--margin-w", type=float, default=0.0)
    ap.add_argument("--h", default="256,128")
    args = ap.parse_args()
    files = sorted({f for g in args.globs for f in glob.glob(g)})
    model = Model4.load(args.init) if args.init else Model4.new(*(int(x) for x in args.h.split(",")))
    v, vm = train(model, files, epochs=args.epochs, lr=args.lr, margin_w=args.margin_w)
    model.save(args.out, val_loss=v, mull_val_loss=vm, trained_on=len(files))
    print("saved", args.out, v, vm)


if __name__ == "__main__":
    main()
