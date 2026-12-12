"""LLM prompt templates for autocorrect tasks."""

import json
import re
from typing import Dict, List, Optional

# ─── Spelling Correction ───
# Fast, few-shot prompt for single-word spelling correction
SPELLING_PROMPT = """Correct the spelling of the given word. Return ONLY the corrected word, nothing else.

Examples:
teh -> the
recieve -> receive
accomodate -> accommodate
adress -> address
seperate -> separate
occured -> occurred
definately -> definitely
goverment -> government
suprise -> surprise
maintanance -> maintenance

Input: {word}
Output:"""

# ─── Grammar Correction ───
# Context-aware grammar correction for sentences
GRAMMAR_PROMPT = """Correct grammar, punctuation, and capitalization in the following text. Preserve the original meaning. Return ONLY the corrected text.

Context (previous text): {context}
Text to correct: {text}
Corrected:"""

# ─── Next-Word Prediction ───
# Predict next 1-3 words
PREDICTION_PROMPT = """Predict the next 1-3 words that would naturally follow the given text. Return a JSON array of strings.

Context: {context}
Predictions:"""

# ─── Smart Punctuation ───
# Fix common punctuation issues
PUNCTUATION_PROMPT = """Fix punctuation and capitalization in the text. Add missing apostrophes, fix double spaces, capitalize sentences. Return ONLY the corrected text.

Text: {text}
Corrected:"""

# ─── Auto-Capitalization ───
# Capitalize sentence starts and proper nouns
CAPITALIZATION_PROMPT = """Fix capitalization: capitalize first letter of sentences, proper nouns (names, places, I), and acronyms. Return ONLY the corrected text.

Text: {text}
Corrected:"""


# ─── Prompt Builders ───
def build_spelling_prompt(word: str) -> str:
    """Build prompt for spelling correction."""
    return SPELLING_PROMPT.format(word=word)


def build_grammar_prompt(text: str, context: str = "") -> str:
    """Build prompt for grammar correction."""
    ctx = context[-200:] if context else "(none)"
    return GRAMMAR_PROMPT.format(context=ctx, text=text)


def build_prediction_prompt(context: str) -> str:
    """Build prompt for next-word prediction."""
    ctx = context[-100:] if context else "(none)"
    return PREDICTION_PROMPT.format(context=ctx)


def build_punctuation_prompt(text: str) -> str:
    """Build prompt for punctuation fixing."""
    return PUNCTUATION_PROMPT.format(text=text)


def build_capitalization_prompt(text: str) -> str:
    """Build prompt for capitalization fixing."""
    return CAPITALIZATION_PROMPT.format(text=text)


# ─── Response Parsers ───
def parse_spelling_response(response: str) -> str:
    """Extract corrected word from spelling response."""
    # Take first line, strip whitespace and punctuation
    line = response.strip().split("\n")[0]
    # Remove any trailing punctuation that isn't part of the word
    line = line.strip(" .,;:!?)")
    return line


def parse_grammar_response(response: str) -> str:
    """Extract corrected text from grammar response."""
    # Take first non-empty line that doesn't start with known prefixes
    for line in response.strip().split("\n"):
        line = line.strip()
        if not line:
            continue
        lower = line.lower()
        if lower.startswith("corrected:"):
            return line[10:].strip()
        if lower.startswith("output:"):
            return line[7:].strip()
        if lower.startswith("result:"):
            return line[7:].strip()
        return line
    return response.strip()


def parse_prediction_response(response: str) -> List[str]:
    """Extract predictions from response."""
    try:
        # Try to find JSON array
        match = re.search(r'\[.*?\]', response, re.DOTALL)
        if match:
            predictions = json.loads(match.group())
            return [str(p).strip() for p in predictions if str(p).strip()][:3]
    except Exception:
        pass

    # Fallback: split by newlines/commas
    words = []
    for part in re.split(r'[\n,]+', response):
        word = part.strip().strip(' "\'')
        if word and not word.lower().startswith(("prediction", "output", "result")):
            words.append(word)
        if len(words) >= 3:
            break
    return words


def parse_punctuation_response(response: str) -> str:
    """Extract corrected text from punctuation response."""
    return parse_grammar_response(response)


def parse_capitalization_response(response: str) -> str:
    """Extract corrected text from capitalization response."""
    return parse_grammar_response(response)


# ─── Quick Rules (no LLM needed) ───
SMART_PUNCTUATION_RULES = [
    # (pattern, replacement)
    (r"\bdont\b", "don't"),
    (r"\bwont\b", "won't"),
    (r"\bcant\b", "can't"),
    (r"\bisnt\b", "isn't"),
    (r"\baren't\b", "aren't"),
    (r"\bwasnt\b", "wasn't"),
    (r"\bwerent\b", "weren't"),
    (r"\bhasnt\b", "hasn't"),
    (r"\bhavent\b", "haven't"),
    (r"\bhadnt\b", "hadn't"),
    (r"\bdoesnt\b", "doesn't"),
    (r"\bdidnt\b", "didn't"),
    (r"\bwouldnt\b", "wouldn't"),
    (r"\bshouldnt\b", "shouldn't"),
    (r"\bcouldnt\b", "couldn't"),
    (r"\bim\b", "I'm"),
    (r"\byoure\b", "you're"),
    (r"\btheyre\b", "they're"),
    (r"\bwe're\b", "we're"),
    (r"\bwhats\b", "what's"),
    (r"\bwhos\b", "who's"),
    (r"\bwheres\b", "where's"),
    (r"\bwhens\b", "when's"),
    (r"\bwhys\b", "why's"),
    (r"\bhows\b", "how's"),
    (r"\blets\b", "let's"),
    (r"\bthats\b", "that's"),
    (r"\bheres\b", "here's"),
    (r"\btheres\b", "there's"),
    (r"\bwhatevers\b", "whatever's"),
    (r"  +", " "),  # Multiple spaces -> single
    (r"\.\.+", "."),  # Multiple periods -> single
    (r",,+", ","),  # Multiple commas -> single
]

CAPITALIZATION_RULES = [
    # Capitalize first letter after sentence end (but not at start of string)
    (r"(?<=[.!?]\s)([a-z])", lambda m: m.group(1).upper()),
    # Capitalize standalone 'i'
    (r"\bi\b", "I"),
    # Common proper nouns (basic set)
    (r"\b(monday|tuesday|wednesday|thursday|friday|saturday|sunday)\b", lambda m: m.group(1).capitalize()),
    (r"\b(january|february|march|april|may|june|july|august|september|october|november|december)\b", lambda m: m.group(1).capitalize()),
]


def apply_smart_punctuation(text: str) -> str:
    """Apply rule-based smart punctuation fixes."""
    result = text
    for pattern, repl in SMART_PUNCTUATION_RULES:
        result = re.sub(pattern, repl, result, flags=re.IGNORECASE)
    return result


def apply_capitalization(text: str) -> str:
    """Apply rule-based capitalization fixes."""
    result = text
    for pattern, repl in CAPITALIZATION_RULES:
        result = re.sub(pattern, repl, result)
    return result