import pytest

from modularcharacter.core.review.body_reconstruction import body_region_request

FILES = {"report": "a"*64, "source_mesh": "b"*64,
         "candidate_mesh": "c"*64, "topology": "d"*64}
REPORT = {"schema_version": "1.1", "source": {"asset_id": "asset-123", "sha256": "b"*64},
          "regions": [{"region_id": "left_forearm", "geometry_validation": {
              "status": "needs_review", "review_reasons": ["triangle_flip", "boundary_gap"]}},
              {"region_id": "right_forearm", "geometry_validation": {
              "status": "needs_review", "review_reasons": ["triangle_flip", "boundary_gap"]}}]}


def test_builds_review_request_bound_to_asset_region_findings_and_four_hashes():
    request = body_region_request(REPORT, "left_forearm", FILES)
    assert request["subject"] == "body_reconstruction"
    assert request["scope"] == "asset"
    assert request["scope_id"] == "asset-123"
    assert request["region_id"] == "left_forearm"
    assert request["approvable"] is True
    assert request["findings"] == ["boundary_gap", "triangle_flip"]
    assert request["files"] == FILES
    assert request["state"] == "review_required"
    other = body_region_request(REPORT, "right_forearm", FILES)
    assert other["request_id"] != request["request_id"]


def test_missing_hash_binding_fails_closed():
    request = body_region_request(REPORT, "left_forearm", {"report": "a"*64})
    assert request["approvable"] is False
    assert "must bind" in request["refusal"]


def test_failed_geometry_is_never_approvable():
    report = {"schema_version": "1.1", "source": REPORT["source"], "regions": [
        {"region_id": "left_forearm", "geometry_validation": {
            "status": "failed", "review_reasons": ["invalid_topology"]}}]}
    request = body_region_request(report, "left_forearm", FILES)
    assert request["state"] == "failed"
    assert request["approvable"] is False


def test_candidate_and_unknown_regions_are_not_offered_as_approval():
    report = {"schema_version": "1.1", "source": REPORT["source"], "regions": [
        {"region_id": "left_forearm", "geometry_validation": {
            "status": "candidate", "review_reasons": ["optional_review"]}}]}
    request = body_region_request(report, "left_forearm", FILES)
    assert request["approvable"] is False
    with pytest.raises(ValueError, match="unknown body region"):
        body_region_request(REPORT, "head", FILES)


def test_review_identity_changes_when_findings_or_any_hash_changes():
    first = body_region_request(REPORT, "left_forearm", FILES)
    changed_files = {**FILES, "candidate_mesh": "e"*64}
    second = body_region_request(REPORT, "left_forearm", changed_files)
    changed_report = {"schema_version": "1.1", "source": REPORT["source"], "regions": [
        {"region_id": "left_forearm", "geometry_validation": {
            "status": "needs_review", "review_reasons": ["another_finding"]}}]}
    third = body_region_request(changed_report, "left_forearm", FILES)
    assert len({first["request_id"], second["request_id"], third["request_id"]}) == 3


def test_existing_approval_is_standing_only_for_exact_hashes_and_findings():
    approval = {"approval_id": "body-approval-1234567890abcdef",
                "subject": "body_reconstruction", "region_id": "left_forearm",
                "approved_at": "2026-12-26T10:00:00Z", "reviewer": "reviewer",
                "kind": "human", "note": None, "accepted": ["boundary_gap", "triangle_flip"],
                "files": FILES}
    document = {"approvals": [approval]}
    request = body_region_request(REPORT, "left_forearm", FILES, approvals=document)
    assert request["state"] == "approved"
    assert request["approval"] == approval
    changed = body_region_request(REPORT, "left_forearm",
                                  {**FILES, "candidate_mesh": "e"*64}, approvals=document)
    assert changed["state"] == "review_required"
    assert changed["approval"] is None


def test_report_schema_and_region_findings_are_validated():
    with pytest.raises(ValueError, match="schema 1.1"):
        body_region_request({"source": REPORT["source"], "regions": []}, "left_forearm", FILES)
    malformed = {"schema_version": "1.1", "source": REPORT["source"], "regions": [
        {"region_id": "left_forearm", "geometry_validation": {
            "status": "needs_review", "review_reasons": "not-a-list"}}]}
    with pytest.raises(ValueError, match="sequence"):
        body_region_request(malformed, "left_forearm", FILES)
