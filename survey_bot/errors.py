"""Hệ thống exception chung — mọi lỗi nghiệp vụ đều kế thừa BotError."""


class BotError(Exception):
    """Lỗi nghiệp vụ có thông điệp tiếng Việt thân thiện cho người dùng."""


class BrowserError(BotError):
    """Lỗi khởi động/điều khiển Chrome."""


class InspectionError(BotError):
    """Lỗi phân tích cấu trúc Google Forms."""


class GenerationError(BotError):
    """Lỗi sinh dữ liệu mô phỏng."""


class SheetsError(BotError):
    """Lỗi Google Sheets API / cấu hình xác thực."""


class FormTestError(BotError):
    """Lỗi kiểm thử giao diện Google Forms."""