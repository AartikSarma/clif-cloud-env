"""PHI rules from the local project SOP, shared by intermediates and the release check.

The name patterns match project-template/utils/clif_paths.py so both tools agree.
- Intermediates (zone 2) may keep join keys such as hospitalization_id, but no dates, times,
  geography or direct identifiers unless a column is explicitly allowed (with a reason in the
  README), and ages are top-coded at 90.
- Released tables (zone 4) also may not carry any identifier or name column.
"""

from __future__ import annotations

import re

# Column names that suggest PHI. Matched case-insensitively.
PHI_NAME_PATTERNS = {
    "date or time": r"dttm|(^|_)date($|_)|birth|(^|_)dob($|_)|_datetime$|_time$",
    "geography": r"zip|census|county|fips|state_code|latitude|longitude|address|geocode",
    "direct identifier": r"mrn|ssn|first_name|last_name|patient_name|phone|email",
}
# Extra patterns for released tables: no record identifiers or names at all.
RELEASE_ONLY_PATTERNS = {
    "identifier": r"(^|_)(id|ids)$",
    "name": r"(^|_)(name|names)$",
}
AGE_PATTERN = r"(^|_)age($|_)"
AGE_CAP = 90  # HIPAA Safe Harbor: ages over 89 are reported as 90


def column_reason(name: str, release: bool = False) -> str | None:
    """Why a column name looks like PHI, or None. `release=True` also flags IDs and names."""
    patterns = {**PHI_NAME_PATTERNS, **(RELEASE_ONLY_PATTERNS if release else {})}
    for reason, pattern in patterns.items():
        if re.search(pattern, name, flags=re.IGNORECASE):
            return reason
    return None


def is_age_column(name: str) -> bool:
    return re.search(AGE_PATTERN, name, flags=re.IGNORECASE) is not None


def phi_columns(df, allow=()) -> dict[str, str]:
    """Return {column: reason} for columns of a pandas or polars frame that look like PHI."""
    allow = set(allow)
    found = {}
    for col in df.columns:
        if col in allow:
            continue
        dtype = str(df[col].dtype).lower()
        if "datetime" in dtype or dtype.startswith("date") or "timestamp" in dtype:
            found[col] = "date or time type"
        elif reason := column_reason(col):
            found[col] = reason
        elif is_age_column(col):
            try:
                if float(df[col].max()) > AGE_CAP:
                    found[col] = f"age above {AGE_CAP}; top-code it with clifkit.top_code_age()"
            except (TypeError, ValueError):
                pass
    return found


def to_offsets(df, index_col: str = "admission_dttm", unit: str = "h", drop_index: bool = True):
    """Replace every *_dttm column of a pandas frame with time since index_col.

    Offsets count from admission by default (the SOP default). A project that uses another
    index time (ICU start, intubation) passes it here and says so in its README.
    New columns are named <col>_offset_<unit>, e.g. recorded_dttm -> recorded_offset_h.
    """
    import pandas as pd

    per = {"h": pd.Timedelta(hours=1), "d": pd.Timedelta(days=1), "min": pd.Timedelta(minutes=1)}[unit]
    if index_col not in df.columns:
        raise KeyError(f"index column {index_col!r} not in the frame; join it in first (e.g. from hospitalization)")
    out = df.copy()
    index = pd.to_datetime(out[index_col])
    for col in [c for c in out.columns if c.endswith("_dttm") and c != index_col]:
        out[col.removesuffix("_dttm") + f"_offset_{unit}"] = (pd.to_datetime(out[col]) - index) / per
        out = out.drop(columns=col)
    return out.drop(columns=index_col) if drop_index else out


def top_code_age(df, col: str = "age_at_admission", cap: int = AGE_CAP):
    """Top-code an age column of a pandas frame at 90."""
    out = df.copy()
    out[col] = out[col].clip(upper=cap)
    return out
