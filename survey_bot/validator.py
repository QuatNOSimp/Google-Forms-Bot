"""MODULE 3 — VALIDATOR: 7 kiểm tra bắt buộc, xuất output/validation_report.json.

Dữ liệu không hợp lệ sẽ bị chặn xuất lên Sheets (sheets_manager gọi lại module này).
"""
from __future__ import annotations

import json
import logging
from typing import Any

from .config import DATA_TYPE_LABEL, META_COLUMNS, RECORD_COUNT, Settings
from .models import Answer, FormSchema, Question, QuestionType, canonical_answers, load_responses, now_iso

logger = logging.getLogger(__name__)


def _is_empty(val: Answer) -> bool:
    return val is None or (isinstance(val, (str, list, dict)) and len(val) == 0)


def _check_answer(q: Question, val: Answer, rid: str, errors: list[dict]) -> None:
    def err(code: str, msg: str) -> None:
        errors.append({"response_id": rid, "question_id": q.id, "code": code, "message": msg})

    if _is_empty(val):
        if q.required:
            err("REQUIRED_EMPTY", f"Câu bắt buộc '{q.title}' bị bỏ trống")
        return

    match q.type:
        case QuestionType.SHORT_ANSWER | QuestionType.PARAGRAPH:
            if not isinstance(val, str):
                err("WRONG_TYPE", f"'{q.title}': cần chuỗi, got {type(val).__name__}")
        case QuestionType.MULTIPLE_CHOICE | QuestionType.DROPDOWN:
            if not isinstance(val, str):
                err("WRONG_TYPE", f"'{q.title}': cần chuỗi đáp án")
            elif val not in q.options:
                err("INVALID_OPTION", f"'{q.title}': '{val}' không thuộc danh sách hợp lệ")
        case QuestionType.CHECKBOXES:
            if not isinstance(val, list) or not all(isinstance(v, str) for v in val):
                err("WRONG_TYPE", f"'{q.title}': cần danh sách chuỗi")
            else:
                for v in val:
                    if v not in q.options:
                        err("INVALID_OPTION", f"'{q.title}': '{v}' không hợp lệ")
        case QuestionType.LINEAR_SCALE:
            if isinstance(val, bool) or not isinstance(val, int):
                err("WRONG_TYPE", f"'{q.title}': thang điểm phải là số nguyên")
            elif not isinstance(q.scale_min, int) or not isinstance(q.scale_max, int):
                err("SCALE_RANGE", f"'{q.title}': thiếu giới hạn trong questions.json")
            elif not (q.scale_min <= val <= q.scale_max):
                err("SCALE_RANGE", f"'{q.title}': {val} ngoài [{q.scale_min}, {q.scale_max}]")
        case QuestionType.MULTIPLE_CHOICE_GRID | QuestionType.CHECKBOX_GRID:
            if not isinstance(val, dict):
                err("WRONG_TYPE", f"'{q.title}': lưới cần dict hàng→đáp án")
                return
            if q.required and set(val) != set(q.rows):
                err("REQUIRED_EMPTY", f"'{q.title}': thiếu hàng {sorted(set(q.rows) - set(val))}")
            for row, cell in val.items():
                if row not in q.rows:
                    err("INVALID_OPTION", f"'{q.title}': hàng '{row}' không có trong cấu trúc")
                    continue
                if q.type is QuestionType.MULTIPLE_CHOICE_GRID:
                    if not isinstance(cell, str) or cell not in q.columns:
                        err("INVALID_OPTION", f"'{q.title}' hàng '{row}': cột không hợp lệ")
                else:
                    if not isinstance(cell, list) or not cell or not all(isinstance(c, str) and c in q.columns for c in cell):
                        err("INVALID_OPTION", f"'{q.title}' hàng '{row}': cần ≥1 cột hợp lệ")
        case QuestionType.UNKNOWN:
            err("WRONG_TYPE", f"'{q.title}': câu UNKNOWN không thể có đáp án hợp lệ")


