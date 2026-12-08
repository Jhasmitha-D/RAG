"""File -> Markdown converters (Phase 3).

python -m converter [files/folders] [--out data/markdown] [--provider api|local] [--workers 4] [--force]
"""
from .core import (DEFAULT_INPUT, DEFAULT_OUTPUT, TYPES, collect, convert_and_save, convert_batch,
                   convert_file, file_type)

__all__ = ["DEFAULT_INPUT", "DEFAULT_OUTPUT", "TYPES", "collect", "convert_and_save", "convert_batch",
           "convert_file", "file_type"]
