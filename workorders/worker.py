"""Single-use local worker. Intentional termination affects this child process only."""
import argparse
import os
from .store import connection, process_one

STOP_CODE = 73


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("database")
    parser.add_argument("--stop", type=int, default=0)
    parser.add_argument("--boundary", choices=["before", "after"], default="after")
    args = parser.parse_args()

    def stop_before_commit(seq):
        if args.stop == seq and args.boundary == "before":
            os._exit(STOP_CODE)  # Intentionally leave the transaction unfinished.

    with connection(args.database) as db:
        while True:
            seq = process_one(db, stop_before_commit)
            if seq is None:
                return
            if seq == args.stop and args.boundary == "after":
                os._exit(STOP_CODE)


if __name__ == "__main__":
    main()
