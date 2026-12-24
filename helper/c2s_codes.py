"""QR codes and barcodes via zxing-cpp."""
import cv2
import zxingcpp

F = zxingcpp.BarcodeFormat
# no ITF/Codabar/DataBar: striped UI and text trigger false reads there
FORMATS = [getattr(F, n) for n in ("QRCode", "MicroQRCode", "RMQRCode", "Aztec", "DataMatrix", "PDF417", "EAN13", "EAN8", "UPCA", "UPCE", "Code128", "Code39") if hasattr(F, n)]


def find_codes(img):
    """-> [{"text", "format", "box": [x, y, w, h]}]"""
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    out = []
    for r in zxingcpp.read_barcodes(gray, formats=FORMATS):
        if not r.text:
            continue
        p = r.position
        xs = [q.x for q in (p.top_left, p.top_right, p.bottom_right, p.bottom_left)]
        ys = [q.y for q in (p.top_left, p.top_right, p.bottom_right, p.bottom_left)]
        x, y = max(0, min(xs)), max(0, min(ys))
        out.append({"text": r.text, "format": getattr(r.format, "name", str(r.format)), "box": [x, y, min(img.shape[1], max(xs) + 1) - x, min(img.shape[0], max(ys) + 1) - y]})
    return out
