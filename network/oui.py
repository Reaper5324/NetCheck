import csv
import re
from functools import lru_cache
from pathlib import Path

OUI_DATASET_PATH = Path(__file__).resolve().parents[1] / "data" / "oui.csv"
_PREFIX_LENGTHS = (12, 9, 7, 6)


@lru_cache(maxsize=4)
def _load_oui_dataset(path):
    dataset_path = Path(path)
    if not dataset_path.is_file():
        return {}

    lookup = {}
    with dataset_path.open(encoding="utf-8-sig", newline="") as file:
        reader = csv.DictReader(file)
        if not {"prefix", "manufacturer"}.issubset(reader.fieldnames or []):
            raise ValueError(
                "OUI CSV must contain prefix and manufacturer columns"
            )

        for line_number, row in enumerate(reader, start=2):
            prefix = re.sub(r"[^0-9A-Fa-f]", "", row["prefix"] or "").upper()
            manufacturer = (row["manufacturer"] or "").strip()
            if not manufacturer:
                continue
            if len(prefix) not in _PREFIX_LENGTHS:
                raise ValueError(
                    f"Invalid OUI prefix on CSV line {line_number}"
                )
            lookup[prefix] = manufacturer
    return lookup


def lookup_manufacturer(mac_address, dataset_path=None):
    compact_mac = re.sub(
        r"[^0-9A-Fa-f]",
        "",
        str(mac_address or "")
    ).upper()
    if not re.fullmatch(r"[0-9A-F]{12}", compact_mac):
        return "Unknown"

    path = str(dataset_path or OUI_DATASET_PATH)
    lookup = _load_oui_dataset(path)
    for prefix_length in _PREFIX_LENGTHS:
        manufacturer = lookup.get(compact_mac[:prefix_length])
        if manufacturer:
            return manufacturer
    return "Unknown"
