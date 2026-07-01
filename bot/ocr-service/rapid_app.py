import tempfile
from pathlib import Path
from typing import Any

from fastapi import FastAPI, File, HTTPException, UploadFile
from rapidocr_onnxruntime import RapidOCR


TMP_DIR = Path("/tmp/onion-ocr")
TMP_DIR.mkdir(parents=True, exist_ok=True)

app = FastAPI(title="Onion RapidOCR Service", version="0.1.0")
ocr = RapidOCR()


@app.get("/health")
def health() -> dict[str, str]:
    return {"ok": "true", "engine": "rapidocr"}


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
        result, elapsed = ocr(str(tmp_path))
        rows = []
        for item in result or []:
            box, text, score = item
            rows.append({
                "text": str(text),
                "score": float(score),
                "box": [[float(value) for value in point] for point in box],
            })
        return {
            "ok": True,
            "engine": "rapidocr",
            "elapsed": elapsed,
            "text": "\n".join(row["text"] for row in rows),
            "items": rows,
        }
    finally:
        try:
            tmp_path.unlink(missing_ok=True)
        except Exception:
            pass
