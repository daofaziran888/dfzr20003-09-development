"""待归类访谈回执测试：一段录音走两个入口、接收、编目、撤销和重办。"""
from __future__ import annotations

import copy

import pytest

from app.services import interview_receipt as ir
from app.store import store

RECORDING = "REC-TEST-0001"


@pytest.fixture(autouse=True)
def _restore_store():
    """每个用例前后恢复 store，避免其它测试的写入互相影响。"""
    tables = copy.deepcopy(store._tables)
    aux = copy.deepcopy(store._aux)
    yield
    store._tables = tables
    store._aux = aux


def _claim_a():
    result = ir.submit_claim(
        recording_no=RECORDING,
        survey_id=4,
        category_id=4,
        investigator="调查员甲",
        note="按已确认竹编类提交",
    )
    assert result["ok"] is True, result["message"]
    return result["entry"]


def _claim_b():
    # 第二个调查员只带分类更正和原录音编号；若原件尚未登记，访谈对象由
    # 录音台账回填，这里显式给出一致值以覆盖两条路径。
    result = ir.submit_claim(
        recording_no=RECORDING,
        interviewee="阿竹",
        investigator="调查员乙",
        category_id=5,
        category_name="藤编",
        note="藤编分类更正",
    )
    assert result["ok"] is True, result["message"]
    return result["entry"]


def _recording_rows():
    return [
        row for row in store.aux_rows("original_recordings")
        if row["原录音编号"] == RECORDING
    ]


class TestTwoEntrancesSameRecording:
    def test_one_original_two_receipts(self):
        first = _claim_a()
        second = _claim_b()
        assert first["id"] != second["id"]
        assert first["受理号"] != second["受理号"]
        assert first["采集凭证"] != second["采集凭证"]
        # 同一段录音只登记一次原始台账
        assert len(_recording_rows()) == 1

    def test_confirmed_claim_receives_and_catalogs(self):
        first = _claim_a()
        received = ir.receive(receipt_id=first["id"])
        assert received["ok"] is True
        assert received["entry"]["存放位置"] == ir.AREA_CONFIRMED
        assert received["entry"]["交付编号"].startswith("DLV-")

        cataloged = ir.catalog(receipt_id=first["id"])
        assert cataloged["ok"] is True
        assert cataloged["catalog_entry"]["门类名称"] == "竹编"
        assert store.aux_rows("formal_catalog")[-1]["原录音编号"] == RECORDING

    def test_pending_category_goes_to_review_and_cannot_catalog(self):
        second = _claim_b()
        received = ir.receive(receipt_id=second["id"])
        assert received["ok"] is True
        assert received["entry"]["存放位置"] == ir.AREA_REVIEW

        refused = ir.catalog(receipt_id=second["id"])
        assert refused["ok"] is False
        assert "没有确认门类" in refused["message"]
        assert all(
            row["原录音编号"] != RECORDING or row["门类名称"] != "藤编"
            for row in store.aux_rows("formal_catalog")
        )

    def test_second_investigator_reads_original_by_number(self):
        first = _claim_a()
        ir.receive(receipt_id=first["id"])
        ir.catalog(receipt_id=first["id"])
        _claim_b()

        result = ir.lookup(RECORDING)
        assert result["ok"] is True
        assert result["original"]["访谈对象"] == "阿竹"
        assert result["original"]["调查记录ID"] == 4
        assert {item["门类名称"] for item in result["claims"]} == {"竹编", "藤编"}
        assert len(result["active_claims"]) == 2
        # 第二个调查员能看到第一位调查员的编目结果和交付编号
        assert result["readable"]["交付编号"] == first["交付编号"]
        assert result["catalog"][0]["门类名称"] == "竹编"


class TestRevokeAndResubmit:
    def test_revoke_releases_only_this_claim(self):
        first = _claim_a()
        ir.receive(receipt_id=first["id"])
        ir.catalog(receipt_id=first["id"])
        second = _claim_b()
        ir.receive(receipt_id=second["id"])

        revoked = ir.revoke(second["id"], reason="藤编分类更正撤回")
        assert revoked["ok"] is True
        assert revoked["entry"]["status"] == ir.STATUS_REVOKED

        # 调查记录和原始录音仍在，原编号仍可寻回
        assert store.find("field_survey", 4) is not None
        assert len(_recording_rows()) == 1
        result = ir.lookup(RECORDING)
        assert result["original"]["原录音编号"] == RECORDING
        assert [item["受理号"] for item in result["active_claims"]] == [first["受理号"]]
        # 第一次编目不受影响
        assert store.aux_rows("formal_catalog")[-1]["回执ID"] == first["id"]

    def test_revoke_without_receiving_keeps_original_pending(self):
        first = _claim_a()
        second = _claim_b()
        ir.receive(receipt_id=first["id"])
        ir.revoke(second["id"])
        assert _recording_rows()[0]["存放位置"] == ir.AREA_CONFIRMED

    def test_resubmit_after_revoke(self):
        second = _claim_b()
        ir.receive(receipt_id=second["id"])
        ir.revoke(second["id"])

        again = ir.resubmit(second["id"], note="重办")
        assert again["ok"] is True
        assert again["entry"]["id"] != second["id"]
        assert again["entry"]["status"] == ir.STATUS_PENDING
        assert again["entry"]["原录音编号"] == RECORDING

        # 重交不新增原始录音，已签收编号仍唯一可查
        assert len(_recording_rows()) == 1
        result = ir.lookup(RECORDING)
        statuses = {item["status"] for item in result["claims"]}
        assert ir.STATUS_REVOKED in statuses
        assert ir.STATUS_PENDING in statuses

    def test_only_revoked_receipt_can_resubmit(self):
        second = _claim_b()
        refused = ir.resubmit(second["id"])
        assert refused["ok"] is False


class TestNumbersAndLookup:
    def test_original_number_cannot_change_interviewee(self):
        _claim_a()
        conflict = ir.submit_claim(
            recording_no=RECORDING,
            interviewee="别人",
            category_id=5,
        )
        assert conflict["ok"] is False
        assert "不能改挂" in conflict["message"]
        assert len(_recording_rows()) == 1

    def test_delivery_number_retrieves_original(self):
        first = _claim_a()
        received = ir.receive(receipt_id=first["id"])
        delivery = received["entry"]["交付编号"]

        result = ir.lookup_delivery(delivery)
        assert result["ok"] is True
        assert result["original"]["原录音编号"] == RECORDING
        assert result["claim"]["受理号"] == first["受理号"]

    def test_receive_is_idempotent(self):
        first = _claim_a()
        one = ir.receive(receipt_id=first["id"])
        two = ir.receive(receipt_id=first["id"])
        assert two["ok"] is True
        assert two.get("duplicate") is True
        assert one["entry"]["交付编号"] == two["entry"]["交付编号"]

    def test_unknown_recording_lookup(self):
        assert ir.lookup("REC-NOT-EXIST")["ok"] is False
        assert ir.lookup_delivery("DLV-9999")["ok"] is False
