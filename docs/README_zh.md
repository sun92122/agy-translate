# agy-translate

[English](../README.md) | 繁體中文

**agy-translate** 是一款基於 **Google Antigravity CLI（`agy`）** 與 Gemini 模型的本機學術論文 PDF 翻譯工作室。它能自動判斷論文或段落是否需要翻譯，並在完整保留原稿雙欄排版、數學公式、圖表與頁碼的前提下，產出單語與雙語對照 PDF。

> **推薦主流用法 — 本機 Web UI**：執行 `uv run agy-translate web` 即可於瀏覽器操作，支援單檔／批次拖曳上傳 PDF、arXiv 直接匯入、即時 `agy` MCP 主控台與 Token 遙測、章節遮罩檢視，以及雙欄同步捲動與縮放的 PDF 閱讀器。

## 核心特色

- **本機 Web UI 工作室（主要操作介面）**：
  - 單欄由上而下排版搭配 **淺色／深色主題**，並自動偵測 **瀏覽器預設語系**（支援 `繁體中文`、`English`、`简体中文`、`日本語`、`한국어`）。
  - **即時 `agy` 主控台與遙測**：即時追蹤 `agy` MCP 工具呼叫、Agent 回應串流、Token 用量拆解、`stderr` 與可下載的 `.jsonl` 紀錄，並支援中途取消與斷點續傳。
  - **連續懶載入雙欄同步 PDF 預覽**：支援左右並列「原文 | 譯文」對照、同步捲動與縮放（符合寬度／自訂倍率）、**劇院模式** 與獨立下載按鈕（預設推薦 `both` 同時產出單語與雙語 2-Up PDF）。
  - **章節區塊檢視器與術語表**：點擊大綱即可比對 `{vN}` 遮罩原文與譯文，並可即時搜尋全篇領域術語表。
- **混合式保留排版引擎**：保留原論文雙欄結構、IEEE 首字下沉與羅馬數字章節、Elsevier 間距標題、向量圖表、行內／獨立數學公式與頁碼對齊；遇到無文字層的掃描版 PDF 時，自動切換 **OCR 輔助覆蓋模式**（支援 `rapidocr-onnxruntime` 或本機 Tesseract）。
- **智慧「是否需要翻譯」判定**：自動偵測文件與各章節語系（預設門檻 `>= 85%`），若內容已是目標語言則自動跳過；同時保護數學公式、程式碼區塊、URL、DOI、文獻引用（`{vN}` 佔位符），並提供參考文獻、表格、圖表說明與頁碼範圍細部開關。
- **符合 Antigravity 服務條款**：完全透過未修改的官方 `agy` CLI 搭配本機 MCP Server、`.agents/skills.json`／`.gemini/skills/paper-translator/SKILL.md` 與最小權限 `--settings` 規則（`mcp(agy-translate/<tool>)`）執行，絕不擷取 OAuth 憑證，也不把 `agy` 當成逐句 API 代理。
- **全篇術語一致與斷點續傳**：翻譯前建立領域專有名詞詞彙表（Glossary），並透過本機 SQLite（`~/.agy-translate/state.db`）保存章節進度、遙測與翻譯快取。

## 安裝與取得方式

### 方式 A：直接下載單一可執行檔（GitHub Releases — 免安裝 Python / `uv`）

