import os
import re

CASES = ("upper", "lower", "title", "sentence")


def split_ext(name):
    stem, ext = os.path.splitext(name)
    return (stem, ext) if stem else (name, "")


def natural_key(s):
    return [int(t) if t.isdigit() else t.lower() for t in re.split(r"(\d+)", s)]


def parse_pair(text):
    if "|" not in text:
        raise ValueError("Use the format: <code>old | new</code>")
    a, b = text.split("|", 1)
    return unquote(a.strip()), unquote(b.strip())


def unquote(s):
    if len(s) >= 2 and s[0] == s[-1] and s[0] in "\"'":
        return s[1:-1]
    return s


def apply_case(stem, mode):
    if mode == "upper":
        return stem.upper()
    if mode == "lower":
        return stem.lower()
    if mode == "title":
        return stem.title()
    return stem[:1].upper() + stem[1:].lower()


def plan(mode, args, names):
    """Return list of new names (same order as names). Raises ValueError on bad args."""
    if mode == "prefix":
        return [args + n for n in names]
    if mode == "suffix":
        return [f"{s}{args}{e}" for s, e in map(split_ext, names)]
    if mode in ("replace", "remove"):
        old, new = parse_pair(args) if mode == "replace" else (unquote(args), "")
        if not old:
            raise ValueError("Text to find cannot be empty")
        return [n.replace(old, new) for n in names]
    if mode == "regex":
        pat, repl = parse_pair(args)
        try:
            rx = re.compile(pat)
            return [rx.sub(repl, n) for n in names]
        except re.error as e:
            raise ValueError(f"Bad regex: {e}")
    if mode == "case":
        if args not in CASES:
            raise ValueError("Use one of: upper, lower, title, sentence")
        return [apply_case(s, args) + e for s, e in map(split_ext, names)]
    if mode == "number":
        return plan_number(args, names)
    raise ValueError("Unknown mode")


def plan_number(args, names):
    parts = args.rsplit(None, 2)
    template, start, pad = args, 1, None
    if len(parts) == 3 and parts[1].isdigit() and parts[2].isdigit():
        template, start, pad = parts[0], int(parts[1]), int(parts[2])
    elif len(parts) >= 2 and parts[-1].isdigit():
        template, start = args.rsplit(None, 1)[0], int(parts[-1])
    if "{n}" not in template:
        raise ValueError("Template must contain {n}, e.g. <code>Episode {n}</code>")
    pad = pad or max(2, len(str(start + len(names) - 1)))
    order = sorted(range(len(names)), key=lambda i: natural_key(names[i]))
    out = [""] * len(names)
    for idx, i in enumerate(order):
        stem, ext = split_ext(names[i])
        out[i] = template.replace("{n}", str(start + idx).zfill(pad)).replace("{name}", stem) + ext
    return out
