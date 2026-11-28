"""The startup task publishes a small status file readable by the web service."""
import json

STATUS_FILE = 'kiem-tra-sau-mat-dien.json'
ALERT_TITLE = 'Cảnh báo dữ liệu sau khi bật máy'
ACTION = 'Gọi người hỗ trợ và gửi nội dung cảnh báo này. Giữ nguyên dữ liệu và các bản sao lưu.'


def read_warning(data_dir):
    try:
        with (data_dir / STATUS_FILE).open(encoding='utf-8') as handle:
            status = json.loads(handle.read(16384))
        if status['warnings']:
            lines = [f'{ALERT_TITLE} ({status["checked_at"]})', *status['warnings']]
            if status.get('readable_backup'):
                lines.append(f'Bản sao lưu đọc được để người hỗ trợ xem xét: {status["readable_backup"]}.')
            return ' '.join([*lines, ACTION])
    except (OSError, ValueError, TypeError, KeyError):
        pass
    return ''
