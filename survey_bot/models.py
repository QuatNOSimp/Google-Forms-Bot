"""Mô hình dữ liệu: Question, FormSchema, IO cho questions.json / responses.json."""
from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from pathlib import Path
from typing import Any

from .errors import BotError

logger = logging.getLogger(__name__)

Answer = str | int | list[str] | dict[str, Any] | None


class QuestionType(str, Enum):
    """Các loại câu hỏi Google Forms được hỗ trợ."""

    MULTIPLE_CHOICE = "MULTIPLE_CHOICE"
    CHECKBOXES = "CHECKBOXES"
    SHORT_ANSWER = "SHORT_ANSWER"
    PARAGRAPH = "PARAGRAPH"
    LINEAR_SCALE = "LINEAR_SCALE"
    MULTIPLE_CHOICE_GRID = "MULTIPLE_CHOICE_GRID"
    CHECKBOX_GRID = "CHECKBOX_GRID"
    DROPDOWN = "DROPDOWN"
    UNKNOWN = "UNKNOWN"


@dataclass
class Question:
    """Một câu hỏi đã nhận diện (hoặc UNKNOWN nếu không chắc chắn)."""

    id: str
    title: str
    type: QuestionType
    required: bool = False
    options: list[str] = field(default_factory=list)
    rows: list[str] = field(default_factory=list)
    columns: list[str] = field(default_factory=list)
    scale_min: int | None = None
    scale_max: int | None = None
    scale_min_label: str = ""
    scale_max_label: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id, "title": self.title, "type": self.type.value,
            "required": self.required, "options": self.options,
            "rows": self.rows, "columns": self.columns,
            "scale_min": self.scale_min, "scale_max": self.scale_max,
            "scale_min_label": self.scale_min_label, "scale_max_label": self.scale_max_label,
        }

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "Question":
        try:
            qtype = QuestionType(str(d.get("type", "UNKNOWN")).upper())
        except ValueError:
            qtype = QuestionType.UNKNOWN
        return cls(
            id=str(d.get("id", "")), title=str(d.get("title", "")), type=qtype,
            required=bool(d.get("required", False)),
            options=[str(o) for o in (d.get("options") or [])],
            rows=[str(r) for r in (d.get("rows") or [])],
            columns=[str(c) for c in (d.get("columns") or [])],
            scale_min=d.get("scale_min"), scale_max=d.get("scale_max"),
            scale_min_label=str(d.get("scale_min_label", "")),
            scale_max_label=str(d.get("scale_max_label", "")),
        )


@dataclass
class FormSchema:
    """Cấu trúc biểu mẫu — nội dung questions.json."""

    form_url: str
    form_title: str
    source: str  # INSPECTOR | SAMPLE | MANUAL
    inspected_at: str
    questions: list[Question]

    def to_dict(self) -> dict[str, Any]:
        return {
            "form_url": self.form_url, "form_title": self.form_title,
            "source": self.source, "inspected_at": self.inspected_at,
            "questions": [q.to_dict() for q in self.questions],
        }

    def save(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(self.to_dict(), ensure_ascii=False, indent=2), encoding="utf-8")
        logger.info("Đã lưu schema %d câu hỏi vào %s", len(self.questions), path)

    @classmethod
    def load(cls, path: Path) -> "FormSchema":
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except FileNotFoundError as e:
            raise BotError(
                f"Không tìm thấy {path}. Chạy menu [1] để kiểm tra form, "
                "hoặc copy data/questions.sample.json thành data/questions.json."
            ) from e
        except json.JSONDecodeError as e:
            raise BotError(f"File {path} không phải JSON hợp lệ: {e}") from e

        questions = [Question.from_dict(d) for d in raw.get("questions", [])]
        for i, q in enumerate(questions, start=1):
            if not q.id:
                q.id = f"q{i}"
        if not questions:
            raise BotError(f"{path} không chứa câu hỏi nào.")
        return cls(
            form_url=str(raw.get("form_url", "")), form_title=str(raw.get("form_title", "")),
            source=str(raw.get("source", "MANUAL")), inspected_at=str(raw.get("inspected_at", "")),
            questions=questions,
        )


def now_iso() -> str:
    """Timestamp UTC ISO-8601."""
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def canonical_answers(answers: dict[str, Answer]) -> str:
    """Chuỗi chuẩn hóa để so sánh trùng lặp toàn bộ hồ sơ."""
    return json.dumps(answers, ensure_ascii=False, sort_keys=True, default=str)


def save_responses(path: Path, meta: dict[str, Any], records: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"meta": meta, "records": records}, ensure_ascii=False, indent=2), encoding="utf-8")
    logger.info("Đã lưu %d hồ sơ vào %s", len(records), path)


def load_responses(path: Path) -> dict[str, Any]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError as e:
        raise BotError(f"Không tìm thấy {path}. Chạy menu [2] để sinh dữ liệu trước.") from e
    except json.JSONDecodeError as e:
        raise BotError(f"File {path} hỏng: {e}") from e
    if not isinstance(data, dict) or "meta" not in data or "records" not in data:
        raise BotError(f"{path} sai cấu trúc (cần 'meta' và 'records'). Chạy lại menu [2].")
    return data