"""MODULE 1 — FORM INSPECTOR: phân tích cấu trúc Google Forms, xuất questions.json.

Chính sách: không suy đoán. Câu hỏi không nhận diện chắc chắn → UNKNOWN.
Không vượt CAPTCHA/đăng nhập, không gửi phản hồi.
"""
from __future__ import annotations

import logging
import re
import shutil
import time
from urllib.parse import urlparse

from selenium.webdriver.common.by import By
from selenium.webdriver.remote.webdriver import WebDriver
from selenium.webdriver.remote.webelement import WebElement
from selenium.webdriver.support.ui import WebDriverWait

from . import browser as br
from .config import Settings
from .errors import InspectionError
from .models import FormSchema, Question, QuestionType, now_iso

logger = logging.getLogger(__name__)


def validate_form_url(url: str) -> str:
    """Chỉ chấp nhận URL Google Forms / forms.gle hợp lệ."""
    url = url.strip()
    parsed = urlparse(url)
    if parsed.scheme not in {"http", "https"}:
        raise InspectionError("URL phải bắt đầu bằng https:// (Google Forms).")
    if parsed.netloc == "forms.gle":
        return url
    if parsed.netloc == "docs.google.com" and "/forms/" in parsed.path:
        if "/edit" in parsed.path:
            raise InspectionError("URL dạng /edit cần đăng nhập. Hãy dùng link /viewform công khai của form.")
        return url
    raise InspectionError("URL không phải Google Forms. Ví dụ: https://docs.google.com/forms/d/e/.../viewform")


def _parse_dropdown(driver: WebDriver, item: WebElement, q: Question) -> None:
    listbox = item.find_elements(By.CSS_SELECTOR, br.SEL_LISTBOX)[0]
    br.click_js(driver, listbox)
    try:
        WebDriverWait(driver, 5).until(lambda d: any(o.is_displayed() for o in d.find_elements(By.CSS_SELECTOR, br.SEL_OPTION)))
    except Exception:  # noqa: BLE001 — không mở được → UNKNOWN
        q.type = QuestionType.UNKNOWN
        return
    opts = [o for o in item.find_elements(By.CSS_SELECTOR, br.SEL_OPTION) if o.is_displayed()]
    if not opts:
        opts = [o for o in driver.find_elements(By.CSS_SELECTOR, br.SEL_OPTION) if o.is_displayed()]
    values = [br.option_label(o) for o in opts if not br.is_other(o)]
    values = [v for v in values if v and v.lower() not in br.PLACEHOLDER_LABELS]
    br.close_dropdown(driver)
    if values:
        q.type, q.options = QuestionType.DROPDOWN, values
    else:
        q.type = QuestionType.UNKNOWN


