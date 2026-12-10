"""Seeded test data for the AI Back Office. See docs/generator.md."""

from pathlib import Path

from .build import Builder
from .model import Txn
from .output import write_all


def generate(seed: int, out_dir: Path) -> tuple[list[Txn], dict[str, Path]]:
    txns = Builder(seed).build()
    return txns, write_all(txns, out_dir)
