"""Tests for prompts module."""

import pytest

from autocorrect.prompts import (
    build_spelling_prompt, build_grammar_prompt, build_prediction_prompt,
    parse_spelling_response, parse_grammar_response, parse_prediction_response,
    apply_smart_punctuation, apply_capitalization,
    SMART_PUNCTUATION_RULES, CAPITALIZATION_RULES
)


class TestPromptBuilders:
    """Test prompt building functions."""

    def test_build_spelling_prompt(self):
        prompt = build_spelling_prompt("teh")
        assert "teh" in prompt
        assert "Input:" in prompt
        assert "Output:" in prompt

    def test_build_grammar_prompt(self):
        prompt = build_grammar_prompt("He go to school", "Yesterday ")
        assert "He go to school" in prompt
        assert "Yesterday" in prompt
        assert "Corrected:" in prompt

    def test_build_prediction_prompt(self):
        prompt = build_prediction_prompt("I want to")
        assert "I want to" in prompt
        assert "Predictions:" in prompt


class TestResponseParsers:
    """Test response parsing functions."""

    def test_parse_spelling_response(self):
        assert parse_spelling_response("the") == "the"
        assert parse_spelling_response("the\n") == "the"
        assert parse_spelling_response("  the  ") == "the"
        assert parse_spelling_response("the.") == "the"
        assert parse_spelling_response("the\nmore text") == "the"

    def test_parse_grammar_response(self):
        assert parse_grammar_response("He goes to school.") == "He goes to school."
        assert parse_grammar_response("Corrected: He goes to school.") == "He goes to school."
        assert parse_grammar_response("Output: He goes to school.") == "He goes to school."
        assert parse_grammar_response("\n\nHe goes to school.") == "He goes to school."

    def test_parse_prediction_response(self):
        # JSON array
        result = parse_prediction_response('["to", "go", "home"]')
        assert result == ["to", "go", "home"]

        # Newline separated
        result = parse_prediction_response("to\ngo\nhome")
        assert result == ["to", "go", "home"]

        # Comma separated
        result = parse_prediction_response("to, go, home")
        assert result == ["to", "go", "home"]

        # With extra text
        result = parse_prediction_response("Predictions:\nto\ngo\nhome")
        assert result == ["to", "go", "home"]


class TestSmartPunctuation:
    """Test smart punctuation rules."""

    def test_contractions(self):
        assert apply_smart_punctuation("dont") == "don't"
        assert apply_smart_punctuation("wont") == "won't"
        assert apply_smart_punctuation("cant") == "can't"
        assert apply_smart_punctuation("isnt") == "isn't"
        assert apply_smart_punctuation("im") == "I'm"
        assert apply_smart_punctuation("youre") == "you're"
        assert apply_smart_punctuation("theyre") == "they're"
        assert apply_smart_punctuation("whats") == "what's"
        assert apply_smart_punctuation("lets") == "let's"
        assert apply_smart_punctuation("thats") == "that's"

    def test_multiple_spaces(self):
        assert apply_smart_punctuation("hello   world") == "hello world"
        assert apply_smart_punctuation("a  b  c") == "a b c"

    def test_multiple_punctuation(self):
        assert apply_smart_punctuation("hello..") == "hello."
        assert apply_smart_punctuation("hello,,,") == "hello,"

    def test_case_insensitive(self):
        assert apply_smart_punctuation("DONT") == "don't"
        assert apply_smart_punctuation("Wont") == "won't"


class TestCapitalization:
    """Test capitalization rules."""

    def test_sentence_start(self):
        assert apply_capitalization("hello. world") == "hello. World"
        assert apply_capitalization("hello! world") == "hello! World"
        assert apply_capitalization("hello? world") == "hello? World"

    def test_standalone_i(self):
        assert apply_capitalization("i am here") == "I am here"
        assert apply_capitalization("hello i am here") == "hello I am here"

    def test_days_months(self):
        assert apply_capitalization("on monday") == "on Monday"
        assert apply_capitalization("in january") == "in January"
        assert apply_capitalization("friday the 13th") == "Friday the 13th"

    def test_combined(self):
        text = "i went to paris on monday. it was great."
        result = apply_capitalization(text)
        # Rule-based only capitalizes: sentence start, standalone 'i', days, months
        # "paris" is not in the known proper nouns list (only days/months)
        assert result == "I went to paris on Monday. It was great."


class TestRulesStructure:
    """Test that rule lists are properly structured."""

    def test_punctuation_rules(self):
        assert len(SMART_PUNCTUATION_RULES) > 20
        for pattern, repl in SMART_PUNCTUATION_RULES:
            assert isinstance(pattern, str)
            assert isinstance(repl, str)

    def test_capitalization_rules(self):
        assert len(CAPITALIZATION_RULES) > 2
        for pattern, repl in CAPITALIZATION_RULES:
            assert isinstance(pattern, str)
            assert callable(repl) or isinstance(repl, str)