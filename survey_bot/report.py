"""MODULE 6 — REPORT: tổng hợp trạng thái toàn bộ quy trình từ output/."""
from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any

from .config import Settings
from .errors import BotError
from .models import FormSchema, QuestionType, load_responses, now_iso

logger = logging.getLogger(__name__)


def _read_json(path: Path) -> dict | None:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError):
        return None


def build_report(settings: Settings) -> dict[str, Any]:
    """Đọc mọi artifact, dựng báo cáo tổng hợp, ghi output/report.json."""
    questions: dict[str, Any] = {"available": False}
    try:
        schema = FormSchema.load(settings.questions_path)
        unknown = [q for q in schema.questions if q.type is QuestionType.UNKNOWN]
        questions = {
            "available": True, "form_title": schema.form_title, "source": schema.source,
            "total": len(schema.questions), "recognized": len(schema.questions) - len(unknown),
            "unknown": len(unknown), "unknown_titles": [q.title for q in unknown],
        }
    except BotError:
        pass

    generation: dict[str, Any] = {"available": False}
    run_id = None
    try:
        data = load_responses(settings.responses_path)
        meta = data["meta"]
        run_id = meta.get("run_id")
        generation = {"available": True, **{k: meta.get(k) for k in
                      ("run_id", "seed", "record_count", "generated_at", "data_type")}}
    except BotError:
        pass

    validation = _read_json(settings.output_dir / "validation_report.json")
    if validation and run_id and validation.get("run_id") != run_id:
        validation["stale"] = True  # báo cáo của lần chạy khác

    report = {
        "generated_at": now_iso(),
        "questions": questions,
        "generation": generation,
        "validation": validation or {"available": False},
        "sheets": _read_json(settings.output_dir / "sheets_export.json") or {"available": False},
        "form_test": _read_json(settings.output_dir / "form_test_report.json") or {"available": False},
    }
    (settings.output_dir / "report.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    return report


def print_report(report: dict[str, Any]) -> None:
    """In báo cáo tiếng Việt ra terminal."""
    g, q, v = report["generation"], report["questions"], report["validation"]
    s, f = report["sheets"], report["form_test"]
    line = "=" * 46
    print(f"\n{line}\n           BÁO CÁO TỔNG HỢP\n{line}")
    print(f"Thời điểm: {report['generated_at']}")

    print("\n— Sinh dữ liệu —")
    if g.get("available"):
        print(f"Tổng hồ sơ đã sinh : {g['record_count']} (nhãn {g['data_type']})")
        print(f"Run ID / Seed      : {g['run_id']} / {g['seed']}")
    else:
        print("Chưa thực hiện (menu [2]).")

    print("\n— Kiểm tra hợp lệ —")
    if v.get("checked_at"):
        stale = " [CẢNH BÁO: của lần chạy khác]" if v.get("stale") else ""
        print(f"Hợp lệ / Không hợp lệ / Trùng lặp: {v['valid']} / {v['invalid']} / {v['duplicates']}{stale}")
        print(f"Kết luận: {'ĐẠT' if v['passed'] else 'KHÔNG ĐẠT'}")
    else:
        print("Chưa thực hiện (menu [3]).")

    print("\n— Câu hỏi —")
    if q.get("available"):
        print(f"Đã nhận diện: {q['recognized']}/{q['total']} | Chưa nhận diện (UNKNOWN): {q['unknown']}")
        for t in q.get("unknown_titles", []):
            print(f"  [UNKNOWN] {t}")
    else:
        print("Chưa có questions.json (menu [1]).")

    print("\n— Google Sheets —")
    if s.get("status"):
        if s["status"] == "SUCCESS":
            print(f"Kết nối: THÀNH CÔNG | Đã ghi {s['rows_written']} hàng vào '{s['sheet']}' "
                  f"(tổng {s['total_data_rows']} hàng dữ liệu) | Run: {s['run_id']}")
        else:
            print(f"Kết nối: THẤT BẠI — {s.get('error', 'không rõ')}")
    else:
        print("Chưa xuất (menu [4]).")

    print("\n— Kiểm thử Google Forms —")
    if f.get("tested_at"):
        print(f"Trạng thái: {f['status']} | Câu hỏi DOM: {f['dom_question_count']} "
              f"| Lệch loại: {len(f['type_mismatches'])} | UNKNOWN: {len(f['unknown_questions'])}")
        sub = f.get("test_submission", {})
        if sub.get("performed"):
            print(f"Phản hồi thử nghiệm: đã gửi, xác nhận={'CÓ' if sub.get('confirmed') else 'KHÔNG'}")
    else:
        print("Chưa kiểm thử (menu [5]).")
    print(line)