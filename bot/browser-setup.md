# Koishi 接入本地浏览器

`koishi-plugin-onion-protocol` 0.6.0 通过 fnOS 浏览器读取本地 Mod 索引。接入前请升级到浏览器 0.13.22 或更高版本，并授权 Mod 目录。

1. 在浏览器打开「Bot 接入」，启用并保存，复制生成的 Key。
2. 在 Koishi 的洋葱协议插件中填写 `browserBaseUrl` 和 `browserApiKey`。前者填浏览器根地址，后者填刚生成的 Key。Docker 部署时可用 `http://<NAS-LAN-IP>:18888`，把占位符换成你的 NAS 地址。
3. 等待浏览器索引完成，在 Koishi 里运行 `op diag <guid>` 和 `op guid <guid>` 验证查询。
4. 如需验证截图识别，发一张截图后运行 `op ocr`。RapidOCR 的部署方式见 [OCR 服务说明](ocr-service/README.md)。

本机地址、访问密钥和部署记录可以保存在 Koishi 本地配置和仓库的 `.local/notes/` 中。
