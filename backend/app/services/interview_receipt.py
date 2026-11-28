"""待归类访谈回执领域服务。

场景：田野调查成熟后可以关联技艺门类，但抢录到的口述往往没有马上可用的
分类。此时调查员先领一张「待归类访谈回执」，凭回执上的「待归类采集凭证」
把原始录音交给数字化采集；采集团队按门类是否已确认，把原件归入
「已确认访谈」或「待复核区」，并给出可回查原件的「交付编号」。

关键约束：
- 原录音编号全局唯一。同一段录音可以在不同入口、由不同调查员反复认领，
  但辅助台账里始终只有一条原始录音记录。
- 回执只是「本次认领」。撤销归类只解除这一张回执，调查记录和原始录音
  仍可按原编号寻回。
- 门类未确认的访谈可以接收进待复核区，但不能编目到正式门类目录。
"""
from __future__ import annotations

import re
from datetime import datetime
from typing import Any

from app.services.base import BaseModuleService
from app.store import store

MODULE = "interview_receipt"
ENTITY = "待归类访谈回执"

STATUS_PENDING = "待入库"
STATUS_RECEIVED = "已接收"
STATUS_CATALOGED = "已编目"
STATUS_REVOKED = "已撤销"

AREA_CONFIRMED = "已确认访谈"
AREA_REVIEW = "待复核区"
AREA_NONE = "未入库"


def _now() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _next_number(prefix: str, rows: list[dict[str, Any]], field: str) -> str:
    """按既有编号生成下一个流水号，例如 ACC-0001 → ACC-0002。"""
    pattern = re.compile(rf"^{re.escape(prefix)}-(\d+)$")
    largest = 0
    for row in rows:
        match = pattern.match(str(row.get(field, "")))
        if match:
            largest = max(largest, int(match.group(1)))
    return f"{prefix}-{largest + 1:04d}"


def _find_original(recording_no: str) -> dict[str, Any] | None:
    for row in store.aux_rows("original_recordings"):
        if str(row.get("原录音编号", "")) == str(recording_no):
            return row
    return None


def _find_category(category_id: int | None, category_name: str | None) -> dict[str, Any] | None:
    if category_id:
        return store.find("craft_category", int(category_id))
    if category_name:
        for row in store.rows("craft_category"):
            if str(row.get("门类名称", "")) == str(category_name):
                return row
    return None


def _find_survey(survey_id: int | None) -> dict[str, Any] | None:
    if survey_id is None:
        return None
    return store.find("field_survey", int(survey_id))


def _receipts_for(recording_no: str) -> list[dict[str, Any]]:
    return [
        row for row in store.rows(MODULE)
        if str(row.get("原录音编号", "")) == str(recording_no)
    ]


def _ensure_original(
    *,
    recording_no: str,
    interviewee: str,
    survey: dict[str, Any] | None,
    duration: str = "",
) -> tuple[dict[str, Any] | None, str]:
    """登记原始录音；同一编号永远只有一条记录，已签收的字段不被重交覆盖。"""
    recording_no = str(recording_no or "").strip()
    if not recording_no:
        return None, "缺少原录音编号"
    existing = _find_original(recording_no)
    if existing is not None:
        if interviewee and existing.get("访谈对象") and existing["访谈对象"] != interviewee:
            return None, (
                f"原录音编号 {recording_no} 已登记为「{existing['访谈对象']}」，"
                f"不能改挂到「{interviewee}」"
            )
        return existing, ""
    rows = store.aux_rows("original_recordings")
    row = {
        "id": max((int(item.get("id", 0)) for item in rows), default=0) + 1,
        "原录音编号": recording_no,
        "访谈对象": interviewee,
        "调查记录ID": survey.get("id") if survey else None,
        "调查记录编号": survey.get("登记编号", "") if survey else "",
        "录音时长": duration,
        "签收状态": "待签收",
        "交付编号": "",
        "存放位置": AREA_NONE,
        "签收回执ID": None,
        "认领回执ID列表": [],
        "创建时间": _now(),
    }
    rows.append(row)
    return row, ""


