"""Labels taken from a shell for the faces no view decided."""
from __future__ import annotations

import pytest

from modularcharacter.core.segmentation.labels import LabelError
from modularcharacter.core.segmentation.shells import (
    ShellParameters, VoteParameters, labels_from_shells, list_shells, shell_evidence,
    shell_label_template, shell_vote,
)


def fused(*faces) -> dict:
    """Each face: None (not seen), "" (seen, undecided) or a label."""
    return {"labels": [face or "unknown" for face in faces],
            "probabilities": [None if face is None else ({face: 1.0} if face else {})
                              for face in faces]}


def run(faces, components, areas=None, **changes) -> dict:
    return shell_evidence(fused(*faces), components, areas or [1.0] * len(faces),
                          ShellParameters(**changes))


def test_the_hidden_side_of_a_shell_seen_as_one_thing_takes_its_label() -> None:
    faces = ["clothing"] * 6 + [None] * 4
    found = run(faces, [0] * 10)
    assert found["labels"] == ["clothing"] * 10
    assert found["supported"] == [6, 7, 8, 9]
    assert found["probabilities"][7] == {"clothing": 1.0}
    assert found["probabilities"][0] == {"clothing": 1.0}       # as it was
    summary = found["summary"]
    assert summary["supported_face_count"] == summary["supported_unobserved_face_count"] == 4
    assert summary["supported_area_ratio"] == 0.4
    assert summary["shells_by_outcome"]["supported"] == 1
    assert summary["shells"] == [{
        "face_count": 10, "area_ratio": 1.0, "observed_share": 0.6, "decided_share": 1.0,
        "agreement": 1.0, "label": "clothing", "outcome": "supported",
        "supported_face_count": 4}]


def test_a_shell_says_nothing_about_another() -> None:
    found = run(["clothing"] * 4 + [None] + ["body"] * 4 + [None] + [None] * 3,
                [0] * 5 + [1] * 5 + [2] * 3)
    assert found["labels"] == ["clothing"] * 5 + ["body"] * 5 + ["unknown"] * 3
    outcomes = found["summary"]["shells_by_outcome"]
    assert outcomes["supported"] == 2 and outcomes["not_observed_enough"] == 1


def test_a_shell_that_holds_two_things_is_left_alone() -> None:
    # A body with clothes modelled into its surface: one shell, two labels.
    faces = ["clothing"] * 5 + ["body"] * 5 + [None] * 4
    found = run(faces, [0] * 14)
    assert found["labels"] == fused(*faces)["labels"] and found["supported"] == []
    assert found["summary"]["shells"][0]["outcome"] == "labels_disagree"
    assert found["summary"]["shells"][0]["agreement"] == 0.5


def test_a_shell_of_which_only_a_part_was_masked_is_left_alone() -> None:
    # Clothing masks only, and the rest of what is seen left undecided: that the
    # seen part with a label is all clothing does not make the rest clothing.
    faces = ["clothing"] * 5 + [""] * 3 + [None] * 2
    found = run(faces, [0] * 10)
    assert found["supported"] == []
    assert found["summary"]["shells"][0]["outcome"] == "not_decided_enough"
    assert found["summary"]["shells"][0]["decided_share"] == 0.625
    # A sliver the masks missed is filled with the rest.
    faces = ["clothing"] * 9 + [""] + [None] * 2
    found = run(faces, [0] * 12)
    assert found["supported"] == [9, 10, 11]
    assert found["summary"]["supported_undecided_face_count"] == 1
    assert found["summary"]["supported_unobserved_face_count"] == 2


def test_a_shell_hardly_seen_is_left_alone() -> None:
    found = run(["body"] * 2 + [None] * 8, [0] * 10)
    assert found["supported"] == [] and found["labels"][5] == "unknown"
    assert found["summary"]["shells"][0]["outcome"] == "not_observed_enough"
    assert run(["body"] * 2 + [None] * 8, [0] * 10, min_observed_share=0.2)["supported"]


def test_a_few_faces_that_disagree_do_not_stop_a_shell_and_are_not_overruled() -> None:
    faces = ["clothing"] * 97 + ["body"] * 3 + [None] * 10
    found = run(faces, [0] * 110)
    assert found["labels"][97:100] == ["body"] * 3
    assert found["labels"][100:] == ["clothing"] * 10
    assert found["probabilities"][100] == {"clothing": 0.97}
    assert run(faces, [0] * 110, min_agreement=0.99)["supported"] == []


