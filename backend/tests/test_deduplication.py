from math import sqrt
from types import SimpleNamespace

from app.services.deduplication import (
    DuplicateCategory,
    are_duplicate_memories,
    classify_memory_overlap,
    deduplicate_search_memories,
    normalize_memory_text,
)


def embedding_with_similarity(similarity: float) -> list[float]:
    return [similarity, sqrt(1 - similarity * similarity)]


def classify(existing: str, new: str, similarity: float = 0.99):
    return classify_memory_overlap(
        existing,
        [1.0, 0.0],
        new,
        embedding_with_similarity(similarity),
        0.78,
    )


def test_normalization_ignores_case_and_repeated_whitespace():
    assert normalize_memory_text("  Keep   the KEY\tin the Bowl  ") == "keep the key in the bowl"


def test_bike_key_summary_is_classified_as_already_covered_by_existing_details():
    category, explanation = classify(
        "I kept my bike keys in the second shelf of the wooden cupboard beside the refrigerator.",
        "Bike keys in second shelf.",
    )
    assert category == DuplicateCategory.COVERED
    assert "fewer details" in explanation


def test_typo_ridden_bike_memory_matches_short_second_shelf_summary_without_embedding_match():
    category, explanation = classify_memory_overlap(
        "i kept my bike keys in 2nd shelf of wodden cupboard beside regrigator",
        [1.0, 0.0],
        "Bike keys in second shelf.",
        [0.0, 1.0],
        0.78,
    )
    assert category == DuplicateCategory.COVERED
    assert "fewer details" in explanation


def test_new_bike_key_memory_adds_location_details_to_existing_shelf_fact():
    category, explanation = classify(
        "Bike keys are in the second shelf.",
        "Bike keys are in the second shelf of the wooden cupboard beside the refrigerator.",
    )
    assert category == DuplicateCategory.ADDS_INFORMATION
    assert "add useful details" in explanation


def test_conflicting_bike_key_locations_require_confirmation():
    category, _ = classify(
        "Bike keys are in the bedroom drawer.",
        "Bike keys are in the kitchen cupboard.",
    )
    assert category == DuplicateCategory.CONFLICTING


def test_bike_key_owner_and_key_location_are_distinct_facts():
    category, _ = classify(
        "My bike keys are with Rahul.",
        "My spare bike key is in the bedroom drawer.",
    )
    assert category == DuplicateCategory.DISTINCT


def test_unrelated_memories_are_not_overlap_candidates():
    category, explanation = classify(
        "My bike keys are in the bedroom drawer.",
        "The tax appointment is on Friday.",
        similarity=0.2,
    )
    assert category == DuplicateCategory.UNRELATED
    assert explanation == ""


def test_typographical_variations_are_recognized_as_covered():
    category, _ = classify(
        "My bike keys are on the second shelf of the wooden cupboard.",
        "Bike keys on the second shelff.",
    )
    assert category == DuplicateCategory.COVERED


def test_exact_normalized_text_is_duplicate_without_embedding_match():
    assert are_duplicate_memories(
        "  My  spare key ",
        [1.0, 0.0],
        "MY spare   KEY",
        [0.0, 1.0],
        0.9,
    )


def test_minor_spelling_difference_is_grouped_when_semantically_similar():
    assert are_duplicate_memories(
        "The spare key is in the blue bowl.",
        [1.0, 0.0],
        "The spare key is in the blu bowl.",
        embedding_with_similarity(0.99),
        0.94,
    )


def test_paraphrase_is_grouped_when_it_preserves_the_same_details():
    assert are_duplicate_memories(
        "The spare bike key is in the top kitchen drawer.",
        [1.0, 0.0],
        "I keep my spare bike key inside the top kitchen drawer.",
        embedding_with_similarity(0.98),
        0.94,
    )


def test_different_location_or_date_is_preserved_despite_high_similarity():
    original = "The spare bike key is in the blue ceramic bowl."
    embedding = [1.0, 0.0]
    assert not are_duplicate_memories(
        original,
        embedding,
        "The spare bike key is in the red desk drawer.",
        embedding,
        0.9,
    )
    assert not are_duplicate_memories(
        "The appointment is on March 12, 2026.",
        embedding,
        "The appointment is on March 13, 2026.",
        embedding,
        0.9,
    )


def test_similar_but_different_fact_is_preserved():
    assert not are_duplicate_memories(
        "The spare bike key is in the kitchen drawer.",
        [1.0, 0.0],
        "The spare bike lock is in the kitchen drawer.",
        embedding_with_similarity(0.99),
        0.9,
    )


def test_search_deduplication_removes_exact_and_paraphrased_copies_only():
    vector = [1.0, 0.0]
    memories = [
        SimpleNamespace(content="The spare bike key is in the top kitchen drawer.", embedding=vector),
        SimpleNamespace(content="THE   SPARE BIKE KEY IS IN THE TOP KITCHEN DRAWER.", embedding=vector),
        SimpleNamespace(content="I keep my spare bike key inside the top kitchen drawer.", embedding=vector),
        SimpleNamespace(content="The spare bike key is in the blue ceramic bowl.", embedding=vector),
        SimpleNamespace(content="The appointment is on March 12, 2026.", embedding=vector),
        SimpleNamespace(content="The appointment is on March 13, 2026.", embedding=vector),
    ]

    unique = deduplicate_search_memories(memories, 0.94)

    assert len(unique) == 4
    assert unique[0] is memories[0]
    assert unique[1] is memories[3]
    assert unique[2] is memories[4]
    assert unique[3] is memories[5]
