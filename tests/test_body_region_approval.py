import pytest

from modularcharacter.core.approval.body_reconstruction import (
    make_body_region_approval, standing_body_region_approval,
)
from modularcharacter.core.approval.records import ApprovalError

REGION = {"region_id": "left_forearm", "geometry_validation": {
    "status": "needs_review", "review_reasons": ["boundary_discontinuity", "triangle_flip"]}}
FILES = {"report": "a"*64, "source_mesh": "b"*64,
         "candidate_mesh": "c"*64, "topology": "d"*64}


def test_make_approval_binds_region_findings_and_all_artifacts():
    approval = make_body_region_approval(REGION, "reviewer", "2026-12-26T12:00:00Z", "0.1.0", FILES)
    assert approval["subject"] == "body_reconstruction"
    assert approval["region_id"] == "left_forearm"
    assert approval["accepted"] == ["boundary_discontinuity", "triangle_flip"]
    assert approval["files"] == FILES


def test_approval_is_standing_only_while_hashes_and_findings_match():
    approval = make_body_region_approval(REGION, "reviewer", "now", "0.1.0", FILES)
    assert standing_body_region_approval(approval, REGION, FILES)
    changed = {**FILES, "candidate_mesh": "e"*64}
    assert not standing_body_region_approval(approval, REGION, changed)
    changed_region = {**REGION, "geometry_validation": {
        "status": "needs_review", "review_reasons": ["different_finding"]}}
    assert not standing_body_region_approval(approval, changed_region, FILES)


@pytest.mark.parametrize("status", ["candidate", "failed"])
def test_only_needs_review_can_be_approved(status):
    region = {**REGION, "geometry_validation": {"status": status, "review_reasons": ["boundary_discontinuity"]}}
    with pytest.raises(ApprovalError, match="needs_review"):
        make_body_region_approval(region, "reviewer", "now", "0.1.0", FILES)


def test_incomplete_or_invalid_hash_binding_is_rejected():
    with pytest.raises(ApprovalError, match="bind"):
        make_body_region_approval(REGION, "reviewer", "now", "0.1.0", {"report": "a"*64})
    invalid = {**FILES, "topology": "not-a-hash"}
    with pytest.raises(ApprovalError, match="SHA-256"):
        make_body_region_approval(REGION, "reviewer", "now", "0.1.0", invalid)


def test_missing_validation_is_not_approvable():
    with pytest.raises(ApprovalError, match="no geometry validation"):
        make_body_region_approval({"region_id": "head"}, "reviewer", "now", "0.1.0", FILES)
