"""Chrome headless (Selenium Manager) + tiện ích DOM dùng chung cho Forms.

Không vượt CAPTCHA, không đăng nhập, không bấm Gửi ở đây. Mọi thao tác điền
chỉ phục vụ chuyển trang/kiểm thử giao diện, dùng nhãn SYNTHETIC_TEST.
"""
from __future__ import annotations

import logging
import os
import time
import unicodedata
from contextlib import contextmanager
from typing import Iterator

from selenium import webdriver
from selenium.common.exceptions import TimeoutException, WebDriverException
from selenium.webdriver.chrome.options import Options
from selenium.webdriver.chrome.service import Service as ChromeService
from selenium.webdriver.common.by import By
from selenium.webdriver.common.keys import Keys
from selenium.webdriver.remote.webdriver import WebDriver
from selenium.webdriver.remote.webelement import WebElement
from selenium.webdriver.support import expected_conditions as EC
from selenium.webdriver.support.ui import WebDriverWait

from .config import Settings
from .errors import BrowserError

logger = logging.getLogger(__name__)

SEL_ITEM = 'div[role="listitem"]'
SEL_HEADING = 'div[role="heading"]'
SEL_RADIOGROUP = '[role="radiogroup"]'
SEL_RADIO = '[role="radio"]'
SEL_CHECKBOX = '[role="checkbox"]'
SEL_LISTBOX = '[role="listbox"]'
SEL_OPTION = '[role="option"]'
SEL_TEXT = 'input[type="text"]'
SEL_TEXTAREA = "textarea"
SEL_REQUIRED = (
    '.freebirdFormviewerViewItemsItemRequiredAsterisk, '
    'span[aria-label*="bắt buộc" i], span[aria-label*="required" i]'
)
NEXT_LABELS = {"tiếp", "next", "tiếp tục", "continue"}
SUBMIT_LABELS = {"gửi", "submit", "send"}
CLOSED_MARKERS = ["không còn chấp nhận câu trả lời", "no longer accepting responses", "biểu mẫu đã đóng", "form is closed"]
LOGIN_MARKERS = ["cần đăng nhập", "phải đăng nhập", "you need to sign in", "sign in to continue"]
CAPTCHA_MARKERS = ["không phải là người máy", "not a robot", "unusual traffic", "captcha"]
CONFIRM_MARKERS = ["câu trả lời của bạn đã được ghi lại", "your response has been recorded", "cảm ơn", "thank you"]
PLACEHOLDER_LABELS = {"chọn", "choose", "select"}
FILL_TEXT = "SYNTHETIC_TEST"


@contextmanager
def chrome_driver(settings: Settings) -> Iterator[WebDriver]:
    """Khởi động Chrome headless qua Selenium Manager, luôn quit() khi xong."""
    opts = Options()
    if settings.headless:
        opts.add_argument("--headless=new")
    for arg in ("--window-size=1440,2200", "--disable-gpu", "--no-sandbox",
                "--disable-dev-shm-usage", "--lang=vi", "--disable-extensions", "--log-level=3"):
        opts.add_argument(arg)
    try:
        service = ChromeService(log_output=os.devnull)
        driver = webdriver.Chrome(options=opts, service=service)
    except WebDriverException as e:
        raise BrowserError(
            "Không khởi động được Chrome. Hãy cài/cập nhật Google Chrome; "
            "Selenium Manager sẽ tự tải ChromeDriver (cần mạng ở lần đầu). "
            f"Chi tiết: {e.msg if hasattr(e, 'msg') else e}"
        ) from e
    driver.set_page_load_timeout(settings.page_load_timeout)
    logger.info("Đã khởi động Chrome (headless=%s)", settings.headless)
    try:
        yield driver
    finally:
        try:
            driver.quit()
        except Exception:  # noqa: BLE001 — dọn dẹp best-effort
            pass


def body_text(driver: WebDriver) -> str:
    return driver.find_element(By.TAG_NAME, "body").text.lower()


def open_form(driver: WebDriver, url: str, timeout: int) -> dict:
    """Mở form và phân loại trạng thái truy cập (không vượt rào cản nào)."""
    logger.info("Mở form: %s", url)
    try:
        driver.get(url)
    except TimeoutException as e:
        raise BrowserError(f"Trang tải quá {timeout}s — kiểm tra mạng hoặc tăng PAGE_LOAD_TIMEOUT.") from e
    WebDriverWait(driver, timeout).until(lambda d: d.execute_script("return document.readyState") == "complete")
    try:
        WebDriverWait(driver, min(timeout, 20)).until(EC.presence_of_element_located((By.CSS_SELECTOR, SEL_ITEM)))
        items_present = True
    except TimeoutException:
        items_present = False

    text = body_text(driver)
    current = driver.current_url
    has_next = find_button(driver, NEXT_LABELS) is not None
    captcha = any(m in text for m in CAPTCHA_MARKERS) or bool(
        driver.find_elements(By.CSS_SELECTOR, 'iframe[src*="recaptcha"]')
    )
    return {
        "final_url": current,
        "page_title": driver.title,
        "items_present": items_present,
        "has_next": has_next,
        "closed": any(m in text for m in CLOSED_MARKERS),
        "login_required": "accounts.google.com" in current or any(m in text for m in LOGIN_MARKERS),
        "captcha": captcha,
    }


def form_title(driver: WebDriver) -> str:
    heads = driver.find_elements(By.CSS_SELECTOR, 'div[role="heading"][aria-level="1"]')
    return heads[0].text.strip() if heads else driver.title


