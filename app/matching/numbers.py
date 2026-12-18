"""Spelled Indonesian numbers to digits, so the ranker sees "tenda 4 orang" for "tenda empat orang".

Covers 1 to 199: units (satu ... sembilan), sepuluh, sebelas, "<unit> belas", "<unit> puluh [unit]",
seratus, and "<unit> ratus [...]". Words are matched whole and in lower case; anything else is left
as typed. "nol" is not converted. Pure function, no I/O.

    spelled_to_digits("tenda empat orang")           -> "tenda 4 orang"
    spelled_to_digits("carrier enam puluh liter")    -> "carrier 60 liter"
    spelled_to_digits("kursi dua belas")             -> "kursi 12"
"""

_UNITS = {
    "satu": 1, "dua": 2, "tiga": 3, "empat": 4, "lima": 5,
    "enam": 6, "tujuh": 7, "delapan": 8, "sembilan": 9,
}


def _below_hundred(words: list[str], i: int) -> tuple[int, int]:
    """(value, words used) of a number from 1 to 99 starting at words[i], or (0, 0)."""
    if i >= len(words):
        return 0, 0
    word = words[i]
    after = words[i + 1] if i + 1 < len(words) else ""
    if word == "sepuluh":
        return 10, 1
    if word == "sebelas":
        return 11, 1
    if word in _UNITS and after == "belas":
        return 10 + _UNITS[word], 2
    if word in _UNITS and after == "puluh":
        tail = words[i + 2] if i + 2 < len(words) else ""
        if tail in _UNITS:
            return _UNITS[word] * 10 + _UNITS[tail], 3
        return _UNITS[word] * 10, 2
    if word in _UNITS:
        return _UNITS[word], 1
    return 0, 0


def _number_at(words: list[str], i: int) -> tuple[int, int]:
    """(value, words used) of the number starting at words[i], or (0, 0)."""
    word = words[i]
    if word == "seratus":
        hundreds, used = 100, 1
    elif word in _UNITS and i + 1 < len(words) and words[i + 1] == "ratus":
        hundreds, used = _UNITS[word] * 100, 2
    else:
        return _below_hundred(words, i)
    rest, rest_used = _below_hundred(words, i + used)
    return hundreds + rest, used + rest_used


def spelled_to_digits(text: str) -> str:
    """`text` with every spelled number replaced by its digits; spaces are collapsed to one."""
    words = text.split()
    lowered = [w.lower() for w in words]
    out: list[str] = []
    i = 0
    while i < len(words):
        value, used = _number_at(lowered, i)
        if used:
            out.append(str(value))
            i += used
        else:
            out.append(words[i])
            i += 1
    return " ".join(out)