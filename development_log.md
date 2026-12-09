
# F1_Project 開發紀錄

## 專題基本資訊
- 專題名稱：F1_Project
- 開發語言：Python 3.14.3

## 開發環境
- Python 3.14.3
- pip 25.3
- VS Code
- pandas
- numpy
- matplotlib

## 開發進度

### 2026/12/09
- 完成 Python 安裝
- 確認 pip 正常運作
- 安裝 VS Code
- 安裝 Python 擴充功能
- 安裝資料分析套件
- 建立 F1_Project 資料夾
- 建立 GitHub Repository

---

<!-- BTM-DEVELOPMENT-SUPPLEMENT-20261210 -->

# BEYOND THE MACHINE | Engineering Development Log

**大數據倉儲期末專題 · Group 05 · V7.8**  
研究主題：F1 車手競爭力與賽事策略大數據分析系統  
整理日期：2026-12-10（臺灣時間）

以下依開發順序整理各階段的實作內容、問題處理及測試結果。AI 使用紀錄另見 [Prompt Log](prompt_log.md)。

## 01 / Development Milestones｜開發里程碑

| 階段 | 工作內容與技術決策 | 產出／驗證 |
|---|---|---|
| 01 需求分析 | 以 F1 車手相對競爭力與賽事策略為核心，範圍限定 2023–2025 年 Grand Prix，不含 Sprint 分析排名。規劃主程式與三支副程式。 | 研究方向、分析需求與模組分工 |
| 02 資料擷取 | 整合 Formula 1 官方結果、OpenF1 歷史資料、Jolpica F1 補充資料；以 Requests、BeautifulSoup 等工具取得與解析，保留原始資料及稽核紀錄。 | `data_collector.py`、`data/raw/`、`F1_phase1_check.py`；70 場賽事資料 |
| 03 資料品質與修復 | 發現 2023 年前六場 OpenF1 進站資料缺漏，使用 Jolpica 補充，保留來源欄位；2023 第 15 場 Stroll DNS 為賽事狀態，不當作一般完賽資料。 | `repair_pit_2023.py`；不同進站時間定義分開處理 |
| 04 ETL 與資料倉儲 | 以 Pandas 清理、轉型、去重、跨來源合併，建立賽事、車手、車隊等維度與事實資料；以 SQLite 儲存及稽核。 | `data_processor.py`、`database/f1_warehouse.db`；13 張表、1 個 View（專題紀錄） |
| 05 指標與分析 | 建立 DPI 五項指標，以賽事隊友配對、相對圈速、穩定性與追位分析；最低有效場次限制；輪胎 stint、進站與積分對照分析。 | `data_analysis.py`、`analysis/`，六份 CSV 與五張圖表 |
| 06 初版儀表板 | 建立查詢與互動視覺化，逐步改為全頁瀏覽器介面；保留 Streamlit 選項。 | `main.py`，支援 `--web`、`--check`、`--rebuild` |
| 07 UI／UX 迭代 | 依實際畫面回饋改善車隊色彩辨識、頂部裁切、資訊層級、操作配置及動畫。以先前網頁作品作為設計參考。 | V2–V7 系列開發產物；最終採 BTM 黑底、紅色與青色科技視覺 |
| 08 圖像與在地化 | 單場賽事加入賽道圖及中文名稱；改善低解析圖像、車手肖像缺漏與年度車隊對應。V7.1–V7.8 多次修正。 | V7.8 `main.py`、HTML 預覽；外部資源未保證在所有環境均可取得 |
| 09 系統驗收 | 以既有原始資料重建資料倉儲及分析，驗證 Python 語法、SQLite 完整性、跨年度有效車手與 HTML 匯出。 | 隔離環境實際測試紀錄，見第 4 節及附件 |
| 10 GitHub 協作 | 組員建立共同私人 repository；本組安裝 Git、設定身分、clone、建立 feature 分支、分批 commit/push、提出 PR。 | 四筆功能與文件提交；PR #1 |
| 11 文件與展示 | 建立依賴清單、README、封面、系統架構圖、ETL 圖、ERD、DPI 模型圖；保留原有 README。 | `requirements.txt`、`docs/btm/`、`README.md`；首頁截圖確認封面正常 |
| 12 合併與整理 | PR 畫面顯示 Ready to merge；完成合併及同步操作，並檢視 README 首頁。 | 正式版本驗收與紀錄整理；仍需跨電腦測試及授權確認 |

## 02 / Architecture & Methodology｜模組與方法

| 模組 | 責任 |
|---|---|
| `main.py` | 系統入口、資料查詢、互動網頁、Streamlit 備用介面、完整性檢核及重建指令 |
| `data_collector.py` | 多來源資料擷取、原始資料保存及稽核 |
| `data_processor.py` | ETL、資料標準化與 SQLite 資料倉儲建置 |
| `data_analysis.py` | DPI、隊友比較、輪胎與進站分析、統計圖表 |
| `F1_phase1_check.py`、`repair_pit_2023.py` | 資料擷取檢查與歷史進站資料修復（輔助工具） |

DPI 預設權重：排位 25%、正賽 25%、圈速 20%、穩定性 15%、追位 15%。五項指標均至少五場有效資料才具備年度評分資格。排位及正賽採隊友勝率，其他三項採賽季內相對排名分數。DPI 為研究模型而非官方排名，不能宣稱完全排除車輛或策略影響。

## 03 / Data Coverage & Quality｜資料規模與品質