def test_shares_are_of_area_not_of_face_counts() -> None:
    # One large seen face and many small hidden ones.
    found = run(["accessory"] + [None] * 5, [0] * 6, areas=[10.0] + [1.0] * 5)
    assert found["supported"] == [1, 2, 3, 4, 5]
    assert run([None] + ["accessory"] * 5, [0] * 6, areas=[20.0] + [1.0] * 5)["supported"] == []


def test_a_fully_decided_shell_has_nothing_to_support() -> None:
    found = run(["body"] * 4, [0] * 4)
    assert found["supported"] == [] and found["summary"]["shells"][0]["outcome"] == (
        "nothing_to_support")


def test_parameters_and_sizes_are_checked() -> None:
    with pytest.raises(ValueError):
        run(["body"], [0], min_agreement=0.0)
    with pytest.raises(ValueError):
        run(["body"], [0], min_observed_share=1.5)
    with pytest.raises(ValueError):
        shell_evidence(fused("body", "body"), [0], [1.0, 1.0])


# --- a label per shell ---------------------------------------------------------------

COMPONENTS = [0, 0, 1, 0, 2, 2, 1]


def test_shells_are_listed_with_size_place_and_vertex_group() -> None:
    listed = list_shells(COMPONENTS, [1.0, 1.0, 2.0, 2.0, 1.0, 1.0, 2.0],
                         centers=[[0, 0, 0], [2, 0, 0], [0, 0, 5], [1, 0, 0], [0, 1, 0],
                                  [0, 3, 0], [0, 0, 7]],
                         groups=["arm", "leg", None, "leg", None, None, "head"])
    assert listed == [
        {"shell": 0, "face_count": 3, "area_ratio": 0.4, "center": [1.0, 0.0, 0.0],
         "dominant_vertex_group": "leg"},
        {"shell": 1, "face_count": 2, "area_ratio": 0.4, "center": [0.0, 0.0, 6.0],
         "dominant_vertex_group": "head"},
        {"shell": 2, "face_count": 2, "area_ratio": 0.2, "center": [0.0, 2.0, 0.0],
         "dominant_vertex_group": None}]
    assert list_shells(COMPONENTS, [1.0] * 7)[0]["center"] is None


def test_the_file_to_fill_in_names_every_shell_and_labels_none() -> None:
    template = shell_label_template("Hero", COMPONENTS)
    assert template == {"schema_version": "1.1", "object": "Hero", "unit": "welded",
                        "face_count": 7,
                        "shell_count": 3, "shells": {"0": "unknown", "1": "unknown",
                                                     "2": "unknown"}}
    with pytest.raises(LabelError, match="labels no shell"):
        labels_from_shells(template, COMPONENTS)


def test_a_label_per_shell_becomes_a_label_per_face() -> None:
    found = labels_from_shells({"shells": {"0": "body", "2": "clothing", "1": "unknown"}},
                               COMPONENTS)
    assert found == {"labels": ["body", "body", "unknown", "body", "clothing", "clothing",
                                "unknown"], "labelled_shell_count": 2}
    # A shell that is not named stays unknown.
    assert labels_from_shells({"shells": {"1": "accessory"}, "face_count": 7,
                               "shell_count": 3}, COMPONENTS)["labels"].count("unknown") == 5


@pytest.mark.parametrize("wrong", [
    [], {}, {"shells": []}, {"shells": {}}, {"shells": {"3": "body"}},
    {"shells": {"-1": "body"}}, {"shells": {"x": "body"}}, {"shells": {"0": "skin"}},
    {"shells": {"0": "body", "00": "clothing"}},
    {"shells": {"0": "body"}, "face_count": 8}, {"shells": {"0": "body"}, "shell_count": 2},
])
def test_shell_labels_that_are_not_of_this_mesh_are_refused(wrong: object) -> None:
    with pytest.raises(LabelError):
        labels_from_shells(wrong, COMPONENTS)


# --- one label per shell, decided by the views -----------------------------------------

def vote(faces, components, areas=None, **changes) -> dict:
    return shell_vote(fused(*faces), components, areas or [1.0] * len(faces),
                      VoteParameters(**changes))


