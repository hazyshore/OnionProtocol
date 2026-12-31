<p align="center"><img src="frontend/assets/onion.png" width="68" height="68" alt=""></p>

<h1 align="center">OnionProtocol（洋葱协议）｜コイカツのキャラカード管理ツール</h1>

<p align="center">
  <a href="README.md">简体中文</a> · <a href="README.en-US.md">English</a> · <strong>日本語</strong> · <a href="README.ko-KR.md">한국어</a> · <a href="README.zh-TW.md">繁體中文</a> · <a href="README.ru-RU.md">Русский</a>
</p>

**コイカツ！、Koikatsu Party（KK）、コイカツ！サンシャイン（KKS）に対応した Windows 用ツールです。** キャラカード、衣装カード、スタジオのシーンデータをまとめて検索できます。ゲームに入れる前に不足 MOD を確認したり、ゲームを起動せずに 3D プレビューで衣装を試したりできます。

**[V3.0.0-pre.4 プレビュー版](https://github.com/hazyshore/OnionProtocol/releases/tag/v3.0.0-pre.4)** · [インストーラー EXE](https://github.com/hazyshore/OnionProtocol/releases/download/v3.0.0-pre.4/OnionProtocol.V3.Setup-3.0.0-pre.4.exe) · [ポータブル版 ZIP](https://github.com/hazyshore/OnionProtocol/releases/download/v3.0.0-pre.4/OnionProtocol.V3.0.0-pre.4-win-x64.zip) · [SHA-256](https://github.com/hazyshore/OnionProtocol/releases/download/v3.0.0-pre.4/SHA256SUMS.txt)<br>
[V2.3.0 安定版](https://github.com/hazyshore/OnionProtocol/releases/tag/v2.3.0) · [リリース一覧](https://github.com/hazyshore/OnionProtocol/releases) · [不具合の報告・質問](https://github.com/hazyshore/OnionProtocol/issues/new/choose)

Windows x64 と Microsoft Edge WebView2 Runtime が必要です。Pre.4 はコード署名されていません。ZIP 版は新しいフォルダーにすべて展開し、`tools` と `unity-preview` を移動せずに `OnionProtocol.V3.exe` を実行します。V3 の両配布形式で設定は共通です。

[![ゲームやフォルダーで絞り込めるカードブラウザ](resources/readme/onionprotocol-v3-card-browser.png)](resources/readme/onionprotocol-v3-card-browser.png?raw=true)

## 最初にキャラカードを開く

1. 設定で、ゲーム本体の実行ファイルと `UserData` があるフォルダーを指定します。別の場所に保管した MOD も検索する場合は、そのフォルダーも追加します。
2. 「Mod リポジトリ」で「グローバルインデックスを構築」を選びます。ゲーム内の MOD と外部フォルダーにある MOD を区別できます。
3. 「カードブラウザ」で「カードフォルダーを追加」を選びます。KK と KKS、カードの種類、タグ、評価などで絞り込み、カードを開いて必要な MOD を確認します。

## キャラカードに足りない MOD を調べるには？

「不足 Mod 補完」に PNG またはフォルダーを追加して「カードを確認」を押します。「リポジトリにあり」の項目は、GUID とバージョンを確認してから「ローカルリポジトリから補完」を選びます。コピー後にもう一度確認すると、まだ見つからない GUID の一覧を書き出せます。

ローカルでの確認には自分のファイルを使います。クラウドからのダウンロードは任意です。有効な会員キーと利用枠が必要で、サービスに登録されたファイルだけが対象です。

## 目的別の使い方

| やりたいこと | 操作 |
| --- | --- |
| [衣装を試着する](resources/readme/onionprotocol-v3-outfit-preview.png) | 完全版の 3D プレビューでキャラクターを開き、衣装カードをドロップします。照明や背景の調整、MMD モーションの再生もできます。 |
| [キャラカードを編集する](resources/readme/onionprotocol-v3-card-editor.png) | 名前や性格を編集し、差分を確認して別の PNG に保存します。KK と KKS の一括変換では元のカードが残ります。1 枚ずつ変換する場合はバックアップ後に上書きされます。 |
| [シーンからキャラを抽出する](resources/readme/onionprotocol-v3-scene-characters.png) | スタジオのシーン PNG を開き、必要なキャラを選択して別のフォルダーに保存します。 |
| [ZipMod を整理する](resources/readme/onionprotocol-v3-mod-library.png) | GUID や作者名で検索し、重複やバージョンを比較します。未使用候補は対象範囲を確認してから保管先へ移します。 |
| BepInEx プラグインを確認する | 依存関係とバージョンを確認します。現在のユーザー権限で動作するため、信頼できるものだけ有効にしてください。 |

**KKS しかなくても KK のカードを見られますか？** はい。`KK → KKS` は KKS のデータで表示しているという意味です。プレビューで元のカードは変更されません。不足 MOD やシェーダーによって見た目が変わることがあります。ゲーム本体、カード、MOD、ゲーム用プラグインは同梱されていません。

## ソースから起動する

Go 1.24.6 以降と WebView2 を用意し、起動中の V3 を終了してから `Start-V3-Preview.cmd` を実行します。Unity プレビューの[ビルド手順](README.md#build)は別にあります。共通 MOD でカード同士をつなぐ関連図など、main ブランチには Pre.4 以降の機能も含まれます。

[貢献ガイド](CONTRIBUTING.md) · [行動規範](CODE_OF_CONDUCT.md) · [中国語の詳しい説明](README.md#features)

デスクトップ版独自のコードと文書にはソース公開ライセンス [MITNC-1.1](LICENSE) が適用されます。個別にライセンスを明記したコンポーネントは各自の条件に従います。
