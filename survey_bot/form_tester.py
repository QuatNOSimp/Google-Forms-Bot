"""MODULE 5 — SELENIUM FORM TESTER: kiểm thử giao diện, đối chiếu questions.json.

Mặc định KHÔNG gửi gì. Chỉ khi submit_test=True (menu [5] đã xác nhận kép,
form thử nghiệm do người dùng sở hữu) mới gửi 5 phản hồi với đáp án ngẫu nhiên.
Câu hỏi trả lời ngắn được bỏ qua. Không bao giờ gửi 100 hồ sơ vào Forms.
"""
from __future__ import annotations

import json
import logging
import random
import time

from selenium.common.exceptions import TimeoutException, WebDriverException
from selenium.webdriver.common.by import By
from selenium.webdriver.remote.webdriver import WebDriver
from selenium.webdriver.remote.webelement import WebElement
from selenium.webdriver.support.ui import WebDriverWait

from . import browser as br
from .config import Settings
from .errors import BotError, BrowserError
from .form_inspector import parse_item
from .models import FormSchema, Question, QuestionType, now_iso

logger = logging.getLogger(__name__)

TEST_SUBMISSION_COUNT = 5


def _probe_item(driver: WebDriver, item: WebElement) -> bool:
    """Kiểm tra item có tương tác được không (không gửi dữ liệu)."""
    try:
        for sel in (br.SEL_TEXTAREA, br.SEL_TEXT):
            els = [e for e in item.find_elements(By.CSS_SELECTOR, sel) if e.is_displayed() and e.is_enabled()]
            if els:
                els[0].send_keys("SYNTHETIC_PROBE")
                els[0].clear()
                return True
        lbs = item.find_elements(By.CSS_SELECTOR, br.SEL_LISTBOX)
        if lbs:
            br.click_js(driver, lbs[0])
            time.sleep(0.3)
            opened = any(o.is_displayed() for o in driver.find_elements(By.CSS_SELECTOR, br.SEL_OPTION))
            br.close_dropdown(driver)
            return opened
        for sel in (br.SEL_RADIO, br.SEL_CHECKBOX):
            if any(e.is_enabled() for e in item.find_elements(By.CSS_SELECTOR, sel)):
                return True
        return False
    except WebDriverException:
        return False


def _probe_required(driver: WebDriver, schema: FormSchema) -> str:
    """Bấm Tiếp khi bỏ trống câu bắt buộc → Forms phải hiện lỗi (không gửi gì)."""
    if not any(q.required for q in schema.questions):
        return "NO_REQUIRED"
    nxt = br.find_button(driver, br.NEXT_LABELS)
    if not nxt:
        return "NOT_TESTED"  # form 1 trang: không bấm Gửi để thử, chỉ đối chiếu dấu *
    br.click_js(driver, nxt)
    try:
        WebDriverWait(driver, 5).until(
            lambda d: "bắt buộc" in br.body_text(d) or "required" in br.body_text(d))
        return "OK"
    except TimeoutException:
        return "FAILED"


def _click_random_option(driver: WebDriver, options: list[WebElement]) -> None:
    if options:
        br.click_js(driver, random.choice(options))


