# RapidOCR 离线导入飞牛

原始镜像：

```text
volador/rapidocr:slim
```

实际推荐导入修复版镜像：

```text
onion-rapidocr:fixed
```

## 1. 在能访问 Docker Hub 的电脑导出镜像

Windows PowerShell：

```powershell
cd .\bot\ocr-service
.\offline-save-rapidocr.ps1
```

Linux / macOS：

```bash
cd /path/to/ocr-service
chmod +x offline-save-rapidocr.sh
./offline-save-rapidocr.sh
```

原始镜像导出文件：

```text
rapidocr-slim.tar
```

但 `volador/rapidocr:slim` 镜像内置 API 缺少 uvicorn/h11/Pillow 支持，已改为修复版。

本机已生成修复版：

```text
.\bot\ocr-service\onion-rapidocr-fixed.tar
```

文件大小：

```text
127457280 bytes
```

SHA256：

```text
0A613F08632F5935077B9787391805349CA500714663530685D8FC1FF2E8406C
```

## 2. 上传到飞牛

把 `onion-rapidocr-fixed.tar` 上传到飞牛任意目录，例如：

```text
我的文件/Docker/onion-ocr/onion-rapidocr-fixed.tar
```

## 3. 在飞牛终端导入

如果不确定真实路径，先找文件：

```bash
find / -name onion-rapidocr-fixed.tar 2>/dev/null
```

然后导入：

```bash
docker load -i /实际路径/onion-rapidocr-fixed.tar
```

检查镜像：

```bash
docker images | grep rapidocr
```

应该能看到：

```text
onion-rapidocr   fixed
```

## 4. 启动 Compose

`docker-compose.yml` 保持：

```yaml
services:
  onion-ocr:
    image: onion-rapidocr:fixed
    container_name: onion-ocr
    restart: unless-stopped
    ports:
      - "8866:9004"
    environment:
      TZ: Asia/Shanghai
```

因为镜像已经本地导入，飞牛创建项目时不会再需要从 Docker Hub 拉取。

## 5. 测试

健康检查：

```text
http://飞牛NAS_IP:8866
```

OCR：

```bash
curl -F "image_file=@test.png" http://飞牛NAS_IP:8866/ocr
```
