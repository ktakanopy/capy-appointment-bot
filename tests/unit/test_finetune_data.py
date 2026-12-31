from collections import Counter
from pathlib import Path

import pytest

from app.evals.runner import load_dataset
from app.finetune.audio_corpus import EN_UTTERANCES, FACTS, PT_UTTERANCES, full_labels
from app.finetune.routing_data import STATES, generate, load_handwritten
from app.graph.contracts import WorkflowDraft
from app.local_models import ACTION_CRITERIA, routing_inputs

TEST_TSV = Path("evals/finetune/routing-test.tsv")


def test_generated_groups_never_cross_train_and_dev():
    cases = generate()
    splits = {}
    for case in cases:
        assert splits.setdefault(case.group_id, case.split) == case.split
    assert {case.split for case in cases} == {"train", "dev"}


def test_every_action_appears_in_train_dev_and_test():
    generated = generate()
    test = load_handwritten(TEST_TSV)
    for split_cases in (
        [c for c in generated if c.split == "train"],
        [c for c in generated if c.split == "dev"],
        test,
    ):
        actions = Counter(c.turns[0].expected_action for c in split_cases)
        assert set(actions) == set(ACTION_CRITERIA)


def test_handwritten_test_is_disjoint_from_generated_messages():
    generated = {c.turns[0].interpreted_message.casefold() for c in generate()}
    test = load_handwritten(TEST_TSV)
    assert all(c.turns[0].interpreted_message.casefold() not in generated for c in test)
    assert {c.turns[0].expected_action for c in test} <= set(ACTION_CRITERIA)
    assert {c.category for c in test} <= set(STATES)


def test_book_is_only_a_label_when_book_is_an_option():
    """`route()` removes BOOK without offered or pending times, so labels must agree."""
    for case in generate() + load_handwritten(TEST_TSV):
        turn = case.turns[0]
        _, questions = routing_inputs(turn.interpreted_message, turn.draft)
        assert turn.expected_action in questions["next_action"]["criteria"]


def test_routing_inputs_match_the_served_state():
    draft = WorkflowDraft(operation="create", offered_slot_ids=["a", "b"], missing="slot")
    state, questions = routing_inputs("2", draft)
    assert state["message"] == "2"
    assert state["context"]["offered_times"] == 2
    assert "BOOK" in questions["next_action"]["criteria"]
    assert set(questions) == {"next_action", "explicit_cancellation"}
    _, without_times = routing_inputs("hi", WorkflowDraft())
    assert "BOOK" not in without_times["next_action"]["criteria"]


@pytest.mark.parametrize("utterance", PT_UTTERANCES + EN_UTTERANCES, ids=lambda u: u[0])
def test_audio_labels_cover_all_five_facts(utterance):
    _, _, stated, _ = utterance
    labels = full_labels(stated)
    assert tuple(labels) == FACTS
    assert set(stated) <= set(FACTS)


def test_committed_routing_splits_match_the_generator():
    for split in ("train", "dev", "test"):
        assert load_dataset(Path(f"evals/finetune/routing-{split}.jsonl"))


def test_number_words_and_digits_score_the_same():
    from app.finetune.audio_transcripts import normalize_words, word_errors

    assert normalize_words("dia vinte e cinco às quatro", "pt") == normalize_words("dia 25 às 4", "pt")
    assert normalize_words("December fifteenth at three", "en") == ["december", "15", "at", "3"]
    assert normalize_words("the twenty fifth", "en") == ["the", "25"]
    assert word_errors("dia vinte e dois", "dia 22", "pt", normalize=False) == (3, 4)
    assert word_errors("dia vinte e dois", "dia 22", "pt", normalize=True) == (0, 2)
