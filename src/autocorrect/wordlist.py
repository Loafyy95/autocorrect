"""Built-in English word list, in two tiers.

- Core: the symspell frequency dictionary (~82k common words, trusted at
  any length — this is where "teh" is deliberately absent).
- Extended: the downloaded ~420k-word list, trusted only for words of 5+
  letters so short archaic/variant entries ("teh", "yoy") can't disable
  corrections.
"""

import threading

from .constants import WORDLIST_FILE

_lock = threading.Lock()
_core = None
_extended = None

# Frequent misspellings that appear in raw word lists; never treated as valid
_TYPO_BLOCK = {
    "teh", "recieve", "adress", "seperate", "acheive", "beleive", "occured",
    "untill", "becuase", "thier", "freind", "tommorow", "definately",
    "neccessary", "comming", "wich", "alot", "buisness", "foriegn",
    "goverment", "enviroment", "rythm", "concious", "existance", "independant",
}


def _load() -> None:
    global _core, _extended
    if _core is not None:
        return
    with _lock:
        if _core is not None:
            return
        core = set()
        try:
            import importlib.resources
            resource = importlib.resources.files("symspellpy").joinpath(
                "frequency_dictionary_en_82_765.txt"
            )
            with resource.open("r", encoding="utf-8") as f:
                for line in f:
                    term = line.split()
                    if term:
                        core.add(term[0].lower())
        except Exception:
            pass

        extended = set()

        def add_lines(fp):
            for line in fp:
                w = line.strip().lower()
                if len(w) >= 4:  # 4+ keeps "teh"/"yoy" correctable, admits 4-letter names
                    extended.add(w)

        # Package-bundled wordlist first; app-dir copy as a fallback
        loaded = False
        try:
            import importlib.resources
            res = importlib.resources.files("autocorrect").joinpath("data/wordlist.txt")
            with res.open("r", encoding="utf-8", errors="ignore") as f:
                add_lines(f)
            loaded = True
        except Exception:
            pass
        if not loaded:
            try:
                if WORDLIST_FILE.exists():
                    with open(WORDLIST_FILE, encoding="utf-8", errors="ignore") as f:
                        add_lines(f)
            except Exception:
                pass

        _core = core
        _extended = extended


def is_english_word(word: str) -> bool:
    """True if the word is a recognized English word."""
    w = word.strip().lower()
    if w in _TYPO_BLOCK:
        return False
    _load()
    # Extended entries are trusted from 4 letters up ("teh"/"yoy" stay correctable)
    return w in _core or (len(w) >= 4 and w in _extended)


def word_count() -> int:
    """Total size of the merged dictionary (for stats display)."""
    _load()
    return len(_core | _extended)