def _allocate_delivery() -> str:
    numbers = [
        str(row.get("交付编号", ""))
        for row in store.rows(MODULE)
    ] + [
        str(row.get("交付编号", ""))
        for row in store.aux_rows("original_recordings")
    ] + [
        str(row.get("交付编号", ""))
        for row in store.aux_rows("formal_catalog")
    ]
    pattern = re.compile(r"^DLV-(\d+)$")
    largest = max((int(m.group(1)) for item in numbers if (m := pattern.match(item))), default=0)
    return f"DLV-{largest + 1:04d}"


def _receipt_view(row: dict[str, Any]) -> dict[str, Any]:
    """回执对外可见的稳定字段，前端和回查接口共用。"""
    return {
        "id": row.get("id"),
        "status": row.get("status"),
        "受理号": row.get("受理号", ""),
        "采集凭证": row.get("采集凭证", ""),
        "原录音编号": row.get("原录音编号", ""),
        "访谈对象": row.get("访谈对象", ""),
        "调查记录ID": row.get("调查记录ID"),
        "调查记录编号": row.get("调查记录编号", ""),
        "调查员": row.get("调查员", ""),
        "门类ID": row.get("门类ID"),
        "门类名称": row.get("门类名称", ""),
        "门类状态": row.get("门类状态", ""),
        "存放位置": row.get("存放位置", ""),
        "交付编号": row.get("交付编号", ""),
        "接收时间": row.get("接收时间", ""),
        "编目时间": row.get("编目时间", ""),
        "撤销时间": row.get("撤销时间", ""),
        "备注说明": row.get("备注说明", ""),
    }


# ── 两个提交入口 ────────────────────────────────────────────────

def submit_claim(
    *,
    recording_no: str,
    interviewee: str = "",
    survey_id: int | None = None,
    category_id: int | None = None,
    category_name: str = "",
    investigator: str = "",
    note: str = "",
    duration: str = "",
) -> dict[str, Any]:
    """提交一次访谈认领，返回一张待入库回执。

    入口一：从田野调查记录提交（带调查记录和已确认门类）。
    入口二：直接按原录音编号申请待归类接收（分类可能尚未确定）。
    两个入口共用同一个原始录音台账，因此同一录音不会被登记两次。
    """
    recording_no = str(recording_no or "").strip()
    if not recording_no:
        return {"ok": False, "message": "缺少原录音编号", "entry": None}

    survey = _find_survey(survey_id)
    if survey_id is not None and survey is None:
        return {"ok": False, "message": f"田野调查 {survey_id} 不存在", "entry": None}

    if not interviewee and survey is not None:
        interviewee = str(survey.get("访谈对象", ""))
    if not interviewee:
        # 第二个入口可能只凭原录音编号来问，已登记的录音可回填访谈对象。
        known = _find_original(recording_no)
        if known is not None:
            interviewee = str(known.get("访谈对象", ""))
    interviewee = str(interviewee or "").strip()
    if not interviewee:
        return {"ok": False, "message": "缺少访谈对象", "entry": None}

    category = _find_category(category_id, category_name or None)
    if (category_id is not None or category_name) and category is None:
        return {
            "ok": False,
            "message": f"技艺门类 {category_name or category_id} 不存在",
            "entry": None,
        }
    if category is None and survey is not None:
        category = _find_category(survey.get("技艺门类ID"), survey.get("技艺门类名称"))

    category_status = str(category.get("status", "")) if category else "未确认"
    category_id_value = category.get("id") if category else None
    category_name_value = category.get("门类名称", "") if category else str(category_name or "未定")

    recording, error = _ensure_original(
        recording_no=recording_no,
        interviewee=interviewee,
        survey=survey,
        duration=duration,
    )
    if error:
        return {"ok": False, "message": error, "entry": None}

    rows = store.rows(MODULE)
    entry = {
        "id": max((int(item.get("id", 0)) for item in rows), default=0) + 1,
        "status": STATUS_PENDING,
        "pending": True,
        "abnormal": category_status != "已确认",
        "受理号": _next_number("ACC", rows, "受理号"),
        "采集凭证": _next_number("VCH", rows, "采集凭证"),
        "原录音编号": recording_no,
        "访谈对象": interviewee,
        "调查记录ID": survey.get("id") if survey else None,
        "调查记录编号": survey.get("登记编号", "") if survey else "",
        "调查员": investigator or (survey.get("负责人", "") if survey else ""),
        "门类ID": category_id_value,
        "门类名称": category_name_value,
        "门类状态": category_status,
        "存放位置": AREA_NONE,
        "交付编号": "",
        "接收时间": "",
        "编目时间": "",
        "撤销时间": "",
        "备注说明": note,
    }
    rows.append(entry)
    recording.setdefault("认领回执ID列表", []).append(entry["id"])
    return {
        "ok": True,
        "message": (
            f"已受理 {interview_label(entry)}，受理号 {entry['受理号']}，"
            f"采集凭证 {entry['采集凭证']}；门类状态：{category_status}"
        ),
        "entry": entry,
        "original": recording,
    }


