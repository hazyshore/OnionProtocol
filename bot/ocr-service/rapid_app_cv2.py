from typing import Any

import cv2
import numpy as np
from fastapi import FastAPI, File, HTTPException, UploadFile
from rapidocr_onnxruntime import RapidOCR


app = FastAPI(title="Onion RapidOCR Service", version="0.2.0")
ocr = RapidOCR()


@app.get("/")
def root() -> dict[str, str]:
    return {"message": "Onion RapidOCR Server"}


@app.get("/health")
def health() -> dict[str, str]:
    return {"ok": "true", "engine": "rapidocr"}


@app.post("/ocr")
async def recognize(image_file: UploadFile = File(...)) -> dict[str, Any]:
    payload = await image_file.read()
    if not payload:
        raise HTTPException(status_code=400, detail="empty file")
    if len(payload) > 10 * 1024 * 1024:
        raise HTTPException(status_code=413, detail="image too large")

    data = np.frombuffer(payload, dtype=np.uint8)
    image = cv2.imdecode(data, cv2.IMREAD_COLOR)
    if image is None:
        raise HTTPException(status_code=400, detail="cannot decode image")

    result, elapsed = ocr(image)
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
