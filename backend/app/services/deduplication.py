import math
import re
import unicodedata
from collections.abc import Sequence
from difflib import SequenceMatcher
from enum import StrEnum
from typing import Protocol, TypeVar


class EmbeddedMemory(Protocol):
    content: str
    embedding: Sequence[float]


MemoryT = TypeVar("MemoryT", bound=EmbeddedMemory)


class DuplicateCategory(StrEnum):
    EXACT = "exact_duplicate"
    COVERED = "covered_by_existing"
    ADDS_INFORMATION = "adds_information"
    CONFLICTING = "potential_conflict"
    UNCERTAIN = "uncertain_overlap"
    DISTINCT = "distinct_fact"
    UNRELATED = "unrelated"


_GENERIC_WORDS = {
    "spare", "main", "my", "our",
    "the", "a", "an", "is", "are", "was", "were", "i", "me", "in", "on",
    "at", "of", "to", "for", "and", "with", "kept", "keep", "put", "placed",
}
_SYNONYMS = {
    "bicycle": "bike",
    "vehicle": "bike",
    "keys": "key",
    "shelves": "shelf",
    "2nd": "second",
}
_WORD_PATTERN = re.compile(r"[^\W_]+", re.UNICODE)
_NUMBER_PATTERN = re.compile(r"\b\d+(?:[./:-]\d+)*\b")
_LOCATION_PATTERN = re.compile(
    r"\b(?:inside\s+of|next\s+to|inside|in|at|on|under|beneath|behind|beside|near|above|below|between|within|outside)"
    r"\s+(?:the|a|an|my|our|his|her|their)?\s*([\w'-]+(?:\s+[\w'-]+){0,3})",
    re.IGNORECASE,
)
_RELATION_PATTERN = re.compile(r"\b(?:with|owned by|belongs to|given to)\s+([\w'-]+)", re.IGNORECASE)
_NEGATIONS = {"no", "not", "never", "without", "cannot", "can't", "isn't", "aren't", "wasn't", "weren't"}
_STOP_WORDS = {
    "a", "an", "and", "are", "at", "be", "beside", "between", "behind", "below", "beneath",
    "but", "by", "for", "from", "had", "has", "have", "he", "her", "his", "i", "in", "inside",
    "into", "is", "it", "its", "me", "my", "near", "of", "on", "or", "our", "outside", "over",
    "she", "the", "their", "them", "there", "they", "this", "to", "under", "up", "was", "we",
    "were", "with", "you", "your", "above", "within", "next",
    "keep", "keeps", "kept", "leave", "leaves", "left", "put", "puts", "place", "places",
    "placed", "store", "stores", "stored", "save", "saves", "saved",
}


def normalize_memory_text(content: str) -> str:
    normalized = unicodedata.normalize("NFKC", content).casefold()
    return " ".join(normalized.split())


def cosine_similarity(left: Sequence[float], right: Sequence[float]) -> float:
    if not left or len(left) != len(right):
        return 0.0
    dot_product = sum(a * b for a, b in zip(left, right))
    left_norm = math.sqrt(sum(value * value for value in left))
    right_norm = math.sqrt(sum(value * value for value in right))
    if not left_norm or not right_norm:
        return 0.0
    return max(-1.0, min(1.0, dot_product / (left_norm * right_norm)))


def _content_terms(content: str) -> set[str]:
    terms = set()
    for word in _WORD_PATTERN.findall(normalize_memory_text(content)):
        if word in _STOP_WORDS:
            continue
        terms.add(_SYNONYMS.get(word, word))
    return terms


def _location_details(content: str) -> list[set[str]]:
    return [
        _content_terms(match.group(1))
        for match in _LOCATION_PATTERN.finditer(normalize_memory_text(content))
        if _content_terms(match.group(1))
    ]


def _term_overlap(left: set[str], right: set[str]) -> float:
    matched = len(left & right)
    remaining_left = left - right
    remaining_right = right - left
    for left_term in sorted(remaining_left):
        best_match = max(
            remaining_right,
            key=lambda right_term: SequenceMatcher(None, left_term, right_term).ratio(),
            default=None,
        )
        if best_match and SequenceMatcher(None, left_term, best_match).ratio() >= 0.82:
            matched += 1
            remaining_right.remove(best_match)
    union_size = len(left) + len(right) - matched
    return matched / union_size if union_size else 1.0


def _terms_cover(left: set[str], right: set[str]) -> bool:
    if not left:
        return False
    unmatched = set(right)
    for term in sorted(left):
        if term in unmatched:
            unmatched.remove(term)
            continue
        candidate = max(
            unmatched,
            key=lambda other: SequenceMatcher(None, term, other).ratio(),
            default=None,
        )
        if candidate is None or SequenceMatcher(None, term, candidate).ratio() < 0.78:
            return False
        unmatched.remove(candidate)
    return True


def _subject_terms(content: str) -> set[str]:
    terms = _content_terms(content)
    for location in _location_details(content):
        terms.difference_update(location)
    return terms - _GENERIC_WORDS


def _relation_types(content: str) -> set[str]:
    relations = {"location"} if _location_details(content) else set()
    if _RELATION_PATTERN.search(normalize_memory_text(content)):
        relations.add("person_or_owner")
    return relations