def interview_label(entry: dict[str, Any]) -> str:
    return f"访谈回执 {entry.get('受理号') or entry.get('id')}"


# ── 数字化采集接收、编目、撤销 ──────────────────────────────────

def _find_receipt(*, receipt_id: int | None = None, voucher: str | None = None) -> dict[str, Any] | None:
    if receipt_id is not None:
        return store.find(MODULE, int(receipt_id))
    if voucher:
        for row in store.rows(MODULE):
            if str(row.get("采集凭证", "")) == str(voucher):
                return row
    return None


def receive(
    *,
    receipt_id: int | None = None,
    voucher: str | None = None,
    operator: str = "",
) -> dict[str, Any]:
    """数字化采集凭待归类采集凭证接收素材。

    门类已确认 → 原始录音归入「已确认访谈」；
    门类未确认 → 归入「待复核区」。
    无论哪种，都会生成/复用交付编号，后续可按交付编号寻回原件。
    """
    receipt = _find_receipt(receipt_id=receipt_id, voucher=voucher)
    if receipt is None:
        return {"ok": False, "message": "采集凭证或回执不存在", "entry": None}
    if receipt.get("status") == STATUS_REVOKED:
        return {"ok": False, "message": "该回执已撤销归类，不能接收", "entry": receipt}
    if receipt.get("status") in (STATUS_RECEIVED, STATUS_CATALOGED):
        return {
            "ok": True,
            "message": f"{interview_label(receipt)} 已接收，交付编号 {receipt.get('交付编号')}",
            "entry": receipt,
            "original": _find_original(receipt.get("原录音编号", "")),
            "duplicate": True,
        }

    recording = _find_original(receipt.get("原录音编号", ""))
    if recording is None:
        return {"ok": False, "message": "原始录音台账中找不到该原录音编号", "entry": receipt}

    category = _find_category(receipt.get("门类ID"), receipt.get("门类名称"))
    category_status = str(category.get("status", "")) if category else "未确认"
    area = AREA_CONFIRMED if category_status == "已确认" else AREA_REVIEW

    delivery = str(receipt.get("交付编号", "")) or _allocate_delivery()
    receipt["交付编号"] = delivery

    receipt["门类ID"] = category.get("id") if category else receipt.get("门类ID")
    receipt["门类名称"] = category.get("门类名称", "") if category else receipt.get("门类名称")
    receipt["门类状态"] = category_status
    receipt["status"] = STATUS_RECEIVED
    receipt["pending"] = True
    receipt["abnormal"] = category_status != "已确认"
    receipt["存放位置"] = area
    receipt["交付编号"] = delivery
    receipt["接收时间"] = _now()
    if operator:
        receipt["接收人"] = operator
    _refresh_original(recording)

    return {
        "ok": True,
        "message": (
            f"{interview_label(receipt)} 已接收，原始录音 {recording['原录音编号']} "
            f"本条认领归入{area}（原件现存于{recording['存放位置']}），交付编号 {delivery}"
        ),
        "entry": receipt,
        "original": recording,
    }