def _fill_random_item(driver: WebDriver, item: WebElement, q: Question) -> None:
    """Điền ngẫu nhiên một câu hỏi DOM theo loại đã nhận diện."""
    if q.type is QuestionType.SHORT_ANSWER:
        return

    if q.type is QuestionType.PARAGRAPH:
        target = next(
            (
                el
                for el in item.find_elements(By.CSS_SELECTOR, br.SEL_TEXTAREA)
                if el.is_displayed() and el.is_enabled()
            ),
            None,
        )
        if target:
            target.clear()
            target.send_keys(
                f"SYNTHETIC_RANDOM_{random.randrange(1_000_000):06d} "
                "— câu trả lời mô phỏng ngẫu nhiên."
            )
        return

    if q.type is QuestionType.DROPDOWN:
        listboxes = item.find_elements(By.CSS_SELECTOR, br.SEL_LISTBOX)
        if not listboxes:
            return
        br.click_js(driver, listboxes[0])
        time.sleep(0.3)
        options = [
            el
            for el in driver.find_elements(By.CSS_SELECTOR, br.SEL_OPTION)
            if el.is_displayed() and not br.is_other(el)
        ]
        _click_random_option(driver, options)
        br.close_dropdown(driver)
        return

    if q.type is QuestionType.MULTIPLE_CHOICE_GRID:
        for group in item.find_elements(By.CSS_SELECTOR, br.SEL_RADIOGROUP):
            radios = [
                el
                for el in group.find_elements(By.CSS_SELECTOR, br.SEL_RADIO)
                if el.is_enabled() and not br.is_other(el)
            ]
            _click_random_option(driver, radios)
        return

    if q.type is QuestionType.CHECKBOX_GRID:
        for row in item.find_elements(By.CSS_SELECTOR, '[role="list"]'):
            checkboxes = [
                el
                for el in row.find_elements(By.CSS_SELECTOR, br.SEL_CHECKBOX)
                if el.is_enabled() and not br.is_other(el)
            ]
            if checkboxes:
                for checkbox in random.sample(
                    checkboxes, k=random.randint(1, len(checkboxes))
                ):
                    br.click_js(driver, checkbox)
        return

    if q.type is QuestionType.LINEAR_SCALE:
        radios = [
            el
            for el in item.find_elements(By.CSS_SELECTOR, br.SEL_RADIO)
            if el.is_enabled() and not br.is_other(el)
        ]
        _click_random_option(driver, radios)
        return

    if q.type is QuestionType.MULTIPLE_CHOICE:
        radios = [
            el
            for el in item.find_elements(By.CSS_SELECTOR, br.SEL_RADIO)
            if el.is_enabled() and not br.is_other(el)
        ]
        _click_random_option(driver, radios)
        return

    if q.type is QuestionType.CHECKBOXES:
        checkboxes = [
            el
            for el in item.find_elements(By.CSS_SELECTOR, br.SEL_CHECKBOX)
            if el.is_enabled() and not br.is_other(el)
        ]
        if checkboxes:
            for checkbox in random.sample(
                checkboxes, k=random.randint(1, len(checkboxes))
            ):
                br.click_js(driver, checkbox)


def _single_test_submission(driver: WebDriver, settings: Settings) -> dict:
    """Gửi một phản hồi với đáp án ngẫu nhiên — chỉ chạy trên trang cuối."""
    btn = br.find_button(driver, br.SUBMIT_LABELS)
    if not btn:
        return {"performed": False, "reason": "Không tìm thấy nút Gửi."}
    logger.warning("Gửi phản hồi thử nghiệm với đáp án ngẫu nhiên theo xác nhận người dùng.")
    br.click_js(driver, btn)
    try:
        WebDriverWait(driver, settings.page_load_timeout).until(
            lambda d: any(m in br.body_text(d) for m in br.CONFIRM_MARKERS)
            or "formresponse" in d.current_url.lower())
        return {"performed": True, "confirmed": True, "mode": "RANDOM"}
    except TimeoutException:
        return {"performed": True, "confirmed": False,
                "reason": "Không thấy trang xác nhận — có thể bị chặn bởi validate email/đăng nhập/CAPTCHA."}


def _reopen_and_submit(driver: WebDriver, settings: Settings, url: str) -> dict:
    """Mở lại form và gửi một phản hồi thử nghiệm độc lập."""
    state = br.open_form(driver, url, settings.page_load_timeout)
    if (
        state["captcha"]
        or state["login_required"]
        or state["closed"]
        or (not state["items_present"] and not state["has_next"])
    ):
        return {"performed": False, "reason": "Bị chặn truy cập khi mở lại form."}

    for _page in br.iter_pages(
        driver,
        settings.page_load_timeout,
        fill_required=False,
    ):
        for item in br.displayed_items(driver):
            q = parse_item(driver, item, "repeat")
            if q is not None:
                _fill_random_item(driver, item, q)

    return _single_test_submission(driver, settings)


def _submission_summary(results: list[dict]) -> dict:
    """Tổng hợp các lần gửi thử nghiệm."""
    confirmed_count = sum(1 for result in results if result.get("confirmed"))
    reasons = [result.get("reason", "") for result in results if result.get("reason")]
    return {
        "performed": bool(results),
        "confirmed": confirmed_count == TEST_SUBMISSION_COUNT,
        "mode": "RANDOM",
        "attempt_count": len(results),
        "confirmed_count": confirmed_count,
        "attempts": results,
        "reason": "; ".join(reasons),
    }


