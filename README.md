# SurveySimulationBot

Công cụ **học tập** giúp học sinh hiểu cơ chế Google Forms, kiểm thử biểu mẫu và
sinh **dữ liệu khảo sát tổng hợp (Synthetic Survey Data)** — mọi hồ sơ đều gắn nhãn
`SYNTHETIC`, không giả lập người tham gia thật, không đưa dữ liệu AI vào khảo sát chính thức.

**Nguyên tắc an toàn cài sẵn trong code:**

- Không vượt CAPTCHA, không tự đăng nhập, không phá kiểm soát truy cập.
- Không gửi 100 phản hồi hàng loạt vào Google Forms. Menu [5] mặc định chỉ kiểm thử giao diện;
  tùy chọn gửi thử gửi **5 phản hồi** có nhãn `[SYNTHETIC TEST]`, sau **xác nhận kép**,
  và chỉ nên dùng trên form thử nghiệm **do bạn sở hữu**.
- Khi gửi thử, câu hỏi **trả lời ngắn** (`SHORT_ANSWER`) được bỏ qua và không điền.
- Nếu câu trả lời ngắn là **bắt buộc**, form không thể chuyển trang hoặc gửi;
  bot sẽ dừng và báo rõ câu hỏi đó đã được bỏ qua.
- Câu hỏi xin danh tính (tên/email/SĐT/địa chỉ) luôn được thay bằng placeholder mô phỏng
  (`synthetic.001@example.invalid`, `0000000000`, ...) — không tạo danh tính giống người thật.
- Không ghi đè dữ liệu Sheets khi chưa xác nhận; không chia sẻ công khai bảng tính.
- Câu hỏi không nhận diện chắc chắn → `UNKNOWN`, không suy đoán.

## 1. Yêu cầu

- Windows 10/11 + **Windows Terminal** (khuyến nghị), Python **3.11+**, Google Chrome.
- ChromeDriver do **Selenium Manager** tự tải (cần mạng ở lần chạy đầu).
- Tài khoản Google Cloud để dùng Sheets API (menu [4]). Menu [2], [3], [6] chạy offline với dữ liệu mẫu.

## 2. Cài đặt trên Windows Terminal

```powershell
cd SurveySimulationBot
py -3.11 -m venv .venv
.\.venv\Scripts\Activate.ps1     # nếu lỗi ExecutionPolicy:
                                 # Set-ExecutionPolicy -Scope CurrentUser RemoteSigned
python -m pip install --upgrade pip
pip install -r requirements.txt
copy .env.example .env
notepad .env                     # điền cấu hình
mkdir credentials                # đặt service_account.json vào đây (mục 4)
```

Chạy cmd thay vì PowerShell: `.\.venv\Scripts\activate.bat`.

## 3. Chạy chương trình

```powershell
python main.py
```

Quy trình chuẩn: **[1] → [2] → [3] → [4] → [5] → [6]**

| Menu | Việc làm                                                              | Cần gì                               |
| ---- | --------------------------------------------------------------------- | ------------------------------------ |
| 1    | Mở form headless, nhận diện câu hỏi → `data/questions.json`           | Chrome + URL form của bạn            |
| 2    | Sinh 100 hồ sơ SYNTHETIC → `data/responses.json`                      | questions.json (hoặc dữ liệu mẫu)    |
| 3    | 7 kiểm tra hợp lệ → `output/validation_report.json`                   | responses.json                       |
| 4    | Ghi 100 hàng vào sheet `Synthetic Responses`                          | .env + Service Account + dữ liệu ĐẠT |
| 5    | Kiểm thử giao diện, đối chiếu schema → `output/form_test_report.json` | Chrome + form của bạn                |
| 6    | Báo cáo tổng hợp → `output/report.json`                               | —                                    |

**Học nhanh không cần form thật:** chọn [2] → đồng ý dùng dữ liệu mẫu → [3] → [6].
Hoặc tự copy: `copy data\questions.sample.json data\questions.json`.

**Tái tạo mô phỏng:** nhập lại đúng seed đã in ở menu [2] (cùng questions.json → cùng 100 hồ sơ).

## 4. Cấu hình Google Sheets API (Service Account)

1. Vào https://console.cloud.google.com/ → tạo project (ví dụ `survey-simulation-bot`).
2. **APIs & Services → Library** → tìm **Google Sheets API** → **Enable**.
3. **IAM & Admin → Service Accounts** → **Create service account** (đặt tên, không cần grant role project).
4. Mở service account → tab **Keys** → **Add key → Create new key → JSON** → tải file về.
5. Đổi tên file thành `service_account.json`, đặt vào `SurveySimulationBot\credentials\`.
   **KHÔNG commit file này** (đã có trong `.gitignore`).
6. Tạo Google Sheet trống → bấm **Share** → dán **`client_email`** trong file JSON
   (dạng `...@...iam.gserviceaccount.com`) → quyền **Editor** → Send.
   **Không bật "Anyone with the link"** — bot không bao giờ chia sẻ công khai.
7. Lấy `SPREADSHEET_ID` trong URL: `https://docs.google.com/spreadsheets/d/`**`<ID>`**`/edit` → điền vào `.env`.

