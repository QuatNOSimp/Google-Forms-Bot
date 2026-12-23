"""Nạp cấu hình từ .env và định nghĩa hằng số toàn cục."""
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
RECORD_COUNT = 100
DATA_TYPE_LABEL = "SYNTHETIC"
META_COLUMNS = ["Response_ID", "Run_ID", "Data_Type", "Generated_At"]


@dataclass(frozen=True)
class Settings:
    """Cấu hình bất biến cho một phiên chạy."""

    form_url: str
    spreadsheet_id: str
    sheet_name: str
    credentials_path: Path
    questions_path: Path
    responses_path: Path
    sample_questions_path: Path
    output_dir: Path
    logs_dir: Path
    headless: bool
    page_load_timeout: int
    random_seed: int | None


def _resolve(value: str) -> Path:
    """Chuyển đường dẫn .env thành Path tuyệt đối (tương đối so với gốc dự án)."""
    p = Path(value)
    return p if p.is_absolute() else BASE_DIR / p


def load_settings() -> Settings:
    """Đọc .env, tạo thư mục output/logs. Không crash khi thiếu cấu hình."""
    load_dotenv(BASE_DIR / ".env")

    try:
        seed_raw = os.getenv("RANDOM_SEED", "").strip()
        seed: int | None = int(seed_raw) if seed_raw else None
    except ValueError:
        seed = None

    try:
        timeout = int(os.getenv("PAGE_LOAD_TIMEOUT", "45"))
    except ValueError:
        timeout = 45

    headless = os.getenv("CHROME_HEADLESS", "true").strip().lower() not in {"0", "false", "no"}

    settings = Settings(
        form_url=os.getenv("FORM_URL", "").strip(),
        spreadsheet_id=os.getenv("SPREADSHEET_ID", "").strip(),
        sheet_name=os.getenv("SHEET_NAME", "Synthetic Responses").strip() or "Synthetic Responses",
        credentials_path=_resolve(os.getenv("GOOGLE_APPLICATION_CREDENTIALS", "credentials/service_account.json")),
        questions_path=_resolve(os.getenv("QUESTIONS_PATH", "data/questions.json")),
        responses_path=_resolve(os.getenv("RESPONSES_PATH", "data/responses.json")),
        sample_questions_path=BASE_DIR / "data" / "questions.sample.json",
        output_dir=_resolve(os.getenv("OUTPUT_DIR", "output")),
        logs_dir=BASE_DIR / "logs",
        headless=headless,
        page_load_timeout=max(10, timeout),
        random_seed=seed,
    )
    settings.output_dir.mkdir(parents=True, exist_ok=True)
    settings.logs_dir.mkdir(parents=True, exist_ok=True)
    return settings