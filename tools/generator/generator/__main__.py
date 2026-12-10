"""uv run python -m generator [--seed 42] [--out output]"""

import argparse
from collections import Counter
from pathlib import Path

from . import generate
from .config import DEFAULT_SEED


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate test transactions and answer key.")
    parser.add_argument("--seed", type=int, default=DEFAULT_SEED)
    parser.add_argument("--out", type=Path, default=Path("output"))
    args = parser.parse_args()

    txns, paths = generate(args.seed, args.out)
    types = Counter(t.type for t in txns)
    anomalies = Counter(t.anomaly_type for t in txns if t.label == "anomaly")
    decoys = sum(t.label == "decoy" for t in txns)

    print(f"{len(txns):,} transactions, seed {args.seed}")
    for name, n in types.most_common():
        print(f"  {name:<12} {n:>5,}  {n / len(txns):5.1%}")
    total = sum(anomalies.values())
    print(f"{total} anomalies ({total / len(txns):.1%}), {decoys} decoys")
    for name, n in sorted(anomalies.items()):
        print(f"  {name:<20} {n:>3}")
    for p in paths.values():
        print(f"wrote {p}")


if __name__ == "__main__":
    main()