`.env` tối thiểu cho menu [4]:

```text
SPREADSHEET_ID=1AbC...xyz
SHEET_NAME=Synthetic Responses
GOOGLE_APPLICATION_CREDENTIALS=credentials/service_account.json
```

Sheet sẽ có các cột: `Response_ID | Run_ID | Data_Type | Generated_At | <mỗi câu hỏi một cột>`.
Checkbox nối bằng `; `, lưới lưu dạng JSON. Xuất lại **cùng Run_ID** (cùng file responses.json)
sẽ hỏi xác nhận rồi **cập nhật đúng các hàng của lần chạy đó**, giữ nguyên dữ liệu khác.

## 5. Xử lý lỗi thường gặp

| Triệu chứng                                         | Cách xử lý                                                                                                                                                                                                |
| --------------------------------------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `Không khởi động được Chrome`                       | Cài/cập nhật Chrome. Lần đầu cần mạng để Selenium Manager tải driver. Nếu driver lỗi thời: xóa `%USERPROFILE%\.cache\selenium` rồi chạy lại.                                                              |
| `Trang tải quá 45s`                                 | Mạng chậm → tăng `PAGE_LOAD_TIMEOUT` trong `.env`.                                                                                                                                                        |
| `Form yêu cầu đăng nhập / đã đóng`                  | Dùng form công khai của bạn (link `/viewform`). Bot không vượt xác thực.                                                                                                                                  |
| Nhiều câu `UNKNOWN`                                 | DOM Google Forms có thể thay đổi. Mở `data/questions.json`, sửa tay `type`, `options`, `rows`, `columns`, `scale_min/max` cho đúng rồi chạy lại [2] → [3]. Câu UNKNOWN **bắt buộc** sẽ chặn sinh dữ liệu. |
| Thang điểm bị nhận nhầm                             | Inspector dùng heuristic "dải số liên tục". Nếu sai, sửa `type` trong questions.json.                                                                                                                     |
| `403 PERMISSION_DENIED`                             | Chưa share sheet với `client_email` của Service Account (quyền Editor), hoặc chưa Enable Sheets API.                                                                                                      |
| `404 NOT_FOUND`                                     | `SPREADSHEET_ID` sai — lấy giữa `/d/` và `/edit`.                                                                                                                                                         |
| `invalid_grant`                                     | Sai giờ hệ thống Windows (bật sync giờ) hoặc key đã bị thu hồi → tạo key mới.                                                                                                                             |
| `Thiếu SPREADSHEET_ID` / không tìm thấy credentials | Điền `.env`, đặt đúng file JSON vào `credentials/`.                                                                                                                                                       |
| `Header hiện có khác cấu trúc`                      | Câu hỏi đã đổi so với lần xuất trước → đổi `SHEET_NAME` mới trong `.env`.                                                                                                                                 |
| `Không thể tạo 100 hồ sơ khác nhau`                 | Form quá ít tổ hợp đáp án (vd 1 câu 2 lựa chọn) → thêm câu hỏi.                                                                                                                                           |
| Chữ tiếng Việt lỗi trên console                     | Dùng Windows Terminal; hoặc `chcp 65001`; hoặc `$env:PYTHONIOENCODING="utf-8"`.                                                                                                                           |
| `ModuleNotFoundError`                               | Chưa kích hoạt venv, hoặc không chạy từ thư mục gốc dự án.                                                                                                                                                |
| Menu [4] báo `Dữ liệu KHÔNG hợp lệ`                 | Chạy [3], sửa lỗi được liệt kê, sinh lại [2] nếu cần. Bot cố tình chặn xuất dữ liệu lỗi.                                                                                                                  |

Log chi tiết: `logs/bot.log`. Báo cáo từng module: `output/*.json`.

## 6. Ghi chú kỹ thuật

- `form_inspector` duyệt form nhiều trang bằng cách điền tối thiểu câu bắt buộc
  (nhãn `SYNTHETIC_TEST`) rồi bấm **Tiếp** — không bao giờ bấm Gửi trong lúc inspect.
- Dữ liệu văn bản tiếng Việt sinh bằng Faker `vi_VN` (số phút ngẫu nhiên) + hệ template
  theo ngữ cảnh câu hỏi; mỗi hồ sơ khác nhau, seed tái tạo được.
- Sheets ghi với `valueInputOption=RAW` để văn bản không bị diễn giải thành công thức.
- Validator kiểm tra: đúng 100 hồ sơ, không trùng toàn bộ, câu bắt buộc đủ, đáp án hợp lệ,
  thang điểm đúng giới hạn, đúng kiểu, không thiếu trường (+ nhãn SYNTHETIC).
