"""The three French cities divided into numbered arrondissements (Paris, Lyon, Marseille): one rule for all of them, used by every source
to turn "Lyon 3", "Paris 15ème" or a postal code into the same district label and postal code. Nothing else is special-cased."""
import re

# key -> (name, postal code of the zeroth arrondissement, how many there are)
DIVIDED = {"paris": ("Paris", 75000, 20), "lyon": ("Lyon", 69000, 9), "marseille": ("Marseille", 13000, 16)}
NAMES = "|".join(DIVIDED)
TEXT = re.compile(rf"\b({NAMES})\s+0?(\d{{1,2}})(?:er|e|ème|eme)?\b", re.I)


def label(key, n):
    return f"{DIVIDED[key][0]} {n}{'er' if n == 1 else 'e'}"


def of(key, n):
    """(label, postal code) of the n-th arrondissement of a divided city, or None when there is no such one."""
    key = str(key).lower()
    if key not in DIVIDED:
        return None
    n = int(n)
    return (label(key, n), str(DIVIDED[key][1] + n)) if 1 <= n <= DIVIDED[key][2] else None


def parse(text):
    """The first "<City> <n>" in a text, as (label, postal code)."""
    for m in TEXT.finditer(text or ""):
        found = of(m.group(1), m.group(2))
        if found:
            return found
    return None


def from_postal(postal, city=None):
    """The arrondissement label for a postal code, when the postal code is one (and, if a city name is given, when it is that city's)."""
    if not postal or not str(postal).isdigit():
        return None
    for key, (name, base, count) in DIVIDED.items():
        n = int(postal) - base
        if 1 <= n <= count and (city is None or city.strip().lower() == key):
            return label(key, n)
    return None
