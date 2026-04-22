"""
DTWO CSV Loading Helper
========================
Handles delimiter detection, BOM stripping, whitespace cleaning,
and row-count reporting for all 4 footwear warehouse CSVs.

Delimiter map:
  Product.csv            → semicolon (;)
  Customer_Order.csv     → semicolon (;) + UTF-8 BOM
  Picking_Wave.csv       → semicolon (;) + UTF-8 BOM
  Storage_Location.csv   → comma (,)

Always open with encoding="utf-8-sig" to strip BOM automatically.
"""
from __future__ import annotations

import logging
from pathlib import Path

import pandas as pd

logger = logging.getLogger("dtwo.ingest.csv")

DELIMITER_MAP: dict[str, str] = {
    "Product.csv":          ";",
    "Customer_Order.csv":   ";",
    "Picking_Wave.csv":     ";",
    "Storage_Location.csv": ",",
}


def safe_read_csv(path: Path | str) -> pd.DataFrame:
    """
    Read a DTWO warehouse CSV with correct delimiter and encoding.

    - Strips BOM (utf-8-sig encoding)
    - Reads all columns as str first — caller is responsible for casting
    - Strips leading/trailing whitespace from column names and string values

    Raises FileNotFoundError if file missing.
    Raises ValueError if file is empty.
    """
    path = Path(path)
    if not path.exists():
        raise FileNotFoundError(f"CSV not found: {path}")

    delimiter = DELIMITER_MAP.get(path.name, ";")

    df = pd.read_csv(
        path,
        sep=delimiter,
        encoding="utf-8-sig",    # strips UTF-8 BOM automatically
        dtype=str,               # read everything as str — cast later
        keep_default_na=False,
        skipinitialspace=True,
    )

    if df.empty:
        raise ValueError(f"CSV is empty: {path}")

    # Strip whitespace from column names and string values
    df.columns = df.columns.str.strip()
    df = df.apply(
        lambda col: col.str.strip() if col.dtype == "object" else col
    )

    logger.info(
        f"Loaded {path.name}: {len(df):,} rows, columns={list(df.columns)}"
    )
    return df
