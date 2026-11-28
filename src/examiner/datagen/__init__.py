"""Synthetic data generator (seed 42). Pure Python: no Spark needed, so it is unit-testable.

Usage:
    from examiner.datagen import generate_all, write_landing_files
    data = generate_all(seed=42)
    write_landing_files(data, "/Volumes/<catalog>/reference/landing", drop=1)
"""

from .generate import generate_all
from .reference import REFERENCE_DDL
from .training import TRAINING_DDL
from .writer import write_landing_files

__all__ = ["generate_all", "write_landing_files", "REFERENCE_DDL", "TRAINING_DDL"]
