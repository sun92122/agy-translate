# agy-translate

[English](../README.md) | 繁體中文

**agy-translate** 是一款基於 **Google Antigravity Harness（`agy`）** 與 Gemini 模型的本機學術論文 PDF 翻譯工具。它能自動判斷論文或段落是否需要翻譯，並在完整保留原稿雙欄排版、數學公式、圖表與頁碼的前提下，產出單語或雙語對照 PDF。

> **專案狀態**：系統架構與開發規格已定案，目前正進入 MVP 實作階段。預計功能請參考下方 [開發路線圖](#開發路線圖)，詳細技術設計請見 [相關文件](#相關文件)。

## 核心特色

- **混合式保留排版引擎**：預設透過 **BabelDOC** 進行原地版面重建，保留原論文的雙欄結構、向量圖表、行內／獨立數學公式與頁碼對齊；遇到無文字層的掃描版 PDF 時，自動切換 **OCR 輔助覆蓋模式**。
- **智慧「是否需要翻譯」判定**：自動偵測文件與各章節語系，若內容已是目標語言則自動跳過；同時自動保護數學公式、程式碼區塊、URL 與可選跳過的參考文獻。
- **符合 Antigravity 服務條款**：完全透過未修改的官方 `agy` CLI 搭配本機 MCP Server 與 Skill 執行，絕不擷取 OAuth 憑證，也不把 `agy` 當成逐句 API 代理（raw model proxy）。
- **CLI 與本機 Web UI 雙入口**：規劃同時提供終端機指令與本機網頁介面，支援拖曳上傳 PDF、即時翻譯進度顯示與雙語並列預覽。
- **全篇術語一致與斷點續傳**：翻譯前先建立領域專有名詞詞彙表（Glossary），並透過本機 SQLite 記錄章節進度，長論文遭遇額度上限或中斷時可無縫續譯。

## 環境需求

- **Python** 3.11 以上（建議搭配 `uv` 管理環境）
- 已安裝並完成本機登入的 **Google Antigravity CLI（`agy`）**（執行 `agy` 或 `agy acp --login`）
- macOS、Linux 或 Windows（WSL2）

## 開發路線圖

- **Phase 1 — 核心 MVP**
  - 本機 `agy-translate` MCP Server（5 個確定性工具）與 `paper-translator` Skill
  - 基於 BabelDOC 的原生數位 PDF 版面解析與原地回填
  - 雙層譯性判定（文件／章節語系檢查 ＋ `{vN}` 公式佔位符保護）
  - 基礎 CLI 入口，支援自訂預設目標語言（例如繁體中文 `zh-TW`）
- **Phase 2 — 品質強化與本機 Web UI**
  - 跨欄／跨頁段落語意拼接與兩階段動態術語表（Glossary）
  - 本機 Web UI（拖曳上傳 PDF、即時進度串流、雙語同步並列預覽）
  - 本機 SQLite 翻譯快取與任務斷點續傳（`--resume <job_id>`）
- **Phase 3 — 掃描件與進階學術工作流**
  - 掃描版 PDF 自動偵測與 OCR 覆蓋回退模式
  - **批次資料夾翻譯**：一次佇列處理整個資料夾內的多篇論文
  - **arXiv ID 直接下載並翻譯**：直接輸入 arXiv 編號或連結自動抓取並翻譯
  - 參考文獻、圖表說明與表格內容的細部翻譯開關
  - **Zotero 工作流整合**：串接文獻管理工具一鍵翻譯並歸檔
  - 可選的企業級後端切換（透過 `antigravity-sdk-python` 搭配 Gemini API Key / Vertex AI）

## 相關文件

若要參與開發或讓 AI 開發代理接手實作，請參閱以下完整技術規格書：

- [AGENTS.md](../AGENTS.md) — AI 代理協作規範、Antigravity 條款紅線與測試標準
- [ARCHITECTURE.md](ARCHITECTURE.md) — 系統架構、混合式 PDF 處理管線與狀態持久化設計
- [MCP_SPEC.md](MCP_SPEC.md) — 5 個本機 MCP 工具的完整 JSON 輸入輸出規格
- [paper-translator/SKILL.md](../.gemini/skills/paper-translator/SKILL.md) — 供 `agy` 載入的論文翻譯標準工作流

## 專案與授權

- **GitHub**：[https://github.com/sun92122/agy-translate](https://github.com/sun92122/agy-translate)
- **授權條款**：採用 [MIT License](../LICENSE)。

> **服務條款提醒**：本工具設計用於個人本機環境搭配合法登入的官方 Antigravity CLI（`agy`）執行。請勿分享個人 Antigravity 憑證，或將個人訂閱方案部署為多人共用的線上服務。
