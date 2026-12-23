"""MODULE 2 — SYNTHETIC DATA GENERATOR: sinh đúng 100 hồ sơ gắn nhãn SYNTHETIC.

- Chỉ chọn đáp án trong danh sách hợp lệ; thang điểm đúng giới hạn.
- Văn bản tiếng Việt tự nhiên theo ngữ cảnh câu hỏi (Faker vi_VN + template).
- Câu hỏi xin danh tính (tên/email/SĐT/địa chỉ) → placeholder mô phỏng rõ ràng.
- Không hồ sơ nào trùng toàn bộ; seed cho phép tái tạo.
"""
from __future__ import annotations

import logging
import random
import uuid
from datetime import datetime

from faker import Faker

from .config import DATA_TYPE_LABEL, RECORD_COUNT, Settings
from .errors import GenerationError
from .models import Answer, FormSchema, Question, QuestionType, canonical_answers, now_iso, save_responses

logger = logging.getLogger(__name__)

SUBJECTS = ["Em", "Mình", "Bản thân mình", "Nhóm học tập của mình"]
ACTIVITIES = ["ôn bài cũ", "làm bài tập", "đọc tài liệu", "xem video bài giảng",
              "luyện đề", "ghi chú bằng sơ đồ tư duy", "trao đổi bài với bạn bè", "học từ vựng tiếng Anh"]
TOOLS = ["ứng dụng ghi chú", "video bài giảng", "sách tham khảo", "bài giảng trên lớp", "thẻ ghi nhớ (flashcard)"]
FREQS = ["mỗi ngày", "vào buổi tối", "vào cuối tuần", "trước mỗi bài kiểm tra", "vào sáng sớm"]

GOAL_TEMPLATES = [
    "Mục tiêu của {subj} là {act} khoảng {dur} {freq}.",
    "{subj} dự định {act} đều đặn hơn trong học kỳ này.",
    "Kế hoạch sắp tới của {subj} là {act} kết hợp với {tool}.",
    "{subj} muốn cải thiện điểm số bằng cách {act} {freq}.",
    "Trong tháng tới, {subj} sẽ dành {dur} mỗi ngày để {act}.",
]
OPINION_TEMPLATES = [
    "{subj} thấy {act} giúp tiếp thu bài tốt hơn hẳn.",
    "Theo {subj}, kết hợp {tool} với việc {act} khá hiệu quả.",
    "{subj} thường {act} khoảng {dur} {freq} và thấy tiến bộ rõ.",
    "Điều quan trọng nhất với {subj} là duy trì thói quen {act} đều đặn.",
    "{subj} nghĩ nên {act} thay vì chỉ đọc lại lý thuyết.",
    "Nhờ {tool}, việc {act} của {subj} nhẹ nhàng hơn nhiều.",
]
GENERIC_TEMPLATES = [
    "{subj} đánh giá trải nghiệm học tập hiện tại ở mức tích cực.",
    "{subj} sẽ tiếp tục {act} {freq} để giữ nhịp độ.",
    "{subj} dành khoảng {dur} cho việc {act} và thấy phù hợp.",
    "Nhìn chung, {subj} hài lòng với cách {act} của mình.",
    "{subj} muốn thử thêm {tool} để việc học bớt nhàm chán.",
]

EMAIL_KEYS = ["email", "e-mail", "thư điện tử"]
PHONE_KEYS = ["số điện thoại", "phone number", "sđt", "số đt"]
NAME_KEYS = ["họ tên", "họ và tên", "tên của bạn", "tên bạn", "full name", "your name"]
ID_KEYS = ["cccd", "cmnd", "căn cước", "số nhà", "địa chỉ liên hệ"]


def _identity_kind(title: str) -> str | None:
    """Phát hiện câu hỏi xin danh tính → không bao giờ sinh dữ liệu giống người thật."""
    t = title.lower()
    if any(k in t for k in EMAIL_KEYS):
        return "email"
    if any(k in t for k in PHONE_KEYS):
        return "phone"
    if any(k in t for k in NAME_KEYS):
        return "name"
    if any(k in t for k in ID_KEYS):
        return "address"
    return None


def _identity_placeholder(kind: str, i: int) -> str:
    return {
        "email": f"synthetic.{i + 1:03d}@example.invalid",  # .invalid: TLD dành riêng, không tồn tại
        "phone": "0000000000",
        "name": f"Người mô phỏng {i + 1:03d}",
        "address": "Địa chỉ mô phỏng (SYNTHETIC)",
    }[kind]


def _intent(title: str) -> list[str]:
    t = title.lower()
    if any(k in t for k in ("mục tiêu", "kế hoạch", "dự định")):
        return GOAL_TEMPLATES
    if any(k in t for k in ("chia sẻ", "kinh nghiệm", "cách", "phương pháp", "ý kiến",
                            "nhận xét", "đóng góp", "góp ý", "cảm nhận", "mong muốn", "đề xuất")):
        return OPINION_TEMPLATES
    return GENERIC_TEMPLATES


def _fill_template(template: str, rng: random.Random, fk: Faker) -> str:
    return template.format(
        subj=rng.choice(SUBJECTS), act=rng.choice(ACTIVITIES), tool=rng.choice(TOOLS),
        freq=rng.choice(FREQS), dur=f"{fk.random_int(10, 120)} phút",
    )