def displayed_items(driver: WebDriver) -> list[WebElement]:
    items = [el for el in driver.find_elements(By.CSS_SELECTOR, SEL_ITEM) if el.is_displayed()]
    return [
        item for item in items
        if not item.find_elements(By.XPATH, "ancestor::*[@role='listitem']")
    ]


def item_title(item: WebElement) -> str:
    heads = item.find_elements(By.CSS_SELECTOR, SEL_HEADING)
    if not heads:
        return ""
    return heads[0].text.strip().rstrip("*").strip()


def item_required(item: WebElement) -> bool:
    if item.find_elements(By.CSS_SELECTOR, SEL_REQUIRED):
        return True
    heads = item.find_elements(By.CSS_SELECTOR, SEL_HEADING)
    return bool(heads and heads[0].text.strip().endswith("*"))


def option_label(el: WebElement) -> str:
    """Giá trị đáp án: ưu tiên data-value (giá trị Forms thực sự nhận)."""
    dv = el.get_attribute("data-value")
    if dv and dv != "__other_option__":
        return dv.strip()
    aria = el.get_attribute("aria-label")
    if aria:
        return aria.strip()
    return el.text.strip()


def is_other(el: WebElement) -> bool:
    return (el.get_attribute("data-value") or "") == "__other_option__"


def click_js(driver: WebDriver, el: WebElement) -> None:
    driver.execute_script("arguments[0].click();", el)


def close_dropdown(driver: WebDriver) -> None:
    driver.find_element(By.TAG_NAME, "body").send_keys(Keys.ESCAPE)


def find_button(driver: WebDriver, labels: set[str]) -> WebElement | None:
    normalized_labels = {
        unicodedata.normalize("NFC", label).strip().lower()
        for label in labels
    }
    for el in driver.find_elements(By.CSS_SELECTOR, 'div[role="button"]'):
        if not el.is_displayed():
            continue
        text = unicodedata.normalize("NFC", el.text or "").strip().lower()
        aria = unicodedata.normalize(
            "NFC", el.get_attribute("aria-label") or ""
        ).strip().lower()
        if text in normalized_labels or aria in normalized_labels:
            return el
    return None


def fill_item_minimally(driver: WebDriver, item: WebElement, text: str = FILL_TEXT) -> None:
    """Điền tối thiểu MỘT item (chỉ để chuyển trang/kiểm thử, không gửi)."""
    for sel in (SEL_TEXTAREA, SEL_TEXT):
        els = [e for e in item.find_elements(By.CSS_SELECTOR, sel) if e.is_displayed() and e.is_enabled()]
        if els:
            els[0].clear()
            els[0].send_keys(text)
            return
    listboxes = item.find_elements(By.CSS_SELECTOR, SEL_LISTBOX)
    if listboxes:
        click_js(driver, listboxes[0])
        time.sleep(0.3)
        opts = [o for o in item.find_elements(By.CSS_SELECTOR, SEL_OPTION) if o.is_displayed()]
        if not opts:
            opts = [o for o in driver.find_elements(By.CSS_SELECTOR, SEL_OPTION) if o.is_displayed()]
        for o in opts:
            if not is_other(o) and option_label(o).lower() not in PLACEHOLDER_LABELS and option_label(o):
                click_js(driver, o)
                return
        close_dropdown(driver)
        return
    groups = item.find_elements(By.CSS_SELECTOR, SEL_RADIOGROUP)
    if groups:
        for g in groups:  # phủ cả lưới nhiều hàng
            radios = [r for r in g.find_elements(By.CSS_SELECTOR, SEL_RADIO) if not is_other(r) and r.is_enabled()]
            if radios:
                click_js(driver, radios[0])
        return
    cbs = [c for c in item.find_elements(By.CSS_SELECTOR, SEL_CHECKBOX) if not is_other(c) and c.is_enabled()]
    if cbs:
        click_js(driver, cbs[0])


def fill_required_items(driver: WebDriver) -> None:
    """Điền mọi câu hỏi BẮT BUỘC trên trang hiện tại bằng nhãn SYNTHETIC_TEST."""
    for item in displayed_items(driver):
        if item_required(item):
            fill_item_minimally(driver, item)


def iter_pages(driver: WebDriver, timeout: int, fill_required: bool = False, max_pages: int = 10):
    """Duyệt từng trang form. Yield số trang; tự bấm Tiếp (không bao giờ bấm Gửi)."""
    page = 1
    while True:
        yield page
        next_btn = find_button(driver, NEXT_LABELS)
        submit_btn = find_button(driver, SUBMIT_LABELS)
        if not next_btn or (submit_btn and not next_btn):
            return
        if submit_btn:
            return
        if page >= max_pages:
            logger.warning("Đạt giới hạn %d trang — dừng duyệt.", max_pages)
            return
        if fill_required:
            fill_required_items(driver)
        items = displayed_items(driver)
        old_first = items[0] if items else None
        click_js(driver, next_btn)
        try:
            if old_first is not None:
                WebDriverWait(driver, timeout).until(EC.staleness_of(old_first))
            WebDriverWait(driver, timeout).until(EC.presence_of_element_located((By.CSS_SELECTOR, SEL_ITEM)))
        except TimeoutException as e:
            raise BrowserError(
                "Không chuyển được sang trang tiếp theo (có thể còn câu hỏi bắt buộc "
                "chưa điền được, hoặc form yêu cầu đăng nhập)."
            ) from e
        page += 1