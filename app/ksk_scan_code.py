"""K2 scan values for the printed roster."""
import re

from reportlab.graphics.barcode.qrencoder import QRErrorCorrectLevel, QRCode


def explicit_member_id(value):
    # A qualified code cannot overlap a legacy employee code (maximum 80 characters).
    if len(value) == 81 and (match := re.fullmatch(r'KSK-([1-9][0-9]{0,18}):+', value)):
        member_id = int(match[1])
        if member_id <= 2**63 - 1:
            return member_id
    return None


def scan_code(member_id, patient_code, *, ambiguous=False):
    if patient_code and not ambiguous:
        return patient_code
    return f'KSK-{member_id}'.ljust(81, ':')


def draw_scan_code(canvas, x, y, size, code):
    qr = QRCode(None, QRErrorCorrectLevel.M)
    qr.addData(code)
    qr.make()
    count = qr.getModuleCount()
    unit = size / (count + 8)  # Four light modules on every side.
    canvas.saveState()
    canvas.setFillColorRGB(1, 1, 1)
    canvas.rect(x, y, size, size, stroke=0, fill=1)
    canvas.setFillColorRGB(0, 0, 0)
    path = canvas.beginPath()
    for row, modules in enumerate(qr.modules):
        start = None
        for col, dark in enumerate([*modules, False]):
            if dark and start is None:
                start = col
            elif not dark and start is not None:
                path.rect(x + (start + 4) * unit, y + (count + 3 - row) * unit, (col - start) * unit, unit)
                start = None
    canvas.drawPath(path, stroke=0, fill=1)
    canvas.restoreState()
