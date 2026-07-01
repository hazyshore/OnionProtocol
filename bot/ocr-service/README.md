# Onion OCR Service

Local OCR HTTP service for Koishi OnionProtocol.

Default engine on Feiniu NAS:

- Prebuilt RapidOCR
- `onion-rapidocr:fixed`
- NAS `8866` -> container `9004`

## Run

```bash
docker compose up -d
```

Feiniu NAS forces `docker-compose.yml`, so the default compose uses a prebuilt RapidOCR image and does not build locally.

If you want to try building RapidOCR yourself:

```bash
docker compose -f docker-compose.rapidocr.yml up -d
```

If the NAS cannot build images at all, use the prebuilt RapidOCR image:

```bash
docker compose -f docker-compose.prebuilt-rapidocr.yml up -d
```

This maps:

```text
NAS 8866 -> container 9004
```

Prebuilt API test:

```bash
curl -F "image_file=@test.png" http://127.0.0.1:8866/ocr
```

The PaddleOCR Dockerfile uses the official PaddlePaddle base image:

```text
paddlepaddle/paddle:3.2.2-jupyter
```

This avoids installing PaddlePaddle from scratch during the NAS build.

## PaddleOCR PP-OCRv4

PaddleOCR template:

```text
docker-compose.paddleocr.yml
```

Feiniu NAS forces `docker-compose.yml`. To use PaddleOCR, copy `docker-compose.paddleocr.yml` to `docker-compose.yml`, then recreate the project.

PaddleOCR API test:

```bash
curl -F "file=@test.png" http://127.0.0.1:8866/ocr
```

## Test

```bash
curl http://127.0.0.1:8866/health
curl -F "image_file=@test.png" http://127.0.0.1:8866/ocr
```

## Feiniu NAS

Expose port `8866`, then call:

```text
http://<NAS-IP>:8866/ocr
```

## Offline Import

If Docker Hub is too slow on Feiniu, use:

```text
offline-import-feiniu.md
offline-save-rapidocr.ps1
offline-save-rapidocr.sh
```
