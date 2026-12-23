"""SurveySimulationBot — giao diện terminal. Chạy: python main.py"""
from __future__ import annotations

import logging
import shutil

from survey_bot import data_generator, form_inspector, form_tester, report, sheets_manager, validator
from survey_bot.config import Settings, load_settings
from survey_bot.errors import BotError
from survey_bot.logger import setup_logging
from survey_bot.models import FormSchema, QuestionType

logger = logging.getLogger(__name__)

BANNER = """========================================
       SURVEY SIMULATION BOT
========================================"""
MENU = """
[1] Kiểm tra Google Forms
[2] Sinh 100 hồ sơ mô phỏng
[3] Kiểm tra tính hợp lệ dữ liệu
[4] Xuất dữ liệu lên Google Sheets
[5] Kiểm thử giao diện Google Forms
[6] Xem báo cáo
[0] Thoát"""


def _confirm(msg: str) -> bool:
    return input(f"{msg} (y/N): ").strip().lower() == "y"


def menu_inspect(settings: Settings) -> None:
    default = settings.form_url
    url = input(f"Nhập URL Google Forms{f' [Enter = {default}]' if default else ''}: ").strip() or default
    if not url:
        print("[LỖI] Chưa có URL. Nhập trực tiếp hoặc đặt FORM_URL trong .env.")
        return
    schema = form_inspector.inspect_form(url, settings)
    print(f"\n[OK] Đã phân tích: {schema.form_title}")
    counts: dict[str, int] = {}
    for q in schema.questions:
        counts[q.type.value] = counts.get(q.type.value, 0) + 1
    for t, n in sorted(counts.items()):
        print(f"  {t}: {n}")
    print(f"  Bắt buộc: {sum(q.required for q in schema.questions)}")
    for q in schema.questions:
        if q.type is QuestionType.UNKNOWN:
            print(f"  [UNKNOWN] {q.id}: {q.title} — hãy sửa type/options trong questions.json nếu cần")
    print(f"Đã lưu: {settings.questions_path}")


def menu_generate(settings: Settings) -> None:
    if not settings.questions_path.exists():
        if settings.sample_questions_path.exists() and _confirm("Chưa có questions.json. Dùng dữ liệu MẪU để học tập?"):
            settings.questions_path.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(settings.sample_questions_path, settings.questions_path)
            print(f"Đã copy dữ liệu mẫu → {settings.questions_path}")
        else:
            print("Hãy chạy menu [1] trước, hoặc copy data/questions.sample.json thành data/questions.json.")
            return
    schema = FormSchema.load(settings.questions_path)
    raw = input("Random seed (Enter = ngẫu nhiên; nhập số để tái tạo lần mô phỏng): ").strip()
    seed: int | None = None
    if raw:
        try:
            seed = int(raw)
        except ValueError:
            print("[CẢNH BÁO] Seed không phải số nguyên — dùng ngẫu nhiên.")
    meta = data_generator.generate(schema, settings, seed)
    print(f"\n[OK] Đã sinh {meta['record_count']} hồ sơ SYNTHETIC.")
    print(f"Run ID: {meta['run_id']} | Seed: {meta['seed']} (nhập lại seed này để tái tạo)")
    print(f"Đã lưu: {settings.responses_path}")


def menu_validate(settings: Settings) -> None:
    r = validator.validate_files(settings)
    print(f"\nTổng: {r['total']} | Hợp lệ: {r['valid']} | Không hợp lệ: {r['invalid']} | Trùng lặp: {r['duplicates']}")
    for name, ok in r["checks"].items():
        print(f"  {'[ĐẠT]' if ok else '[LỖI]'} {name}")
    for e in r["errors"][:10]:
        print(f"  - {e['response_id'] or 'TOÀN CỤC'} / {e['question_id'] or '-'}: [{e['code']}] {e['message']}")
    if len(r["errors"]) > 10:
        print(f"  ... và {len(r['errors']) - 10} lỗi nữa trong output/validation_report.json")
    print("KẾT LUẬN:", "ĐẠT — có thể xuất Sheets." if r["passed"] else "KHÔNG ĐẠT — chặn xuất cho tới khi sửa xong.")


