"""Retrain a model's value nets on recorded games with a chosen label.

Used for controlled comparisons: the same start, data and epochs, one
setting changed (e.g. --margin-w 0: the label is the game result only,
instead of 0.8 * win + 0.2 * lore margin).

Usage: python3 retrain.py START.npz OUT.npz --margin-w 0.0 [--data "glob;glob"]
"""
import blas1  # noqa: F401
import argparse
import glob
import os

from model import Model
from play_lib import HERE
from train_v2 import train_model

DATA = ("selfplay/rr/*.npz;selfplay/loop/g*/*.npz;selfplay/loop2/g*/*.npz;selfplay/loop3/g*/*.npz;"
        "selfplay/hand/g*/*.npz;selfplay/pol/g*/*.npz")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("start")
    ap.add_argument("out")
    ap.add_argument("--margin-w", type=float, default=0.2)
    ap.add_argument("--data", default=DATA)
    ap.add_argument("--epochs", type=int, default=2)
    ap.add_argument("--lr", type=float, default=3e-4)
    ap.add_argument("--l2", type=float, default=1e-3)
    ap.add_argument("--seed", type=int, default=0)
    args = ap.parse_args()
    files = []
    for pat in args.data.split(";"):
        files += glob.glob(os.path.join(HERE, pat))
    m = Model.load(os.path.join(HERE, args.start))
    v = train_model(m, files, epochs=args.epochs, lr=args.lr, lr_min=args.lr / 10, seed=args.seed, l2=args.l2,
                    val_frac=0.125, keep_start=False, margin_w=args.margin_w)
    m.save(os.path.join(HERE, args.out), val_loss=v, margin_w=args.margin_w, data=args.data)
    print("saved", args.out, v, flush=True)


if __name__ == "__main__":
    main()
