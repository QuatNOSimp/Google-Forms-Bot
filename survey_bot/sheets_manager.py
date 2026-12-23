"""MODULE 4 — GOOGLE SHEETS MANAGER (API v4, Service Account).

- Ghi 100 hồ sơ vào sheet 'Synthetic Responses', mỗi hàng một hồ sơ.
- Cột meta: Response_ID, Run_ID, Data_Type=SYNTHETIC, Generated_At.
- Không ghi đè khi chưa xác nhận; cập nhật theo Run_ID; kiểm tra số hàng sau ghi.
- KHÔNG gọi API phân quyền → không bao giờ chia sẻ công khai bảng tính.
- valueInputOption=RAW để chống chèn công thức từ dữ liệu văn bản.
"""
from __future__ import annotations

import json
import logging
from typing import Any, Callable

from google.oauth2 import service_account
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError

from . import validator
from .config import META_COLUMNS, Settings
from .errors import BotError, SheetsError
from .models import FormSchema, load_responses, now_iso

logger = logging.getLogger(__name__)
SCOPES = ["https://www.googleapis.com/auth/spreadsheets"]
ConfirmFn = Callable[[str], bool]


def _sa_email(settings: Settings) -> str:
    try:
        return json.loads(settings.credentials_path.read_text(encoding="utf-8")).get("client_email", "")
    except Exception:  # noqa: BLE001
        return ""


def _service(settings: Settings):
    if not settings.spreadsheet_id:
        raise SheetsError("Thiếu SPREADSHEET_ID trong .env — xem README mục 4.")
    if not settings.credentials_path.is_file():
        raise SheetsError(
            f"Không tìm thấy file Service Account tại {settings.credentials_path}. "
            "Tạo key JSON và đặt vào credentials/ (README mục 4)."
        )
    try:
        creds = service_account.Credentials.from_service_account_file(str(settings.credentials_path), scopes=SCOPES)
        return build("sheets", "v4", credentials=creds, cache_discovery=False)
    except (ValueError, KeyError) as e:
        raise SheetsError(f"File Service Account không hợp lệ: {e}") from e


def _quote(sheet_name: str) -> str:
    return "'" + sheet_name.replace("'", "''") + "'"


def _headers(schema: FormSchema) -> list[str]:
    """Mỗi câu hỏi một cột; tiêu đề trùng nhau thì thêm hậu tố id."""
    cols, seen = [], set()
    for q in schema.questions:
        title = q.title if q.title not in seen else f"{q.title} ({q.id})"
        seen.add(q.title)
        cols.append(title)
    return META_COLUMNS + cols


def _cell(val: Any) -> Any:
    if val is None:
        return ""
    if isinstance(val, list):
        return "; ".join(str(v) for v in val)
    if isinstance(val, dict):
        return json.dumps(val, ensure_ascii=False, sort_keys=True)
    return val


def _http_message(e: HttpError, sa_email: str) -> str:
    status = getattr(e.resp, "status", None)
    if status == 403:
        return (f"403 PERMISSION_DENIED — hãy chia sẻ spreadsheet với Service Account "
                f"({sa_email or 'xem client_email trong file JSON'}) quyền Editor, "
                "và kiểm tra đã bật Google Sheets API trong project.")
    if status == 404:
        return "404 NOT_FOUND — SPREADSHEET_ID sai. Lấy ID nằm giữa '/d/' và '/edit' trong URL."
    return f"Lỗi Google API ({status}): {e}"


