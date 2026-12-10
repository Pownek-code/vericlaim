"""Tokenizers that turn text into index terms.

Ported from the author's RAG project (``CodeAwareTokenizer``), with the stop words
adapted to contract language.
"""

import re
from abc import ABC, abstractmethod

import Stemmer


class TextTokenizer(ABC):
    """Turns text into a list of terms."""

    @property
    @abstractmethod
    def name(self) -> str:
        """Identifier of the tokenizer version."""

    @abstractmethod
    def tokenize(self, text: str) -> list[str]:
        """Return the terms of a text."""


class StemmingTokenizer(TextTokenizer):
    """Lowercase, stemming tokenizer that also splits identifiers.

    ``collision_damage`` yields the full term and its words (``collision``, ``damage``),
    so a query matches either. Every term is stemmed ("covered" and "covers" both give
    "cover"), and filler words are dropped unless that would leave nothing.
    """

    STOP_WORDS = frozenset(
        [
            "what",
            "which",
            "how",
            "do",
            "does",
            "is",
            "are",
            "the",
            "a",
            "an",
            "of",
            "to",
            "in",
            "for",
            "on",
            "with",
            "by",
            "from",
            "can",
            "i",
            "you",
            "it",
            "its",
            "be",
            "as",
            "that",
            "this",
            "when",
            "where",
            "why",
            "who",
            "whom",
            "there",
            "their",
            "when",
            "and",
            "or",
            "not",
            "any",
            "all",
            "must",
            "should",
            "will",
            "shall",
        ]
    )

    TOKEN_PATTERN = re.compile(r"[A-Za-z_][A-Za-z0-9_]*(?:\.[A-Za-z0-9_]+)*|\d+")
    IDENTIFIER_PATTERN = re.compile(r"[A-Z]+(?=[A-Z][a-z]|\d|\b)|[A-Z]?[a-z]+|[A-Z]+|\d+")

    def __init__(self, language: str = "english") -> None:
        self._stemmer = Stemmer.Stemmer(language)
        self._stop_terms = self.STOP_WORDS | frozenset(
            self._stemmer.stemWords(sorted(self.STOP_WORDS))
        )

    @property
    def name(self) -> str:
        return "stemming-v1"

    def tokenize(self, text: str) -> list[str]:
        terms = self._stemmer.stemWords(self._split_identifiers(text))
        meaningful = [term for term in terms if term not in self._stop_terms]
        return meaningful or terms

    def _split_identifiers(self, text: str) -> list[str]:
        tokens: list[str] = []
        for token in self.TOKEN_PATTERN.findall(text):
            normalized = token.lower()
            tokens.append(normalized)
            for part in re.split(r"[._]+", token):
                for word in self.IDENTIFIER_PATTERN.findall(part):
                    if word.lower() != normalized:
                        tokens.append(word.lower())
        return tokens