def _short_text(title: str, rng: random.Random, fk: Faker) -> str:
    return _fill_template(rng.choice(_intent(title)), rng, fk)


def _paragraph(title: str, rng: random.Random, fk: Faker) -> str:
    pool = _intent(title)
    chosen = rng.sample(pool, k=rng.randint(2, min(4, len(pool))))
    return " ".join(_fill_template(t, rng, fk) for t in chosen)


def _ensure_generatable(schema: FormSchema) -> None:
    """Chặn sớm các cấu trúc thiếu dữ kiện — báo lỗi cụ thể từng câu."""
    problems: list[str] = []
    for q in schema.questions:
        if q.type in (QuestionType.MULTIPLE_CHOICE, QuestionType.DROPDOWN, QuestionType.CHECKBOXES) and not q.options:
            problems.append(f"{q.id} ({q.title}): thiếu 'options' trong questions.json")
        if q.type in (QuestionType.MULTIPLE_CHOICE_GRID, QuestionType.CHECKBOX_GRID) and (not q.rows or not q.columns):
            problems.append(f"{q.id} ({q.title}): thiếu 'rows'/'columns'")
        if q.type is QuestionType.LINEAR_SCALE and (
            not isinstance(q.scale_min, int) or not isinstance(q.scale_max, int) or q.scale_min > q.scale_max
        ):
            problems.append(f"{q.id} ({q.title}): 'scale_min'/'scale_max' không hợp lệ")
        if q.type is QuestionType.UNKNOWN and q.required:
            problems.append(f"{q.id} ({q.title}): UNKNOWN và bắt buộc — hãy sửa type trong questions.json")
    if problems:
        raise GenerationError("Không thể sinh dữ liệu:\n- " + "\n- ".join(problems))


def _answer(q: Question, i: int, rng: random.Random, fk: Faker) -> Answer:
    if q.type is QuestionType.UNKNOWN:
        return None  # chỉ câu tùy chọn UNKNOWN mới tới đây
    if not q.required and rng.random() < 0.15:
        return None  # mô phỏng người bỏ qua câu tùy chọn
    match q.type:
        case QuestionType.MULTIPLE_CHOICE | QuestionType.DROPDOWN:
            return rng.choice(q.options)
        case QuestionType.CHECKBOXES:
            return rng.sample(q.options, k=rng.randint(1, len(q.options)))
        case QuestionType.SHORT_ANSWER:
            kind = _identity_kind(q.title)
            return _identity_placeholder(kind, i) if kind else _short_text(q.title, rng, fk)
        case QuestionType.PARAGRAPH:
            kind = _identity_kind(q.title)
            return f"[SYNTHETIC] Đoạn văn mô phỏng #{i + 1:03d}." if kind else _paragraph(q.title, rng, fk)
        case QuestionType.LINEAR_SCALE:
            return rng.randint(q.scale_min, q.scale_max)
        case QuestionType.MULTIPLE_CHOICE_GRID:
            return {row: rng.choice(q.columns) for row in q.rows}
        case QuestionType.CHECKBOX_GRID:
            return {row: rng.sample(q.columns, k=rng.randint(1, len(q.columns))) for row in q.rows}
    return None


def generate(schema: FormSchema, settings: Settings, seed: int | None = None) -> dict:
    """Sinh 100 hồ sơ duy nhất, lưu responses.json, trả về meta của lần chạy."""
    _ensure_generatable(schema)
    if seed is None:
        seed = settings.random_seed if settings.random_seed is not None else random.SystemRandom().randint(0, 2**31 - 1)
    rng = random.Random(seed)
    fk = Faker("vi_VN")
    fk.seed_instance(seed)

    run_id = f"RUN-{datetime.now():%Y%m%d-%H%M%S}-{uuid.uuid4().hex[:6]}"
    seen: set[str] = set()
    records: list[dict] = []
    for i in range(RECORD_COUNT):
        for _attempt in range(60):
            answers = {q.id: _answer(q, i, rng, fk) for q in schema.questions}
            key = canonical_answers(answers)
            if key not in seen:
                break
        else:
            raise GenerationError(
                f"Không thể tạo {RECORD_COUNT} hồ sơ khác nhau ở hồ sơ thứ {i + 1}. "
                "Form có quá ít câu hỏi/tổ hợp đáp án — hãy thêm câu hỏi rồi chạy lại."
            )
        seen.add(key)
        records.append({
            "Response_ID": f"SYN-{run_id}-{i + 1:04d}",
            "Run_ID": run_id,
            "Data_Type": DATA_TYPE_LABEL,
            "Generated_At": now_iso(),
            "answers": answers,
        })

    meta = {
        "run_id": run_id, "generated_at": now_iso(), "seed": seed,
        "record_count": len(records), "data_type": DATA_TYPE_LABEL,
        "form_url": schema.form_url, "form_title": schema.form_title, "schema_source": schema.source,
    }
    save_responses(settings.responses_path, meta, records)
    logger.info("Sinh xong %d hồ sơ | run=%s seed=%s", len(records), run_id, seed)
    return meta