def catalog(receipt_id: int | None = None, voucher: str | None = None) -> dict[str, Any]:
    """把已接收的访谈编目到正式门类目录；未确认门类一律拒绝。"""
    receipt = _find_receipt(receipt_id=receipt_id, voucher=voucher)
    if receipt is None:
        return {"ok": False, "message": "回执不存在", "entry": None}
    if receipt.get("status") == STATUS_REVOKED:
        return {"ok": False, "message": "该回执已撤销归类，不能编目", "entry": receipt}

    category = _find_category(receipt.get("门类ID"), receipt.get("门类名称"))
    category_status = str(category.get("status", "")) if category else "未确认"
    if category is None or category_status != "已确认":
        name = receipt.get("门类名称") or "未定"
        return {
            "ok": False,
            "message": f"门类「{name}」状态为{category_status}，没有确认门类的访谈不能编目到正式门类目录",
            "entry": receipt,
        }

    if receipt.get("status") == STATUS_PENDING:
        return {
            "ok": False,
            "message": "访谈尚未由数字化采集接收，请先凭采集凭证接收素材",
            "entry": receipt,
        }
    if receipt.get("status") == STATUS_CATALOGED:
        return {
            "ok": True,
            "message": f"{interview_label(receipt)} 已在正式门类目录，交付编号 {receipt.get('交付编号')}",
            "entry": receipt,
            "duplicate": True,
        }

    catalog_rows = store.aux_rows("formal_catalog")
    for row in catalog_rows:
        if row.get("回执ID") == receipt["id"]:
            return {
                "ok": True,
                "message": f"{interview_label(receipt)} 已编目，交付编号 {row.get('交付编号')}",
                "entry": receipt,
                "catalog_entry": row,
                "duplicate": True,
            }

    entry = {
        "id": max((int(item.get("id", 0)) for item in catalog_rows), default=0) + 1,
        "交付编号": receipt.get("交付编号") or _allocate_delivery(),
        "原录音编号": receipt.get("原录音编号", ""),
        "回执ID": receipt["id"],
        "受理号": receipt.get("受理号", ""),
        "访谈对象": receipt.get("访谈对象", ""),
        "门类ID": category["id"],
        "门类名称": category.get("门类名称", ""),
        "编目时间": _now(),
    }
    catalog_rows.append(entry)

    receipt["status"] = STATUS_CATALOGED
    receipt["pending"] = False
    receipt["abnormal"] = False
    receipt["门类状态"] = "已确认"
    receipt["门类ID"] = category["id"]
    receipt["门类名称"] = category.get("门类名称", "")
    receipt["存放位置"] = AREA_CONFIRMED
    receipt["交付编号"] = entry["交付编号"]
    receipt["编目时间"] = entry["编目时间"]
    _refresh_original(_find_original(receipt.get("原录音编号", "")))

    return {
        "ok": True,
        "message": (
            f"{interview_label(receipt)} 已编目到正式门类目录「{category.get('门类名称')}」，"
            f"交付编号 {entry['交付编号']}"
        ),
        "entry": receipt,
        "catalog_entry": entry,
    }


def revoke(receipt_id: int, reason: str = "") -> dict[str, Any]:
    """撤销归类：只解除这一张回执的认领。

    调查记录、原始录音和原录音编号都保留，仍可按原编号或交付编号寻回；
    同一录音的其他认领不受影响。
    """
    receipt = store.find(MODULE, int(receipt_id))
    if receipt is None:
        return {"ok": False, "message": f"{ENTITY} {receipt_id} 不存在", "entry": None}
    if receipt.get("status") == STATUS_REVOKED:
        return {
            "ok": True,
            "message": f"{interview_label(receipt)} 已撤销归类，可重新提交",
            "entry": receipt,
            "duplicate": True,
        }

    receipt["status"] = STATUS_REVOKED
    receipt["pending"] = False
    receipt["abnormal"] = False
    receipt["撤销时间"] = _now()
    if reason:
        receipt["备注说明"] = reason

    # 已编目的回执撤销时，正式目录里的条目只标记撤回、不物理删除，
    # 保证编目留痕仍可审计。
    for row in store.aux_rows("formal_catalog"):
        if row.get("回执ID") == receipt["id"]:
            row["状态"] = "已撤销"
            row["撤销时间"] = receipt["撤销时间"]

    recording = _find_original(receipt.get("原录音编号", ""))
    if recording is not None:
        # 原始录音不删除、不改编号；这里只记录认领解除，历史仍可回查。
        recording["最近撤销回执ID"] = receipt["id"]
        recording["认领状态"] = "部分解除" if _active_claims(recording["原录音编号"]) else "已解除"
        _refresh_original(recording)
    return {
        "ok": True,
        "message": (
            f"{interview_label(receipt)} 已撤销归类；调查记录和原始录音 "
            f"{receipt.get('原录音编号')} 仍可按原编号寻回"
        ),
        "entry": receipt,
        "original": recording,
    }


