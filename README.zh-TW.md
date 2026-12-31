<p align="center"><img src="frontend/assets/onion.png" width="68" height="68" alt=""></p>

<h1 align="center">洋蔥協議 · 戀活一站式工具箱</h1>

<p align="center">
  <a href="README.md">简体中文</a> · <a href="README.en-US.md">English</a> · <a href="README.ja-JP.md">日本語</a> · <a href="README.ko-KR.md">한국어</a> · <strong>繁體中文</strong> · <a href="README.ru-RU.md">Русский</a>
</p>

**OnionProtocol 是 Windows 上的戀活角色卡管理與 Mod 缺失檢查工具。** 支援戀活（Koikatsu / Koikatu、Koikatsu Party，KK）和戀活 Sunshine（KKS）。你可以一起瀏覽人物卡、服裝卡和場景卡，在匯入前找出缺少的 ZipMod，或直接用 3D 預覽試穿衣裝。

**[V3.0.0-pre.4 預覽版](https://github.com/hazyshore/OnionProtocol/releases/tag/v3.0.0-pre.4)** · [安裝版 EXE](https://github.com/hazyshore/OnionProtocol/releases/download/v3.0.0-pre.4/OnionProtocol.V3.Setup-3.0.0-pre.4.exe) · [免安裝 ZIP](https://github.com/hazyshore/OnionProtocol/releases/download/v3.0.0-pre.4/OnionProtocol.V3.0.0-pre.4-win-x64.zip) · [SHA-256](https://github.com/hazyshore/OnionProtocol/releases/download/v3.0.0-pre.4/SHA256SUMS.txt)<br>
[V2.3.0 穩定版](https://github.com/hazyshore/OnionProtocol/releases/tag/v2.3.0) · [所有版本](https://github.com/hazyshore/OnionProtocol/releases) · [回報問題](https://github.com/hazyshore/OnionProtocol/issues/new/choose)

需要 Windows x64 和 Microsoft Edge WebView2 Runtime。Pre.4 尚未進行程式碼簽章。使用免安裝版時，請完整解壓縮到新資料夾，保留 `tools` 和 `unity-preview`，再執行 `OnionProtocol.V3.exe`。兩種 V3 版本共用本機設定。GitHub 標示為 Source code 的壓縮檔供開發者使用。

[![卡片瀏覽器中的遊戲分類、資料夾、評分與角色縮圖](resources/readme/onionprotocol-v3-card-browser.png)](resources/readme/onionprotocol-v3-card-browser.png?raw=true)

## 從第一張人物卡開始

1. 在「軟體設定」選取遊戲主程式和 `UserData` 所在的根目錄。若另有存放 Mod 的資料夾，也把它加入來源。
2. 到「Mod 倉庫」建立索引，讓程式辨識遊戲已安裝的檔案和外部倉庫的備用檔案。
3. 在「卡片瀏覽器」選擇「加入卡片資料夾」。依遊戲、種類、標籤或評分篩選，再開啟卡片查看相依項目。

## 怎麼找出並補齊缺少的 Mod？

在「Mod 缺失補全」加入 PNG 或整個資料夾，點「檢查卡片」。篩選「倉庫可補」，核對 GUID、版本和目的地後，選擇「從本機倉庫補齊」。複製完成後再檢查一次，可以匯出仍然缺少的 GUID 清單。

本機檢查使用自己的檔案。選用雲端下載時，需要啟用服務並填入有效的會員 Key。可下載的內容取決於收錄範圍和剩餘額度。

## 常用操作

| 想做什麼 | 操作方式 |
| --- | --- |
| [預覽與換裝](resources/readme/onionprotocol-v3-outfit-preview.png) | 完整預覽版可直接讀取本機遊戲資源。將服裝卡拖到模型上即可試穿，也能調整光影、材質和播放 MMD 動作。 |
| [編輯或轉換人物卡](resources/readme/onionprotocol-v3-card-editor.png) | 修改姓名和性格後，先預覽寫回差異，再另存為新卡。KK 與 KKS 批次轉換會保留原檔。單張轉換會先備份再覆寫原卡。 |
| [從場景提取角色](resources/readme/onionprotocol-v3-scene-characters.png) | 在「場景卡工具」開啟 Studio 場景卡，勾選「內嵌角色」，將人物卡存到新資料夾。 |
| [整理 ZipMod](resources/readme/onionprotocol-v3-mod-library.png) | 依 GUID 或作者搜尋，比對重複項目的版本與來源。封存前先確認掃描範圍。 |
| 管理 BepInEx 外掛 | 查看版本和相依關係。外掛會以目前使用者權限執行，請只啟用可信任的檔案。 |

**只有 KKS，能預覽 KK 卡嗎？** 可以。`KK → KKS` 表示使用 KKS 資源顯示 KK 卡。預覽不會改寫原卡，缺少 Mod 或著色器時外觀可能有差異。軟體不附遊戲、卡片、Mod 或遊戲外掛。

## 從原始碼執行

安裝 Go 1.24.6 以上版本與 WebView2，退出正在執行的 V3，再執行根目錄的 `Start-V3-Preview.cmd`。完整 Unity 預覽元件需要[另外建置](README.md#build)。主分支可能包含 Pre.4 之後的功能，例如依共用 Mod 連結卡片的關聯網路。

[貢獻指南](CONTRIBUTING.md) · [社群行為準則](CODE_OF_CONDUCT.md) · [簡體中文完整說明](README.md#features)

桌面版原創程式碼與文件以 [MITNC-1.1](LICENSE) 授權公開原始碼。個別元件依各自的授權條款散布。