def test_a_shell_takes_the_label_most_of_its_labelled_area_has() -> None:
    # A tenth of the shell was masked: under the assumption that it is one thing,
    # that says what all of it is.
    found = vote(["clothing"] + [""] * 5 + [None] * 4, [0] * 10, min_decided_share=0.05)
    assert found["labels"] == ["clothing"] * 10
    assert found["probabilities"] == [{"clothing": 1.0}] * 10
    assert found["by_shell"] == {0: "clothing"}
    summary = found["summary"]
    assert summary["shells_by_outcome"] == {"decided": 1, "not_enough_evidence": 0,
                                            "labels_disagree": 0}
    assert summary["decided_area_ratio"] == 1.0 and summary["overruled_face_count"] == 0
    assert summary["shells"] == [{"shell": 0, "face_count": 10, "area_ratio": 1.0,
                                  "decided_share": 0.1, "agreement": 1.0,
                                  "label": "clothing", "outcome": "decided"}]


def test_the_few_faces_labelled_otherwise_are_overruled_and_counted() -> None:
    found = vote(["clothing"] * 9 + ["body"] + [None] * 10, [0] * 20, min_agreement=0.8)
    assert found["labels"] == ["clothing"] * 20
    assert found["probabilities"][9] == {"clothing": 0.9}
    assert found["summary"]["overruled_face_count"] == 1
    assert found["summary"]["overruled_area_ratio"] == 0.05


def test_a_shell_the_views_disagree_on_is_left_unknown_as_a_whole() -> None:
    # A body with clothes modelled into its surface: one shell, two things.
    found = vote(["clothing"] * 6 + ["body"] * 4 + [None] * 2 + ["accessory"] * 3,
                 [0] * 12 + [1] * 3)
    assert found["labels"] == ["unknown"] * 12 + ["accessory"] * 3
    assert found["probabilities"][0] is None
    assert found["by_shell"] == {0: "unknown", 1: "accessory"}
    summary = found["summary"]
    assert summary["shells_by_outcome"]["labels_disagree"] == 1
    assert summary["dropped_face_count"] == 10 and summary["decided_area_ratio"] == 0.2
    assert vote(["clothing"] * 6 + ["body"] * 4, [0] * 10,
                min_agreement=0.6)["labels"] == ["clothing"] * 10


def test_a_shell_with_a_speck_of_label_is_left_unknown() -> None:
    # A mask that spills over the edge of its neighbour is not a vote for it.
    found = vote(["body"] + [None] * 29, [0] * 30)
    assert found["labels"] == ["unknown"] * 30
    assert found["summary"]["shells"][0]["outcome"] == "not_enough_evidence"
    assert found["summary"]["dropped_face_count"] == 1
    assert vote([None] * 4, [0] * 4)["summary"]["shells"][0]["label"] is None


def test_vote_parameters_and_sizes_are_checked() -> None:
    with pytest.raises(ValueError):
        vote(["body"], [0], min_agreement=0.0)
    with pytest.raises(ValueError):
        shell_vote(fused("body", "body"), [0], [1.0, 1.0])



def test_a_shell_label_file_is_read_only_for_the_shells_it_numbers() -> None:
    raw = shell_label_template("Hero", COMPONENTS, "raw")
    raw["shells"]["0"] = "body"
    with pytest.raises(LabelError, match="numbers raw shells; this run uses welded"):
        labels_from_shells(raw, COMPONENTS)
    assert labels_from_shells(raw, COMPONENTS, "raw")["labelled_shell_count"] == 1
    # Files written before the unit was recorded are of welded shells.
    older = {"shells": {"0": "body"}}
    assert labels_from_shells(older, COMPONENTS)["labelled_shell_count"] == 1
    with pytest.raises(LabelError, match="numbers welded shells"):
        labels_from_shells(older, COMPONENTS, "raw")


def test_by_default_a_vote_needs_a_fifth_of_the_shell_and_near_full_agreement() -> None:
    # Calibrated on four real characters: few wrong labels before many labels.
    assert vote(["clothing"] + [""] * 9, [0] * 10)["labels"] == ["unknown"] * 10
    assert vote(["clothing"] * 2 + [""] * 8, [0] * 10)["labels"] == ["clothing"] * 10
    disagreeing = vote(["clothing"] * 99 + ["body"] * 2, [0] * 101)
    assert disagreeing["summary"]["shells_by_outcome"]["labels_disagree"] == 1
