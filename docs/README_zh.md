# agy-translate

[English](../README.md) | 繁體中文

**agy-translate** 是一款基於 **Google Antigravity Harness（`agy`）** 與 Gemini 模型的本機學術論文 PDF 翻譯工具。它能自動判斷論文或段落是否需要翻譯，並在完整保留原稿雙欄排版、數學公式、圖表與頁碼的前提下，產出單語或雙語對照 PDF。

> **專案狀態**：已完成 Phase 1、Phase 2 與 Phase 3 全部核心與進階工作流實作，並以實機 `agy` CLI 端對端驗證（含本機 MCP Server、混合式 PDF IR 引擎與 OCR 回退、IEEE/Elsevier 論文排版強化、雙層可譯性判定、Rich CLI、SQLite 斷點續傳／翻譯快取、本機 FastAPI Web UI、批次資料夾翻譯、arXiv 下載翻譯、Zotero 整合與選用企業級 SDK 後端）。

## 核心特色

- **混合式保留排版引擎**：保留原論文雙欄結構、IEEE 首字下沉與羅馬數字章節、Elsevier 間距標題、向量圖表、行內／獨立數學公式與頁碼對齊；遇到無文字層的掃描版 PDF 時，自動切換 **OCR 輔助覆蓋模式**（支援 `rapidocr-onnxruntime` 或本機 Tesseract）。
- **智慧「是否需要翻譯」判定**：自動偵測文件與各章節語系（預設門檻 `>= 85%`），若內容已是目標語言則自動跳過；同時保護數學公式、程式碼區塊、URL、DOI、文獻引用（`{vN}` 佔位符），並支援參考文獻、表格、圖表說明與頁碼範圍的細部開關。
- **符合 Antigravity 服務條款**：完全透過未修改的官方 `agy` CLI 搭配本機 MCP Server、`.agents/skills.json`／`.gemini/skills/paper-translator/SKILL.md` 與最小權限 `--settings` 規則（`mcp(agy-translate/<tool>)`）執行，絕不擷取 OAuth 憑證，也不把 `agy` 當成逐句 API 代理。
- **CLI 與本機 Web UI 雙入口**：同時提供終端機指令（`agy-translate`）與本機網頁介面，支援單檔與多檔拖曳上傳 PDF、arXiv ID/URL 直接抓取、SSE 即時翻譯進度顯示、領域術語表檢視與雙語並列預覽。
- **全篇術語一致與斷點續傳**：翻譯前先建立領域專有名詞詞彙表（Glossary），並透過本機 SQLite（`~/.agy-translate/state.db`）記錄章節進度與翻譯快取，長論文遭遇額度上限或中斷時可無縫續譯。

## 環境需求

- **Python** 3.11 以上（建議搭配 `uv` 管理環境）
- 已安裝並完成本機登入的 **Google Antigravity CLI（`agy`）**（執行 `agy` 或 `agy login`）
- macOS、Linux 或 Windows（WSL2）

## 安裝方式

```bash
git clone https://github.com/sun92122/agy-translate.git
cd agy-translate
uv sync
```

選用擴充功能：

```bash
# 掃描版 PDF 離線 OCR 支援（RapidOCR）
uv sync --extra ocr

# 選用的 BabelDOC 版面後端
uv sync --extra babeldoc

# 選用的企業級 SDK 後端（google-antigravity）
uv sync --extra enterprise
```

## 設定 Antigravity MCP 與最小權限

執行以下指令自動透過 `agy mcp add` 註冊本機 `agy-translate` MCP Server，並檢視最小權限 `permissions.allow` 規則：

```bash
uv run agy-translate setup --register
```

該設定只針對 `mcp(agy-translate/inspect_pdf)`、`mcp(agy-translate/extract_ir_and_outline)`、`mcp(agy-translate/get_section_chunks)`、`mcp(agy-translate/save_translated_section)` 與 `mcp(agy-translate/render_translated_pdf)` 五個工具放行，切勿在正式環境使用全域略過權限檢查的旗標。

## 快速開始

### 1. 事前檢查（本機執行、不消耗翻譯額度）

```bash
uv run agy-translate inspect path/to/paper.pdf --target-lang zh-TW
```

### 2. 透過 `agy` 執行翻譯