def menu_export(settings: Settings) -> None:
    result = sheets_manager.export_run(settings, confirm=_confirm)
    print(f"\n[OK] Đã ghi {result['rows_written']} hàng vào '{result['sheet']}' "
          f"(tổng {result['total_data_rows']} hàng dữ liệu). Đã kiểm tra số hàng sau ghi.")
    print(f"Run ID: {result['run_id']} — xuất lại cùng Run ID sẽ cập nhật đúng các hàng của lần chạy này.")


def menu_test(settings: Settings) -> None:
    print("\nKiểm thử giao diện KHÔNG gửi dữ liệu theo mặc định.")
    print("Tùy chọn nâng cao: gửi 5 phản hồi thử nghiệm với đáp án ngẫu nhiên.")
    print("CHỈ dùng trên form THỬ NGHIỆM do BẠN SỞ HỮU. Không dùng trên khảo sát chính thức.")
    submit = False
    if _confirm("Bạn có muốn gửi 5 phản hồi thử nghiệm với đáp án ngẫu nhiên?"):
        typed = input('Gõ "YES" để xác nhận bạn SỞ HỮU form thử nghiệm này: ').strip()
        submit = typed == "YES"
        if not submit:
            print("Không xác nhận — chỉ kiểm thử giao diện, không gửi.")
    r = form_tester.test_form(settings, submit_test=submit)
    print(f"\nTrạng thái: {r['status']} | Tải trang: {'OK' if r['load_ok'] else 'LỖI'}")
    print(f"Câu hỏi DOM: {r['dom_question_count']} / schema: {r['schema_question_count']}")
    print(f"Kiểm tra bắt buộc: {r['required_validation']} | Tương tác được: {r['interactable']}")
    for m in r["type_mismatches"]:
        print(f"  [LỆCH LOẠI] #{m['index']} {m['question_id']}: schema={m['expected']} DOM={m['actual']}")
    for t in r["unknown_questions"]:
        print(f"  [UNKNOWN] {t}")
    for t in r["not_interactable"]:
        print(f"  [KHÔNG TƯƠNG TÁC] {t}")
    sub = r["test_submission"]
    if sub.get("performed"):
        print(
            "Phản hồi thử nghiệm: "
            f"{sub.get('confirmed_count', 0)}/{sub.get('attempt_count', 0)} xác nhận thành công"
        )
        if not sub.get("confirmed"):
            print(f"  Lý do: {sub.get('reason', '')}")
    elif submit:
        print(f"Không gửi thử: {sub.get('reason', '')}")
    print("Chi tiết: output/form_test_report.json")


def menu_report(settings: Settings) -> None:
    report.print_report(report.build_report(settings))


HANDLERS = {"1": menu_inspect, "2": menu_generate, "3": menu_validate,
            "4": menu_export, "5": menu_test, "6": menu_report}


def main() -> None:
    settings = load_settings()
    setup_logging(settings.logs_dir)
    print(BANNER)
    while True:
        print(MENU)
        try:
            choice = input("\nChọn chức năng: ").strip()
        except (KeyboardInterrupt, EOFError):
            print("\nTạm biệt!")
            break
        if choice == "0":
            print("Tạm biệt!")
            break
        handler = HANDLERS.get(choice)
        if handler is None:
            print("Lựa chọn không hợp lệ — nhập 0–6.")
            continue
        try:
            handler(settings)
        except BotError as e:
            logger.warning("Lỗi nghiệp vụ: %s", e)
            print(f"\n[LỖI] {e}")
        except (KeyboardInterrupt, EOFError):
            print("\nĐã hủy thao tác hiện tại.")
        except Exception as e:  # noqa: BLE001 — không để crash menu
            logger.exception("Lỗi không mong đợi")
            print(f"\n[LỖI KHÔNG MONG ĐỢI] {e} — xem logs/bot.log để biết chi tiết.")


if __name__ == "__main__":
    main()