| 項目 | 結果 |
|---|---:|
| 2023／2024／2025 Grand Prix | 22／24／24 |
| 總場次 | 70 |
| 原始來源資料列（開發紀錄） | 106,923 |
| 不同車手 | 28 |
| 賽事－車手結果 | 1,398 |
| 原始圈速 | 77,373 |
| 分析圈速 | 56,829 |
| 圈速保留率（依上述筆數計算） | 73.45% |
| SQLite 實體資料表 | 13 |
| 各年符合 DPI 資格車手 | 20／20／20 |

分析圈速篩選考量進出站、輪胎與賽事控制等條件；安全車等情境採保守遮罩，並非精確綠旗辨識。資料總列數是開發階段統計口徑，不能與單一 SQLite 資料表筆數直接相加比較。

## 04 / Validation & Evidence｜測試與驗證

測試附件：[BTM_V78_test_log.txt](docs/btm/BTM_V78_test_log.txt)。該附件記錄 Python 3.13.5 隔離環境，以既有原始資料實際重建及驗證。本機操作環境為 Windows／VS Code；Git 操作及網頁畫面另有本機紀錄。

| 測試／指令 | 測試輸入 | 預期結果 | 實際結果 |
|---|---|---|---|
| `python -m py_compile main.py data_collector.py data_processor.py data_analysis.py` | 四支核心 Python 程式 | 無語法錯誤 | 隔離環境 PASS |
| `python main.py --rebuild` | 2023–2025 既有原始資料 | 重建 SQLite 與分析輸出 | 70 場讀取 PASS；13 表、77,373 原始圈速、56,829 分析圈速；六份 CSV、五張圖表；SYSTEM CHECK READY |
| `python main.py --check` | 重建後資料庫與分析成果 | 各年賽事數與有效車手、資料完整性正常 | 28 車手姓名；22／24／24 場；各年 20 位有效車手；預設與等權重 PASS；SYSTEM CHECK READY |
| SQLite 完整性與關聯 | SQLite 資料庫及車手關聯 | `integrity_check` 為 `ok`，主要關聯無未配對車手 | 隔離環境 `ok`；lap、stint、pit、metadata 未配對車手均為 0 |
| HTML 匯出 | 既有資料庫與分析輸出 | 可產生網頁及完整賽事 payload | 隔離環境離線匯出驗證 70 場、1,398 結果；本機網站亦已完成 |
| 權重及資料解析 | 零權重、HTML 解析 fixture、時間與缺欄位測試 | 不接受無效輸入 | 隔離環境 PASS |
| `git ls-files data/ database/ analysis/` | 版本管理資料夾 | 追蹤 1,526 檔案 | 本機終端機顯示 1,526 lines |
| README 渲染 | GitHub 專案首頁 | 封面及標題顯示 | GitHub 截圖確認上半部正常；下方所有架構圖仍未逐一核對 |
| 新環境安裝與執行 | 組員另一台電腦，`python -m pip install -r requirements.txt`、`python main.py --check`、`python main.py --web` | 安裝成功、檢核通過、網頁可開 | 尚待獨立驗收，不列為 PASS |
| 外部資源與即時 API | 網路、肖像／賽道資源 | 資源依可用性正常下載 | 本次隔離驗收未測試，授權亦待確認 |

## 05 / Version Control｜版本控制與協作

Repository：[F1_Project](https://github.com/c114196147-boop/F1_Project)（私人）。開發分支：`feature/btm-dashboard`；正式分支：`main`。

| Commit／事件 | 紀錄 |
|---|---|
| `fada188` | 原 main 歷史：Merge branch 'main' of repository |
| `b720841` | `feat: implement F1 data warehouse and BTM V7.8 dashboard`；實際新增三支副程式，679 行；主程式原已存在 |
| `c8a8c7e` | `feat: integrate historical F1 datasets, SQLite warehouse and V7.8 dashboard`；更新 main.py、資料庫、原始資料及分析成果；終端機確認遠端分支同步 |
| 第三筆提交（雜湊待由 git log 核對） | `build: add Python project dependencies` 為操作指示中的提交訊息；已回報完成 |
| 第四筆提交（雜湊待由 git log 核對） | `docs: design BTM project showcase and technical architecture` 為操作指示中的提交訊息；已回報完成 |
| PR #1 | `Release: BEYOND THE MACHINE V7.8`；截圖顯示 4 commits、1,540 files changed、+4,027,627／-8 行、Ready to merge、Checks 0（未設定自動測試） |
| Merge | 已回報完成；合併後 README 首頁截圖正常。正式 merge commit 雜湊未取得 |

協作過程完成 Git 環境建置、帳號存取驗證及終端機操作異常排查；以 `git status`、`git log` 與檔案清單核對提交及遠端同步狀態。未使用 force push。

## 06 / Contributions｜人員工作與 AI 協助

- 蔡霈嫻：負責研究方向、資料處理、程式與網站開發、介面設計、系統測試、GitHub 分支整合及 README 設計。開發過程使用 ChatGPT 協助撰寫程式、除錯及整理文件，並於本機執行及確認成果。
- 沈婉淇：共同專題成員，負責共同 Repository 建置、初版 README 與開發紀錄整理，以及書面報告。
- 共同工作：討論專題方向、整合程式與文件，並透過 GitHub 管理版本。

## 07 / Release Checklist｜待驗收與繳交

- 確認另一台電腦可從 GitHub 取得資料、安裝依賴及執行網頁。
- 核對 README 下方所有圖片、架構圖與分析連結。
- 核對外部資料與車手肖像、賽道圖的使用及再散布授權；目前私人 repository 不代表授權已取得。
- 核對書面報告與最終程式數據，並整理提示詞原文附錄。
- 確認老師可取得私人 repository 或完整 ZIP；依課程規範整理執行指令、測試輸入、預期及實際結果。