```bash
# 產出左右雙語對照 PDF（預設目標語言：zh-TW）
uv run agy-translate translate path/to/paper.pdf --target-lang zh-TW --output-mode bilingual

# 僅翻譯第 1–3 頁並同時輸出單語＋雙語版，略過圖表說明
uv run agy-translate translate path/to/paper.pdf -t zh-TW -m both --pages 1-3 --no-translate-captions -o ./output

# 切換至選用企業級 SDK 後端（需先執行 `uv sync --extra enterprise`）
uv run agy-translate translate path/to/paper.pdf --backend sdk
```

### 3. arXiv 直接下載、批次資料夾與 Zotero 工作流

```bash
# 直接以 arXiv 編號或連結下載並翻譯
uv run agy-translate arxiv 1706.03762 --target-lang zh-TW --output-mode bilingual
uv run agy-translate translate https://arxiv.org/abs/2310.06825 -t zh-TW

# 批次翻譯整個資料夾內的論文（自動跳過已是目標語言的文件，遭遇額度上限時安全停止）
uv run agy-translate batch ./papers --recursive --target-lang zh-TW --output-dir ./translated

# 查詢並翻譯本機 Zotero 文獻庫中的 PDF 附件
uv run agy-translate zotero list --collection "LLM-Papers"
uv run agy-translate zotero translate --key ATTKEY01 --target-lang zh-TW
```

### 4. 查看進度與斷點續傳

```bash
uv run agy-translate status
uv run agy-translate --resume <job_id>
```

### 5. 啟動本機 Web UI

```bash
uv run agy-translate web --port 8765
```

於瀏覽器開啟 `http://127.0.0.1:8765`，即可單檔或多檔拖曳上傳 PDF、直接輸入 arXiv ID/URL、設定頁碼範圍與圖表說明開關、即時監看 SSE 章節進度與術語表，並左右並列預覽原文與譯文 PDF。

## 開發路線圖

- **Phase 1 — 核心 MVP** *（已完成）*
  - 本機 `agy-translate` MCP Server（5 個確定性工具）與 `paper-translator` Skill
  - 原生數位 PDF 版面 IR 解析與自適應字級縮放重建
  - 雙層譯性判定（文件／章節語系檢查 ＋ `{vN}` 公式佔位符保護）
  - Typer ＋ Rich CLI 入口，支援自訂目標語言（預設 `zh-TW`）
- **Phase 2 — 品質強化與本機 Web UI** *（已完成）*
  - 跨欄／跨頁段落語意拼接與兩階段動態術語表（Glossary）
  - 本機 FastAPI Web UI（拖曳上傳 PDF、SSE 即時串流、雙語並列預覽）
  - 本機 SQLite 翻譯快取與任務斷點續傳（`--resume <job_id>`）
- **Phase 3 — 掃描件與進階學術工作流** *（已完成）*
  - 掃描版 PDF 自動偵測與 OCR 覆蓋回退模式
  - 批次資料夾翻譯與 Web UI 多檔佇列
  - arXiv ID／網址直接下載並翻譯（CLI ＋ Web UI）
  - 參考文獻、表格、圖表說明與頁碼範圍細部翻譯開關
  - 本機 Zotero 文獻庫查詢、翻譯與 sidecar 索引
  - 企業級 SDK 後端切換（`google-antigravity` / `--backend sdk`）

## 相關文件

- [AGENTS.md](../AGENTS.md) — AI 代理協作規範、Antigravity 條款紅線與測試標準
- [ARCHITECTURE.md](ARCHITECTURE.md) — 系統架構、混合式 PDF 處理管線與狀態持久化設計
- [MCP_SPEC.md](MCP_SPEC.md) — 5 個本機 MCP 工具的完整 JSON 輸入輸出規格
- [paper-translator/SKILL.md](../.gemini/skills/paper-translator/SKILL.md) — 供 `agy` 載入的論文翻譯標準工作流

## 專案與授權

- **GitHub**：[https://github.com/sun92122/agy-translate](https://github.com/sun92122/agy-translate)
- **授權條款**：採用 [MIT License](../LICENSE)。

> **服務條款提醒**：本工具設計用於個人本機環境搭配合法登入的官方 Antigravity CLI（`agy`）執行。請勿分享個人 Antigravity 憑證，或將個人訂閱方案部署為多人共用的線上服務。