def _write_report(settings: Settings, payload: dict) -> None:
    (settings.output_dir / "sheets_export.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


def _do_export(settings: Settings, confirm: ConfirmFn | None) -> dict:
    # Chốt chặn 1: dữ liệu phải hợp lệ trước khi xuất.
    vr = validator.validate_files(settings)
    if not vr["passed"]:
        raise SheetsError("Dữ liệu KHÔNG hợp lệ — từ chối xuất. Xem output/validation_report.json (menu [3]).")

    schema = FormSchema.load(settings.questions_path)
    data = load_responses(settings.responses_path)
    meta, records = data["meta"], data["records"]
    run_id = meta["run_id"]
    service = _service(settings)
    sid, name = settings.spreadsheet_id, settings.sheet_name
    quoted = _quote(name)

    ss = service.spreadsheets().get(spreadsheetId=sid, fields="sheets.properties").execute()
    titles = [s["properties"]["title"] for s in ss.get("sheets", [])]
    if name not in titles:
        if not (confirm and confirm(f"Sheet '{name}' chưa tồn tại. Tạo mới?")):
            raise SheetsError("Người dùng chưa xác nhận tạo sheet — hủy xuất.")
        service.spreadsheets().batchUpdate(
            spreadsheetId=sid, body={"requests": [{"addSheet": {"properties": {"title": name}}}]}
        ).execute()
        logger.info("Đã tạo sheet '%s'", name)

    existing = service.spreadsheets().values().get(spreadsheetId=sid, range=quoted).execute().get("values", [])
    header = _headers(schema)
    new_rows = [[rec.get(c, "") for c in META_COLUMNS] +
                [_cell(rec["answers"].get(q.id)) for q in schema.questions] for rec in records]

    if existing:
        if existing[0] != header:
            raise SheetsError(
                "Header hiện có khác cấu trúc câu hỏi hiện tại. Hãy đổi SHEET_NAME trong .env "
                "hoặc giữ nguyên questions.json của lần xuất trước — bot không tự ghi đè dữ liệu khác cấu trúc."
            )
        run_col = META_COLUMNS.index("Run_ID")
        same_run = [r for r in existing[1:] if len(r) > run_col and r[run_col] == run_id]
        if same_run:
            if not (confirm and confirm(f"Đã có {len(same_run)} hàng của {run_id}. Ghi đè (cập nhật) các hàng này?")):
                raise SheetsError("Người dùng chưa xác nhận ghi đè — hủy xuất.")
        elif len(existing) > 1:
            if not (confirm and confirm(f"Sheet đã có {len(existing) - 1} hàng. Ghi THÊM 100 hàng (giữ nguyên dữ liệu cũ)?")):
                raise SheetsError("Hủy theo yêu cầu người dùng.")
        kept = [existing[0]] + [r for r in existing[1:] if not (len(r) > run_col and r[run_col] == run_id)]
        new_values = kept + new_rows
    else:
        new_values = [header] + new_rows

    service.spreadsheets().values().update(
        spreadsheetId=sid, range=f"{quoted}!A1", valueInputOption="RAW", body={"values": new_values}
    ).execute()
    if existing and len(existing) > len(new_values):
        service.spreadsheets().values().clear(
            spreadsheetId=sid, range=f"{quoted}!A{len(new_values) + 1}:ZZ{len(existing)}", body={}
        ).execute()

    # Chốt chặn 2: kiểm tra số hàng và ô cuối sau khi ghi.
    check = service.spreadsheets().values().get(spreadsheetId=sid, range=quoted).execute().get("values", [])
    if len(check) != len(new_values):
        raise SheetsError(f"Số hàng sau ghi không khớp: {len(check)}/{len(new_values)} — hãy kiểm tra sheet.")
    if check[-1][0] != new_values[-1][0]:
        raise SheetsError("Ô Response_ID cuối không khớp sau khi ghi — dữ liệu có thể bị lệch.")

    return {
        "status": "SUCCESS", "run_id": run_id, "spreadsheet_id": sid, "sheet": name,
        "rows_written": len(new_rows), "total_data_rows": len(new_values) - 1,
        "verified": True, "exported_at": now_iso(),
    }


def export_run(settings: Settings, confirm: ConfirmFn | None = None) -> dict:
    """Xuất lần chạy hiện tại lên Sheets; mọi lỗi được dịch thân thiện, có báo cáo."""
    try:
        result = _do_export(settings, confirm)
    except HttpError as e:
        msg = _http_message(e, _sa_email(settings))
        _write_report(settings, {"status": "FAILED", "error": msg, "failed_at": now_iso()})
        raise SheetsError(msg) from e
    except BotError as e:
        _write_report(settings, {"status": "FAILED", "error": str(e), "failed_at": now_iso()})
        raise
    except Exception as e:  # noqa: BLE001 — mạng, DNS, timeout...
        msg = f"Lỗi kết nối/API không xác định: {e}. Kiểm tra mạng và thử lại."
        logger.exception("Sheets export thất bại")
        _write_report(settings, {"status": "FAILED", "error": msg, "failed_at": now_iso()})
        raise SheetsError(msg) from e
    _write_report(settings, result)
    logger.info("Sheets OK: %d hàng, run=%s", result["rows_written"], result["run_id"])
    return result