def _active_claims(recording_no: str) -> list[dict[str, Any]]:
    return [
        row for row in _receipts_for(recording_no)
        if row.get("status") != STATUS_REVOKED
    ]


def _refresh_original(recording: dict[str, Any] | None) -> None:
    """按当前有效认领重算原件的实际去向。

    同一段录音只有一份原件：只要有一张已接收/已编目且门类已确认的回执，
    原件就归入「已确认访谈」；否则只要有已接收回执，就归入「待复核区」，
    都还没有则保持「未入库」。撤销回执后随之回退。
    """
    if recording is None:
        return
    recording_no = recording.get("原录音编号", "")
    received = [
        row for row in _active_claims(recording_no)
        if row.get("status") in (STATUS_RECEIVED, STATUS_CATALOGED)
    ]
    confirmed = [row for row in received if row.get("门类状态") == "已确认"]
    if confirmed:
        recording["存放位置"] = AREA_CONFIRMED
    elif received:
        recording["存放位置"] = AREA_REVIEW
    else:
        recording["存放位置"] = AREA_NONE
    recording["签收状态"] = "已签收" if received else "待签收"
    if received:
        recording["签收回执ID"] = received[0]["id"]
    recording["交付编号"] = next(
        (str(row.get("交付编号", "")) for row in received if row.get("交付编号")),
        recording.get("交付编号", ""),
    )


def resubmit(receipt_id: int, investigator: str = "", note: str = "") -> dict[str, Any]:
    """撤销后重办：以原回执的信息生成一张新的待入库回执。"""
    revoked = store.find(MODULE, int(receipt_id))
    if revoked is None:
        return {"ok": False, "message": f"{ENTITY} {receipt_id} 不存在", "entry": None}
    if revoked.get("status") != STATUS_REVOKED:
        return {"ok": False, "message": "只有已撤销归类的回执才需要重新提交", "entry": revoked}
    return submit_claim(
        recording_no=revoked.get("原录音编号", ""),
        interviewee=revoked.get("访谈对象", ""),
        survey_id=revoked.get("调查记录ID"),
        category_id=revoked.get("门类ID"),
        category_name=revoked.get("门类名称", ""),
        investigator=investigator or revoked.get("调查员", ""),
        note=note or f"由已撤销回执 {revoked.get('受理号')} 重新提交",
    )


# ── 回查：凭原录音编号 / 交付编号读取 ────────────────────────────

def lookup(recording_no: str) -> dict[str, Any]:
    recording = _find_original(recording_no)
    if recording is None:
        return {"ok": False, "message": f"原录音编号 {recording_no} 不存在", "original": None}
    receipts = _receipts_for(recording_no)
    catalog_entries = [
        row for row in store.aux_rows("formal_catalog")
        if str(row.get("原录音编号", "")) == str(recording_no)
    ]
    active = [item for item in receipts if item.get("status") != STATUS_REVOKED]
    success = [item for item in active if item.get("status") in (STATUS_RECEIVED, STATUS_CATALOGED)]
    return {
        "ok": True,
        "message": (
            f"原录音 {recording_no} 共 {len(receipts)} 条认领记录，"
            f"其中 {len(active)} 条有效、{len(success)} 条已接收"
        ),
        "original": recording,
        "claims": [_receipt_view(item) for item in receipts],
        "active_claims": [_receipt_view(item) for item in active],
        "catalog": catalog_entries,
        "readable": {
            "访谈对象": recording.get("访谈对象", ""),
            "调查记录ID": recording.get("调查记录ID"),
            "调查记录编号": recording.get("调查记录编号", ""),
            "签收状态": recording.get("签收状态", ""),
            "交付编号": recording.get("交付编号", ""),
            "存放位置": recording.get("存放位置", ""),
            "门类": [item.get("门类名称", "") for item in active],
            "受理号": [item.get("受理号", "") for item in active],
        },
    }