def parse_item(driver: WebDriver, item: WebElement, qid: str) -> Question | None:
    """Phân tích MỘT listitem thành Question. None = không phải câu hỏi (trang trí)."""
    heads = item.find_elements(By.CSS_SELECTOR, br.SEL_HEADING)
    if heads and heads[0].get_attribute("aria-level") == "2":
        return None
    title = br.item_title(item)
    required = br.item_required(item)
    interactive = any(item.find_elements(By.CSS_SELECTOR, s) for s in (
        br.SEL_TEXTAREA, br.SEL_TEXT, br.SEL_LISTBOX, br.SEL_RADIO, br.SEL_CHECKBOX, '[role="button"]',
    ))
    if not title and not interactive:
        return None
    q = Question(id=qid, title=title or "(không đọc được tiêu đề)", type=QuestionType.UNKNOWN, required=required)

    # Loại không nằm trong phạm vi hỗ trợ → UNKNOWN, không đoán.
    if item.find_elements(By.CSS_SELECTOR, 'input[type="date"], input[type="time"], input[type="file"]'):
        return q
    if item.find_elements(By.CSS_SELECTOR, br.SEL_LISTBOX):
        _parse_dropdown(driver, item, q)
        return q

    groups = item.find_elements(By.CSS_SELECTOR, br.SEL_RADIOGROUP)
    if len(groups) > 1:  # lưới trắc nghiệm: mỗi hàng một radiogroup
        rows = [(g.get_attribute("aria-label") or "").strip() for g in groups]
        cols = [br.option_label(r) for r in groups[0].find_elements(By.CSS_SELECTOR, br.SEL_RADIO) if not br.is_other(r)]
        sizes = {len(g.find_elements(By.CSS_SELECTOR, br.SEL_RADIO)) for g in groups}
        if all(rows) and len(set(rows)) == len(rows) and cols and len(sizes) == 1:
            q.type, q.rows, q.columns = QuestionType.MULTIPLE_CHOICE_GRID, rows, cols
        return q
    if len(groups) == 1:
        radios = [r for r in groups[0].find_elements(By.CSS_SELECTOR, br.SEL_RADIO) if not br.is_other(r)]
        vals = [br.option_label(r) for r in radios]
        vals = [v for v in vals if v]
        if not vals:
            return q
        # Heuristic thang điểm: dải số nguyên liên tục ≥3 giá trị (xem README).
        try:
            nums = [int(v) for v in vals]
        except ValueError:
            nums = []
        if len(nums) >= 3 and nums == list(range(nums[0], nums[0] + len(nums))):
            q.type, q.scale_min, q.scale_max = QuestionType.LINEAR_SCALE, nums[0], nums[-1]
        else:
            q.type, q.options = QuestionType.MULTIPLE_CHOICE, vals
        return q

    cbs = [c for c in item.find_elements(By.CSS_SELECTOR, br.SEL_CHECKBOX) if not br.is_other(c)]
    if cbs:
        lists = item.find_elements(By.CSS_SELECTOR, '[role="list"]')
        if len(lists) > 1:  # lưới checkbox: mỗi hàng một list
            rows = [(l.get_attribute("aria-label") or "").strip() for l in lists]
            cols = [br.option_label(c) for c in lists[0].find_elements(By.CSS_SELECTOR, br.SEL_CHECKBOX) if not br.is_other(c)]
            if all(rows) and len(set(rows)) == len(rows) and cols:
                q.type, q.rows, q.columns = QuestionType.CHECKBOX_GRID, rows, cols
            return q
        opts = [br.option_label(c) for c in cbs]
        opts = [o for o in opts if o]
        if opts and len(set(opts)) == len(opts):
            q.type, q.options = QuestionType.CHECKBOXES, opts
        # nhãn trùng lặp → nghi lưới không đọc được hàng → giữ UNKNOWN
        return q
    if item.find_elements(By.CSS_SELECTOR, br.SEL_TEXTAREA):
        q.type = QuestionType.PARAGRAPH
        return q
    if item.find_elements(By.CSS_SELECTOR, br.SEL_TEXT):
        q.type = QuestionType.SHORT_ANSWER
        return q
    return q  # UNKNOWN (ví dụ: nút tải tệp)


def inspect_form(url: str, settings: Settings) -> FormSchema:
    """Mở form headless, nhận diện câu hỏi qua mọi trang, lưu questions.json."""
    url = validate_form_url(url)
    with br.chrome_driver(settings) as driver:
        state = br.open_form(driver, url, settings.page_load_timeout)
        if state["captcha"]:
            raise InspectionError("Phát hiện CAPTCHA — dừng lại. Bot KHÔNG vượt CAPTCHA.")
        if state["login_required"]:
            raise InspectionError("Form yêu cầu đăng nhập — bot không tự xác thực. Hãy dùng form công khai của bạn.")
        if state["closed"]:
            raise InspectionError("Form đã đóng/không còn nhận câu trả lời.")
        if not state["items_present"] and not state["has_next"]:
            raise InspectionError("Không tìm thấy câu hỏi nào — kiểm tra URL hoặc quyền truy cập form.")

        title = br.form_title(driver)
        questions: list[Question] = []
        idx = 1
        for page in br.iter_pages(driver, settings.page_load_timeout, fill_required=True):
            logger.info("Đang phân tích trang %d", page)
            for item in br.displayed_items(driver):
                q = parse_item(driver, item, f"q{idx}")
                if q is not None:
                    if q.type is QuestionType.UNKNOWN:
                        logger.warning("UNKNOWN: %s", q.title)
                    questions.append(q)
                    idx += 1
            time.sleep(0.2)
        if not questions:
            raise InspectionError("Không nhận diện được câu hỏi nào trên form.")

    schema = FormSchema(form_url=url, form_title=title, source="INSPECTOR", inspected_at=now_iso(), questions=questions)
    if settings.questions_path.exists():
        shutil.copyfile(settings.questions_path, settings.questions_path.with_name("questions.backup.json"))
    schema.save(settings.questions_path)
    return schema