def _locations_compatible(left: list[set[str]], right: list[set[str]]) -> bool:
    if not left or not right:
        return True
    left_details = set().union(*left)
    right_details = set().union(*right)
    return _terms_cover(left_details, right_details) or _terms_cover(right_details, left_details)


def classify_memory_overlap(
    existing_content: str,
    existing_embedding: Sequence[float],
    new_content: str,
    new_embedding: Sequence[float],
    similarity_threshold: float,
) -> tuple[DuplicateCategory, str]:
    existing_normalized = normalize_memory_text(existing_content)
    new_normalized = normalize_memory_text(new_content)
    if existing_normalized == new_normalized:
        return DuplicateCategory.EXACT, "The text matches an existing memory after normalizing case and whitespace."

    similarity = cosine_similarity(existing_embedding, new_embedding)
    existing_terms = _content_terms(existing_normalized)
    new_terms = _content_terms(new_normalized)
    existing_subject = _subject_terms(existing_normalized)
    new_subject = _subject_terms(new_normalized)
    subject_overlap = _term_overlap(existing_subject, new_subject)
    semantic_match = similarity >= similarity_threshold
    lexical_match = subject_overlap >= 0.5 and _term_overlap(existing_terms, new_terms) >= 0.35
    if not semantic_match and not lexical_match:
        return DuplicateCategory.UNRELATED, ""

    if existing_subject and new_subject and subject_overlap < 0.35:
        return DuplicateCategory.DISTINCT, "The memories mention different subjects or facts."

    existing_relations = _relation_types(existing_normalized)
    new_relations = _relation_types(new_normalized)
    if existing_relations and new_relations and existing_relations != new_relations:
        return DuplicateCategory.DISTINCT, "These memories describe different kinds of facts about the same subject."

    existing_locations = _location_details(existing_normalized)
    new_locations = _location_details(new_normalized)
    if existing_locations and new_locations and not _locations_compatible(existing_locations, new_locations):
        return DuplicateCategory.CONFLICTING, "Both memories describe the same subject but give different locations."

    existing_numbers = set(_NUMBER_PATTERN.findall(existing_normalized))
    new_numbers = set(_NUMBER_PATTERN.findall(new_normalized))
    if existing_numbers and new_numbers and existing_numbers != new_numbers:
        return DuplicateCategory.CONFLICTING, "Both memories describe the same subject but give different numbers or dates."

    existing_negations = set(_WORD_PATTERN.findall(existing_normalized)) & _NEGATIONS
    new_negations = set(_WORD_PATTERN.findall(new_normalized)) & _NEGATIONS
    if existing_negations != new_negations:
        return DuplicateCategory.CONFLICTING, "The memories express different or opposing information."

    if _terms_cover(new_terms, existing_terms):
        return DuplicateCategory.COVERED, "The new memory appears to repeat the existing fact with fewer details."
    if _terms_cover(existing_terms, new_terms):
        return DuplicateCategory.ADDS_INFORMATION, "The new memory appears to add useful details to the existing fact."

    if semantic_match or (existing_subject and subject_overlap >= 0.5):
        return DuplicateCategory.UNCERTAIN, "These memories may overlap, but their relationship is unclear."
    return DuplicateCategory.DISTINCT, "The memories appear to describe different facts."


def _has_meaningful_difference(left: str, right: str) -> bool:
    left_normalized = normalize_memory_text(left)
    right_normalized = normalize_memory_text(right)

    left_numbers = set(_NUMBER_PATTERN.findall(left_normalized))
    right_numbers = set(_NUMBER_PATTERN.findall(right_normalized))
    if left_numbers != right_numbers and (left_numbers or right_numbers):
        return True

    left_negations = set(_WORD_PATTERN.findall(left_normalized)) & _NEGATIONS
    right_negations = set(_WORD_PATTERN.findall(right_normalized)) & _NEGATIONS
    if left_negations != right_negations:
        return True

    left_locations = _location_details(left_normalized)
    right_locations = _location_details(right_normalized)
    if left_locations and right_locations:
        same_location = any(
            _term_overlap(left_location, right_location) >= 0.8
            for left_location in left_locations
            for right_location in right_locations
        )
        if not same_location:
            return True

    left_terms = _content_terms(left_normalized)
    right_terms = _content_terms(right_normalized)
    if len(left_terms) >= 3 and len(right_terms) >= 3:
        if _term_overlap(left_terms, right_terms) < 0.72:
            return True
    return False


def are_duplicate_memories(
    left_content: str,
    left_embedding: Sequence[float],
    right_content: str,
    right_embedding: Sequence[float],
    similarity_threshold: float,
) -> bool:
    if normalize_memory_text(left_content) == normalize_memory_text(right_content):
        return True
    if cosine_similarity(left_embedding, right_embedding) < similarity_threshold:
        return False
    return not _has_meaningful_difference(left_content, right_content)


def deduplicate_search_memories(
    memories: Sequence[MemoryT],
    similarity_threshold: float,
) -> list[MemoryT]:
    unique: list[MemoryT] = []
    for memory in memories:
        if any(
            are_duplicate_memories(
                memory.content,
                memory.embedding,
                existing.content,
                existing.embedding,
                similarity_threshold,
            )
            for existing in unique
        ):
            continue
        unique.append(memory)
    return unique