def test_form(settings: Settings, submit_test: bool = False) -> dict:
    """Kiểm thử giao diện form, đối chiếu schema, ghi output/form_test_report.json."""
    schema = FormSchema.load(settings.questions_path)
    url = schema.form_url or settings.form_url
    if not url:
        raise BotError("Chưa có URL form. Chạy menu [1] hoặc đặt FORM_URL trong .env.")

    report: dict = {
        "tested_at": now_iso(), "url": url, "status": "BLOCKED",
        "load_ok": False, "closed": False, "login_required": False, "captcha": False,
        "schema_question_count": len(schema.questions), "dom_question_count": 0,
        "count_mismatch": False, "type_mismatches": [], "required_mismatches": [],
        "title_mismatches": [], "unknown_questions": [],
        "interactable": 0, "not_interactable": [],
        "required_validation": "NOT_TESTED",
        "test_submission": {"performed": False, "reason": "Không yêu cầu gửi thử."},
    }

    with br.chrome_driver(settings) as driver:
        state = br.open_form(driver, url, settings.page_load_timeout)
        report.update({k: state[k] for k in ("closed", "login_required", "captcha")})
        if (
            state["captcha"]
            or state["login_required"]
            or state["closed"]
            or (not state["items_present"] and not state["has_next"])
        ):
            report["note"] = "Bị chặn truy cập — bot không vượt CAPTCHA/đăng nhập, không gửi gì."
            _save(settings, report)
            return report
        report["load_ok"] = True
        report["required_validation"] = _probe_required(driver, schema)

        dom_questions = []
        idx = 1
        try:
            for _page in br.iter_pages(
                driver,
                settings.page_load_timeout,
                fill_required=not submit_test,
            ):
                for item in br.displayed_items(driver):
                    q = parse_item(driver, item, f"dom{idx}")
                    if q is None:
                        continue
                    if _probe_item(driver, item):
                        report["interactable"] += 1
                    else:
                        report["not_interactable"].append(q.title)
                    if submit_test:
                        _fill_random_item(driver, item, q)
                    dom_questions.append(q)
                    idx += 1
        except BrowserError as e:
            skipped_required = [
                q.title
                for q in schema.questions
                if q.required and q.type is QuestionType.SHORT_ANSWER
            ]
            reason = (
                "Không thể chuyển trang vì câu trả lời ngắn bắt buộc đã được bỏ qua"
                f": {', '.join(skipped_required)}."
                if skipped_required
                else str(e)
            )
            report["test_submission"] = {
                "performed": False,
                "confirmed": False,
                "attempt_count": 0,
                "confirmed_count": 0,
                "reason": reason,
            }
            report["note"] = str(e)
            report["status"] = "FAIL"
            _save(settings, report)
            return report
        report["dom_question_count"] = len(dom_questions)
        report["count_mismatch"] = len(dom_questions) != len(schema.questions)

        norm = lambda s: " ".join(s.split()).lower()
        for i, (s, d) in enumerate(zip(schema.questions, dom_questions), start=1):
            if s.type is not d.type:
                report["type_mismatches"].append(
                    {"index": i, "question_id": s.id, "expected": s.type.value, "actual": d.type.value})
            if s.required != d.required:
                report["required_mismatches"].append(
                    {"index": i, "question_id": s.id, "expected": s.required, "actual": d.required})
            if norm(s.title) != norm(d.title):
                report["title_mismatches"].append({"index": i, "schema": s.title, "dom": d.title})
        report["unknown_questions"] = sorted(
            {q.title for q in schema.questions + dom_questions if q.type is QuestionType.UNKNOWN})

        if submit_test:
            submission_results = [_single_test_submission(driver, settings)]
            for _ in range(TEST_SUBMISSION_COUNT - 1):
                submission_results.append(
                    _reopen_and_submit(driver, settings, url)
                )
            report["test_submission"] = _submission_summary(submission_results)

    hard_fail = (report["count_mismatch"] or report["type_mismatches"] or report["required_mismatches"]
                 or report["not_interactable"] or report["required_validation"] == "FAILED"
                 or (
                     submit_test
                     and report["test_submission"].get("confirmed_count", 0)
                     < TEST_SUBMISSION_COUNT
                 ))
    soft_warn = report["unknown_questions"] or report["title_mismatches"]
    report["status"] = "FAIL" if hard_fail else ("WARN" if soft_warn else "PASS")
    _save(settings, report)
    logger.info("Form test: %s (DOM=%d, schema=%d)", report["status"],
                report["dom_question_count"], report["schema_question_count"])
    return report


def _save(settings: Settings, report: dict) -> None:
    (settings.output_dir / "form_test_report.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")