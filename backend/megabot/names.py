"""Filename rules shared by the Renamer and optional Manager modes."""
import re

EXT = re.compile(r"\.(?=[A-Za-z0-9]*[A-Za-z])[A-Za-z0-9]{1,5}$")


def new_name(name, prefix, keep_old, is_file=True):
    """Replace the name or retain it after the prefix; preserve file extensions."""
    match = EXT.search(name) if is_file else None
    ext = match.group(0) if match and match.start() > 0 else ""
    if keep_old:
        if name.startswith(prefix):
            return None
        sep = "" if prefix[-1] in " ._-" else " "
        return f"{prefix}{sep}{name}"
    result = f"{prefix}{ext}"
    return None if result == name else result
