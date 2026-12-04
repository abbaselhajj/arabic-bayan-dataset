"""Unit tests for BAYAN-014W verified context ordering correction."""

from pathlib import Path
import sys

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "scripts"))

from run_bayan_014w_v06 import apply_verified_014u_ordering_correction  # noqa: E402


def test_apply_verified_014u_ordering_correction_relabels_and_recomputes_pid():
    rec = {
        "candidate_id": "BAYAN-014U-P01-002",
        "target_unit_id": "u_target",
        "units": [
            {"unit_id": "u_prev_0", "unit_index": 0, "unit_kind": "QURANIC_AYA", "text": "قالوا من فعل هذا"},
            {"unit_id": "u_prev_1", "unit_index": 1, "unit_kind": "QURANIC_AYA", "text": "قالوا سمعنا فتى"},
            {"unit_id": "u_target", "unit_index": 2, "unit_kind": "QURANIC_AYA", "text": "قالوا فأتوا به على أعين الناس"},
        ],
        "interpretations": [
            {
                "interpretation_rank": 1,
                "loci": [
                    {
                        "locus_id": "loc1",
                        "context_sufficiency": "CONTEXT_DEPENDENT",
                        "locus_selectors": [{"unit_id": "u_target", "text": "على أعين الناس", "granularity": "PHRASE"}],
                        "analyses": [{"rank": 1, "frame": {"qarina": {"anchor_selectors": [{"unit_id": "u_prev_1", "text": "سمعنا", "granularity": "WORD"}]}}}],
                    }
                ],
            }
        ],
        "source": {"doc_work_id": "w1", "text_register": "QURAN_IMLAI_STANDARD"},
    }
    corr = {"original_unit_id": "u_prev_1", "verified_source_locator": "Quran 21:62"}
    fixed, mig = apply_verified_014u_ordering_correction(rec, corr)
    assert mig["applied"] is True
    assert [u["unit_id"] for u in fixed["units"]] == ["u_prev", "u_target", "u_next"]
    assert [u["unit_index"] for u in fixed["units"]] == [0, 1, 2]
    assert mig["old_passage_id"] != mig["new_passage_id"]
    anchor_uid = fixed["interpretations"][0]["loci"][0]["analyses"][0]["frame"]["qarina"]["anchor_selectors"][0]["unit_id"]
    assert anchor_uid == "u_next"