def lookup_delivery(delivery_no: str) -> dict[str, Any]:
    for row in store.rows(MODULE):
        if str(row.get("交付编号", "")) == str(delivery_no):
            result = lookup(row.get("原录音编号", ""))
            result["delivery"] = delivery_no
            result["claim"] = _receipt_view(row)
            return result
    for row in store.aux_rows("original_recordings"):
        if str(row.get("交付编号", "")) == str(delivery_no):
            result = lookup(row.get("原录音编号", ""))
            result["delivery"] = delivery_no
            return result
    return {"ok": False, "message": f"交付编号 {delivery_no} 未找到原始录音", "original": None}


def list_catalog(category_id: int | None = None) -> list[dict[str, Any]]:
    rows = list(store.aux_rows("formal_catalog"))
    if category_id is not None:
        rows = [row for row in rows if str(row.get("门类ID", "")) == str(category_id)]
    return rows


# ── 资源路由挂载的模块服务 ──────────────────────────────────────

class InterviewReceiptService(BaseModuleService):
    MODULE = MODULE
    ENTITY = ENTITY
    OPERATION_TERM = "接收素材"
    LIST_FIELDS = [
        "受理号", "采集凭证", "原录音编号", "访谈对象", "调查记录编号",
        "调查员", "门类名称", "门类状态", "存放位置", "交付编号", "备注说明",
    ]
    REQUIRED_FIELDS = ["原录音编号", "访谈对象"]
    STATUS_ORDER = [STATUS_PENDING, STATUS_RECEIVED, STATUS_CATALOGED, STATUS_REVOKED]
    ACTION_RULES = {
        "接收素材": STATUS_RECEIVED,
        "编目入库": STATUS_CATALOGED,
        "撤销归类": STATUS_REVOKED,
        "重新提交": STATUS_PENDING,
    }
    NEGATIVE_ACTIONS = ["撤销归类"]

    def create_entry(self, values: dict[str, Any]) -> tuple[dict[str, Any] | None, list[str]]:
        result = submit_claim(
            recording_no=str(values.get("原录音编号", "")),
            interviewee=str(values.get("访谈对象", "")),
            category_id=int(values["门类ID"]) if str(values.get("门类ID", "")).strip().isdigit() else None,
            category_name=str(values.get("门类名称", "")),
            investigator=str(values.get("调查员", "")),
            note=str(values.get("备注说明", "")),
        )
        if not result["ok"]:
            return None, [result["message"]]
        return result["entry"], []

    def create_error_message(self, missing: list[str]) -> str:
        return missing[0] if missing else "登记失败"

    def create_success_message(self, entry: dict[str, Any]) -> str:
        return (
            f"访谈回执已登记，受理号 {entry['受理号']}，"
            f"采集凭证 {entry['采集凭证']}；门类状态：{entry['门类状态']}"
        )

    def run_action(self, entry_id: int, action: str) -> tuple[dict[str, Any] | None, str]:
        if action == "接收素材":
            result = receive(receipt_id=entry_id)
        elif action == "编目入库":
            result = catalog(receipt_id=entry_id)
        elif action == "撤销归类":
            result = revoke(entry_id)
        elif action == "重新提交":
            result = resubmit(entry_id)
        else:
            return None, f"动作「{action}」不属于{MODULE}可执行范围"
        if not result["ok"]:
            # 资源路由以 entry 是否存在判断成功；失败时不能把回执当成功返回。
            return None, result["message"]
        return result.get("entry"), result["message"]
