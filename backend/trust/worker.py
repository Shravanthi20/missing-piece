"""
Run one queue worker per store:

    python -m trust.worker --store 1
    python -m trust.worker --store 2

Each reads its store's stream (events:{db}:store:{id}) with XREADGROUP and re-plans that store's day.
"""
import argparse

from trust.queue import run_worker

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Missing Piece queue worker (one per store)")
    parser.add_argument("--store", type=int, required=True)
    parser.add_argument("--consumer", default=None)
    args = parser.parse_args()
    run_worker(args.store, args.consumer)
