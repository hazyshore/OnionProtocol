<p align="center"><img src="frontend/assets/onion.png" width="68" height="68" alt=""></p>

<h1 align="center">OnionProtocol · 코이카츠 통합 도구</h1>

<p align="center">
  <a href="README.md">简体中文</a> · <a href="README.en-US.md">English</a> · <a href="README.ja-JP.md">日本語</a> · <strong>한국어</strong> · <a href="README.zh-TW.md">繁體中文</a> · <a href="README.ru-RU.md">Русский</a>
</p>

**OnionProtocol(洋葱协议)은 코이카츠 캐릭터 카드 관리와 누락된 모드 확인을 위한 Windows 도구입니다.** 코이카츠(KK, Koikatsu Party)와 코이카츠 선샤인(KKS)의 캐릭터 카드, 의상 카드, 스튜디오 장면을 한곳에서 검색할 수 있습니다. 게임을 실행하기 전에 필요한 ZipMod를 확인하거나 3D 미리보기에서 옷을 입혀 보세요.

**[V3.0.0-pre.5 미리보기 버전](https://github.com/hazyshore/OnionProtocol/releases/tag/v3.0.0-pre.5)** · [설치 파일 EXE](https://github.com/hazyshore/OnionProtocol/releases/download/v3.0.0-pre.5/OnionProtocol.V3.Setup-3.0.0-pre.5.exe) · [포터블 ZIP](https://github.com/hazyshore/OnionProtocol/releases/download/v3.0.0-pre.5/OnionProtocol.V3.0.0-pre.5-win-x64.zip) · [SHA-256](https://github.com/hazyshore/OnionProtocol/releases/download/v3.0.0-pre.5/SHA256SUMS.txt)<br>
[V2.3.0 안정 버전](https://github.com/hazyshore/OnionProtocol/releases/tag/v2.3.0) · [전체 릴리스](https://github.com/hazyshore/OnionProtocol/releases) · [문제 제보](https://github.com/hazyshore/OnionProtocol/issues/new/choose)

Windows x64와 Microsoft Edge WebView2 Runtime이 필요합니다. Pre.5는 코드 서명이 없는 빌드입니다. ZIP은 새 폴더에 전부 풀고 `tools`와 `unity-preview` 폴더를 그대로 둔 채 `OnionProtocol.V3.exe`를 실행하세요. 설치 버전과 포터블 버전은 V3 설정을 공유합니다. GitHub의 Source code 파일은 개발용입니다.

[![카드 브라우저에서 게임, 폴더, 평점으로 캐릭터 카드 찾기](resources/readme/onionprotocol-v3-card-browser.png)](resources/readme/onionprotocol-v3-card-browser.png?raw=true)

## 카드 한 장으로 시작하기

1. 설정에서 게임 실행 파일과 `UserData`가 있는 최상위 폴더를 선택하세요. 다른 곳에 모아 둔 ZipMod가 있다면 그 폴더도 모드 경로에 추가하세요.
2. **Mod 저장소**에서 **글로벌 인덱스 구축**을 선택하세요. 게임에 설치된 파일과 별도 저장소에만 있는 파일을 구분할 수 있습니다.
3. **카드 브라우저 → 카드 폴더 추가**에서 카드를 불러오세요. 게임, 카드 종류, 태그 또는 별점으로 범위를 좁힌 뒤 카드를 열어 필요한 모드를 확인하세요.

## 누락된 모드는 어떻게 찾나요?

**누락 Mod 보완**에 PNG나 폴더를 추가한 뒤 **카드 검사**를 누르세요. **저장소에서 사용 가능** 항목의 GUID와 버전, 복사 위치를 확인하고 **로컬 저장소에서 채우기**를 선택하세요. 다시 검사하면 아직 찾지 못한 GUID 목록을 내보낼 수 있습니다.

로컬 검사는 사용자의 파일을 기준으로 합니다. 선택 기능인 클라우드 다운로드는 유효한 회원 키가 필요하며 서비스에 등록된 파일과 남은 다운로드 한도에 따라 달라집니다.

## 자주 쓰는 기능

| 작업 | 방법 |
| --- | --- |
| [3D 캐릭터 미리보기](resources/readme/onionprotocol-v3-outfit-preview.png) | 전체 배포판에서 모델 위로 의상 카드를 끌어 놓으세요. 조명과 재질을 바꾸거나 MMD 모션을 재생할 수도 있습니다. |
| [카드 편집과 변환](resources/readme/onionprotocol-v3-card-editor.png) | 이름이나 성격을 수정하고 변경점을 확인한 뒤 새 카드로 저장하세요. KK와 KKS 간 일괄 변환은 원본을 보존합니다. 개별 변환은 백업 후 원본을 덮어씁니다. |
| [장면에서 캐릭터 추출](resources/readme/onionprotocol-v3-scene-characters.png) | 스튜디오 장면 PNG를 열고 원하는 캐릭터만 골라 별도 폴더에 저장하세요. |
| [ZipMod 정리](resources/readme/onionprotocol-v3-mod-library.png) | GUID 또는 제작자명으로 검색해 버전과 출처를 비교하세요. 미사용 후보를 옮기기 전에 검사 범위를 확인하세요. |
| BepInEx 플러그인 관리 | 버전과 의존성을 확인하세요. 플러그인은 현재 사용자 권한으로 실행되므로 신뢰할 수 있는 파일만 활성화하세요. |

**KKS만 설치했는데 KK 카드를 볼 수 있나요?** 네. `KK → KKS`는 KKS 리소스로 KK 카드를 표시한다는 뜻입니다. 원본 PNG는 그대로 유지됩니다. 모드나 셰이더가 없으면 외형이 달라질 수 있습니다. 게임과 카드, 모드, 게임 플러그인은 포함되어 있지 않습니다.

## 소스에서 실행하기

Go 1.24.6 이상과 WebView2를 설치하고 실행 중인 V3를 닫은 다음, 저장소 루트의 `Start-V3-Preview.cmd`를 실행하세요. Unity 미리보기 구성 요소는 [별도로 빌드](README.md#build)해야 합니다. Pre.5에서는 카드 미리보기에서 관계도를 열어 같은 모드를 사용하는 카드를 찾을 수 있습니다.

[기여 안내](CONTRIBUTING.md) · [행동 강령](CODE_OF_CONDUCT.md) · [중국어 상세 설명](README.md#features)

데스크톱 앱의 자체 코드와 문서는 [MITNC-1.1](LICENSE)에 따라 소스가 공개됩니다. 별도 라이선스가 명시된 구성 요소는 해당 조건을 따릅니다.