不需設定任何 Python 開發環境，請直接前往 [**GitHub Releases**](https://github.com/sun92122/agy-translate/releases) 下載對應作業系統的檔案：

| 作業系統 | 檔案名稱 | 啟動方式 |
| :--- | :--- | :--- |
| **macOS (Apple Silicon `arm64`)** | `agy-translate-macos-arm64.zip` | 解壓縮後直接點擊執行 `agy-translate` |
| **Windows (`x64`)** | `agy-translate-windows-x64.exe` | 直接雙擊執行 `agy-translate-windows-x64.exe` |
| **Linux (`x64`)** | `agy-translate-linux-x64` | 執行 `chmod +x agy-translate-linux-x64 && ./agy-translate-linux-x64` |

雙擊啟動後會自動尋找可用連接埠（預設 `http://127.0.0.1:8765`）並自動開啟瀏覽器；網頁上方內建 **Antigravity（`agy`）環境設定引導精靈**，可依照系統顯示對應安裝指令並一鍵註冊本機 MCP Server。

> [!WARNING]
> **未簽章安全性警告說明（第一次開啟必讀）**
> 由於個人開源發布檔尚未購買 Apple Developer / Microsoft Authenticode 程式碼簽章憑證，首次開啟時系統可能會跳出安全提醒：
> - **macOS（Gatekeeper）**：可能會顯示「*無法驗證開發者*」或「*無法打開*」。請對 `agy-translate` **按右鍵 → 打開**（若出現對話框再點選「打開」），或在終端機執行 `xattr -dr com.apple.quarantine ./agy-translate` 解除隔離屬性後再開啟。
> - **Windows（SmartScreen）**：可能會顯示「*Windows 已保護您的電腦*」。請點擊「**其他資訊**」→「**仍要執行**」。
> - **檔案驗證**：每次 Release 皆附帶 `SHA256SUMS.txt` 供驗證下載檔案完整性。

---

### 方式 B：從原始碼搭配 `uv` 執行（開發者用法）

環境需求：
- **Python** 3.11 以上（建議搭配 [`uv`](https://docs.astral.sh/uv/) 管理環境）
- 已安裝並完成本機登入的 **Google Antigravity CLI（`agy`）**
- macOS、Linux 或 Windows（WSL2）

#### 步驟 1：安裝 Google Antigravity CLI（`agy`）

請依作業系統安裝官方 **Google Antigravity CLI**（[antigravity.google](https://antigravity.google)）：

- **macOS / Linux**：
  ```bash
  curl -fsSL https://antigravity.google/cli/install.sh | bash
  ```
  *（macOS 亦可透過 Homebrew Cask 安裝）*：
  ```bash
  brew install --cask antigravity-cli
  ```

- **Windows（PowerShell）**：
  ```powershell
  irm https://antigravity.google/cli/install.ps1 | iex
  ```

- **Windows（CMD）**：
  ```cmd
  curl -fsSL https://antigravity.google/cli/install.cmd -o install.cmd && install.cmd && del install.cmd
  ```

安裝完成後檢查版本，並於首次執行時完成 Google 帳號登入與工作區驗證：

```bash
agy --version
agy
```

#### 步驟 2：安裝 `agy-translate`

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

#### 步驟 3：註冊本機 MCP Server

執行以下指令將 `agy-translate` 註冊至 `agy`（啟動 Web UI 後亦可直接點擊右上角「**註冊 MCP**」按鈕完成）：

```bash
uv run agy-translate setup --register
```

該設定透過 `agy mcp add` 註冊，且權限僅針對五個本機工具放行（`inspect_pdf`、`extract_ir_and_outline`、`get_section_chunks`、`save_translated_section`、`render_translated_pdf`）。切勿在正式環境使用全域略過權限檢查的旗標。

## 快速開始 — 本機 Web UI（推薦主流用法）

啟動本機 Web UI 伺服器：

```bash
uv run agy-translate web --port 8765
# 或在啟動後自動開啟瀏覽器：
uv run agy-translate web --port 8765 --open
```

在互動式終端機啟動後，可直接輸入單鍵快捷指令控制後端（若需停用可加上 `--no-shortcuts`）：
- `o` — 在預設瀏覽器中開啟 Web UI
- `s` — 顯示目前執行中任務數與近期任務狀態表
- `u` — 重新顯示本機與區域網路網址
- `c` — 清除終端機畫面並重印橫幅
- `h` — 顯示快捷鍵說明表
- `q` — 帶 `[y/N]` 確認的終止指令（若有任務正在執行會主動提醒）

於瀏覽器開啟 **`http://127.0.0.1:8765`**：

1. **確認連線狀態**：檢查上方狀態列是否顯示 `agy` 版本與 `MCP：已註冊`（若尚未註冊可直接點選「註冊 MCP」），並依需求切換深淺主題或介面語言。
2. **匯入論文**：拖曳單份或多份本機 PDF 至佇列，或切換至「**arXiv ID / 網址**」直接抓取論文。
3. **設定輸出選項**：選擇目標語言（預設 `zh-TW`）與輸出模式（預設推薦 **分別輸出單語與雙語（建議）**；展開「進階設定」可覆寫模型、推理強度、頁碼範圍與圖表／參考文獻開關）。
4. **執行任務**：點擊「**僅預檢**」可零額度檢查文件語言與頁數；點擊「**開始翻譯**」即由 `agy` 自動完成翻譯與渲染。
5. **監控、比對與下載**：於「**agy 即時主控台與日誌**」與「**章節內容與術語表**」追蹤進度；於「**PDF 預覽與對照**」（或**劇院模式**）左右同步滾動比較原文與譯文，最後點擊「**下載單語 PDF**」或「**下載雙語 PDF**」儲存檔案。

## CLI 指令用法（自動化與批次腳本）

若需批次處理資料夾或串接 Zotero 書庫，可使用終端機指令：

```bash
# 事前預檢（本機執行、不消耗額度）
uv run agy-translate inspect path/to/paper.pdf --target-lang zh-TW

# 透過 `agy` 執行翻譯
uv run agy-translate translate path/to/paper.pdf --target-lang zh-TW --output-mode both
uv run agy-translate translate path/to/paper.pdf -t zh-TW -m both --pages 1-3 --no-translate-captions -o ./output

# 直接以 arXiv 編號或連結下載並翻譯
uv run agy-translate arxiv 1706.03762 --target-lang zh-TW --output-mode both

# 批次翻譯整個資料夾內的論文（自動跳過已是目標語言的文件，遭遇額度上限時安全停止）
uv run agy-translate batch ./papers --recursive --target-lang zh-TW --output-dir ./translated

# 查詢並翻譯本機 Zotero 文獻庫中的 PDF 附件
uv run agy-translate zotero list --collection "LLM-Papers"
uv run agy-translate zotero translate --key ATTKEY01 --target-lang zh-TW

# 查看任務進度與斷點續傳
uv run agy-translate status
uv run agy-translate --resume <job_id>
```

切換至選用企業級 SDK 後端（需先安裝 `--extra enterprise`）：

```bash
uv run agy-translate translate path/to/paper.pdf --backend sdk
```

## 相關文件

- [AGENTS.md](../AGENTS.md) — AI 代理協作規範、Antigravity 條款紅線與測試標準
- [ARCHITECTURE.md](ARCHITECTURE.md) — 系統架構、混合式 PDF 處理管線與狀態持久化設計
- [MCP_SPEC.md](MCP_SPEC.md) — 5 個本機 MCP 工具的完整 JSON 輸入輸出規格
- [paper-translator/SKILL.md](../.gemini/skills/paper-translator/SKILL.md) — 供 `agy` 載入的論文翻譯標準工作流

## 專案與授權

- **GitHub**：[https://github.com/sun92122/agy-translate](https://github.com/sun92122/agy-translate)
- **Antigravity 官方網站**：[https://antigravity.google](https://antigravity.google)
- **授權條款**：採用 [MIT License](../LICENSE)。

> **服務條款提醒**：本工具設計用於個人本機環境搭配合法登入的官方 Antigravity CLI（`agy`）執行。請勿分享個人 Antigravity 憑證，或將個人訂閱方案部署為多人共用的線上服務。
