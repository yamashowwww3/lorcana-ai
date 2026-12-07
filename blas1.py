"""Import this before numpy: one BLAS thread per process.

The games run in 4 worker processes, and each evaluates small batches with
a small net; letting every process start its own pool of BLAS threads made
matches several times slower (2 games: 17.7 s with the default threads,
4.9 s with one thread). Training also takes only seconds per epoch with one
thread, so the limit is set for everything.
"""
import os

for _v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ.setdefault(_v, "1")
