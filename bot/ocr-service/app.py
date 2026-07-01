import os
import tempfile
from pathlib import Path
from typing import Any

from fastapi import FastAPI, File, HTTPException, UploadFile
from paddleocr import PaddleOCR


OCR_LANG = os.getenv("OCR_LANG", "ch")
OCR_VERSION = os.getenv("OCR_VERSION", "PP-OCRv4")
TMP_DIR = Path(os.getenv("OCR_TMP_DIR", "/tmp/onion-ocr"))
TMP_DIR.mkdir(parents=True, exist_ok=True)

app = FastAPI(title="Onion OCR Service", version="0.1.0")
ocr: PaddleOCR | None = None


def get_ocr() -> PaddleOCR:
    global ocr
    if ocr is None:
        ocr = PaddleOCR(
            lang=OCR_LANG,
            ocr_version=OCR_VERSION,
            use_doc_orientation_classify=False,
            use_doc_unwarping=False,
            use_textline_orientation=False,
        )
    return ocr


def flatten_result(result: list[Any]) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for page in result or []:
        data = page if isinstance(page, dict) else {}
        texts = data.get("rec_texts") or []
        scores = data.get("rec_scores") or []
        boxes = data.get("rec_boxes")
        for index, text in enumerate(texts):
            item = {
                "text": str(text),
                "score": float(scores[index]) if index < len(scores) else None,
            }
            try:
                if boxes is not None and index < len(boxes):
                    item["box"] = [int(value) for value in boxes[index].tolist()]
            except Exception:
                pass
            rows.append(item)
    return rows


@app.get("/health")
def health() -> dict[str, str]:
    return {
        "ok": "true",
        "engine": "paddleocr",
        "ocr_version": OCR_VERSION,
        "lang": OCR_LANG,
    }


@app.post("/ocr")
async def recognize(file: UploadFile = File(...)) -> dict[str, Any]:
    suffix = Path(file.filename or "image.png").suffix.lower()
    if suffix not in {".png", ".jpg", ".jpeg", ".webp", ".bmp"}:
        suffix = ".png"

    payload = await file.read()
    if not payload:
        raise HTTPException(status_code=400, detail="empty file")
    if len(payload) > 10 * 1024 * 1024:
        raise HTTPException(status_code=413, detail="image too large")

    with tempfile.NamedTemporaryFile(dir=TMP_DIR, suffix=suffix, delete=False) as tmp:
        tmp.write(payload)
        tmp_path = Path(tmp.name)

    try:
        result = get_ocr().predict(str(tmp_path))
        rows = flatten_result(result)
        return {
            "ok": True,
            "engine": "paddleocr",
            "ocr_version": OCR_VERSION,
            "lang": OCR_LANG,
            "text": "\n".join(row["text"] for row in rows),
            "items": rows,
        }
    finally:
        try:
            tmp_path.unlink(missing_ok=True)
        except Exception:
            pass