def validate(schema: FormSchema, records: list[dict[str, Any]], meta: dict[str, Any]) -> dict[str, Any]:
    """Chạy 7 kiểm tra, trả báo cáo đầy đủ (không raise khi dữ liệu lỗi)."""
    errors: list[dict] = []
    count_ok = len(records) == RECORD_COUNT
    if not count_ok:
        errors.append({"response_id": None, "question_id": None, "code": "COUNT_MISMATCH",
                       "message": f"Cần đúng {RECORD_COUNT} hồ sơ, hiện có {len(records)}"})
    if meta.get("data_type") != DATA_TYPE_LABEL:
        errors.append({"response_id": None, "question_id": None, "code": "LABEL",
                       "message": "meta.data_type phải là SYNTHETIC"})

    qmap = {q.id: q for q in schema.questions}
    seen: dict[str, str] = {}
    duplicates = 0
    for rec in records:
        rid = str(rec.get("Response_ID", "?"))
        for f in META_COLUMNS:
            if f not in rec:
                errors.append({"response_id": rid, "question_id": None, "code": "MISSING_FIELD",
                               "message": f"Thiếu trường '{f}'"})
        if rec.get("Data_Type") != DATA_TYPE_LABEL:
            errors.append({"response_id": rid, "question_id": None, "code": "LABEL",
                           "message": "Data_Type phải là SYNTHETIC"})
        answers = rec.get("answers")
        if not isinstance(answers, dict):
            errors.append({"response_id": rid, "question_id": None, "code": "WRONG_TYPE",
                           "message": "Thiếu/sai kiểu trường 'answers'"})
            continue
        for qid in set(qmap) - set(answers):
            errors.append({"response_id": rid, "question_id": qid, "code": "MISSING_FIELD",
                           "message": f"Hồ sơ thiếu câu hỏi '{qid}'"})
        for qid in set(answers) - set(qmap):
            errors.append({"response_id": rid, "question_id": qid, "code": "MISSING_FIELD",
                           "message": f"Trường thừa '{qid}' không có trong questions.json"})
        for q in schema.questions:
            _check_answer(q, answers.get(q.id), rid, errors)
        key = canonical_answers(answers)
        if key in seen:
            duplicates += 1
            errors.append({"response_id": rid, "question_id": None, "code": "DUPLICATE_RECORD",
                           "message": f"Trùng toàn bộ với {seen[key]}"})
        else:
            seen[key] = rid

    invalid_ids = {e["response_id"] for e in errors if e.get("response_id")}
    codes = {e["code"] for e in errors}
    report = {
        "run_id": meta.get("run_id"), "checked_at": now_iso(),
        "total": len(records), "valid": len(records) - len(invalid_ids),
        "invalid": len(invalid_ids), "duplicates": duplicates,
        "passed": not errors,
        "checks": {
            "exact_100": count_ok,
            "no_duplicates": "DUPLICATE_RECORD" not in codes,
            "required_answered": "REQUIRED_EMPTY" not in codes,
            "valid_options": "INVALID_OPTION" not in codes,
            "scale_in_range": "SCALE_RANGE" not in codes,
            "correct_types": "WRONG_TYPE" not in codes,
            "no_missing_fields": "MISSING_FIELD" not in codes,
            "synthetic_label": "LABEL" not in codes,
        },
        "errors": errors,
    }
    logger.info("Validate: total=%d valid=%d invalid=%d duplicates=%d passed=%s",
                report["total"], report["valid"], report["invalid"], duplicates, report["passed"])
    return report


def validate_files(settings: Settings) -> dict[str, Any]:
    """Nạp questions.json + responses.json, kiểm tra, ghi báo cáo ra output/."""
    schema = FormSchema.load(settings.questions_path)
    data = load_responses(settings.responses_path)
    report = validate(schema, data["records"], data["meta"])
    out = settings.output_dir / "validation_report.json"
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    return report