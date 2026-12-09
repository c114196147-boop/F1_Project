<!-- BTM-README-V78 -->
<p align="center"><img src="docs/btm/cover.svg" alt="BEYOND THE MACHINE — F1 Data Warehouse 2023–2025" width="100%"></p>

<h1 align="center">BEYOND THE MACHINE</h1>
<p align="center"><b>F1 車手競爭力與賽事策略大數據分析系統</b><br>大數據倉儲期末專題 · Group 05 · V7.8</p>
<p align="center"><code>PYTHON</code> · <code>SQLITE</code> · <code>PANDAS</code> · <code>HTML / CSS / JS</code> · <code>STREAMLIT</code></p>

---

## 01 / Project Overview｜專題概述

F1 的賽事結果同時受到車手、賽車性能、輪胎策略、進站與賽道條件影響。本專題整合 2023–2025 年歷史賽事資料，建立可重建的 SQLite 資料倉儲，並透過自訂 Driver Performance Index（DPI）及互動式儀表板，從不同角度觀察車手相對競爭力與賽事策略。DPI 並非官方排名，也不代表已完全排除車輛影響。

## 02 / Data Overview｜資料規模

| 賽事年度 | Grand Prix | 符合 DPI 資格的車手數 |
|:---:|---:|---:|
| 2023 | 22 | 20 |
| 2024 | 24 | 20 |
| 2025 | 24 | 20 |
| **合計** | **70** | **60 筆車手年度評分** |

| Warehouse | Records |
|:---|---:|
| 跨年度不同車手 | 28 |
| 賽事－車手結果 | 1,398 |
| 原始圈速紀錄 | 77,373 |
| 篩選後分析圈速 | 56,829 |
| SQLite 資料表 | 13 |

以上為既有資料及 V7.8 驗收結果；非即時賽事統計。60 筆年度評分不等於 60 位不同車手。

## 03 / Dashboard｜互動式儀表板

| 模組 | 功能 |
|:---|:---|
| 01 車手排名 | 賽季 DPI 排名、自訂權重與積分排名對照 |
| 02 車手比較 | 比較各車手的五項表現指標 |
| 03 單場賽事 | 賽事資料、圈速與輪胎使用策略 |
| 04 輪胎與進站 | 輪胎 stint 分析及依來源區分的進站統計 |
| 05 資料與方法 | 資料倉儲概況、品質檢核與研究方法 |

使用 `python main.py --web` 產生本機 HTML 網頁。車手照片及賽道圖依快取或網路資源取得情況顯示；本 repository 不包含完整外部圖片快取。

## 04 / System Architecture｜系統架構

![System architecture](docs/btm/01_system_architecture.png)

## 05 / Data Warehouse｜ETL 與資料倉儲

依序進行資料擷取、格式標準化、資料載入、分析與視覺化。保留原始資料及處理稽核紀錄，便於追溯來源。

![ETL flow](docs/btm/02_etl_flow.png)

<details><summary><b>SQLite ER Diagram｜展開資料庫關聯圖</b></summary>

![SQLite ER diagram](docs/btm/03_sqlite_erd.png)

此圖呈現邏輯關係與節選欄位；不表示 SQLite 已宣告所有外鍵。

</details>

## 06 / DPI Model｜車手競爭力模型

| 指標 | 預設權重 | 評估方式 |
|:---|---:|:---|
| Qualifying | 25% | 排位賽隊友勝率 |
| Race | 25% | 正賽隊友勝率 |
| Pace | 20% | 相對隊友圈速表現 |
| Consistency | 15% | 圈速穩定性 |
| Position Gain | 15% | 正賽追位表現 |

五項指標皆至少具備五場有效資料才納入年度 DPI 排名。排位與正賽採隊友勝率；其餘三項採賽季內相對排名分數。權重為研究設定，儀表板提供調整功能。

![DPI model](docs/btm/04_dpi_model.png)

## 07 / Key Findings｜分析成果

依既有分析 CSV 的預設權重結果：

| 年度 | DPI 排名第一 | DPI 分數 | Grand Prix 積分排名（不含 Sprint） |
|:---:|:---|---:|---:|
| 2023 | Fernando Alonso | 82.41 | 4 |
| 2024 | Max Verstappen | 83.17 | 1 |
| 2025 | Max Verstappen | 83.42 | 2 |

此結果說明 DPI 與積分排名反映的評估面向不同；不能據此推論純粹車手能力或因果關係。

<details><summary><b>分析圖表｜展開 DPI、積分與輪胎策略圖</b></summary>

![DPI ranking](analysis/charts/dpi_ranking.png)
![Points vs DPI](analysis/charts/points_vs_dpi.png)
![Tyre stint slopes](analysis/charts/tyre_stint_slopes.png)

</details>

## 08 / Repository Structure｜專案結構

```text
F1_Project/
├── main.py                  # 系統入口、儀表板與檢核
├── data_collector.py        # 資料擷取
├── data_processor.py        # ETL 與 SQLite
├── data_analysis.py         # DPI、策略分析與圖表
├── F1_phase1_check.py       # 資料擷取檢核
├── repair_pit_2023.py       # 2023 歷史進站資料修復
├── data/                    # 原始資料
├── database/                # SQLite 與處理成果
├── analysis/                # 分析 CSV、統計圖表
├── docs/btm/                # 專題封面、技術架構圖
├── requirements.txt         # Python 套件
├── development_log.md       # 開發紀錄
├── prompt_log.md            # 提示詞紀錄
└── README.md
```

## 09 / Getting Started｜執行方式

下載或 clone 此 repository 後，在專案根目錄執行。私人 repository 需要先取得存取權限。

```bash
python -m pip install -r requirements.txt
python main.py --check
python main.py --web
```

`--check` 用於檢查資料庫與分析輸出；`--web` 產生 `BTM_dashboard.html` 並開啟瀏覽器。

備用 Streamlit 介面：

```bash
python -m streamlit run main.py
```

從既有原始資料重建（會重新產生資料庫及分析成果）：

```bash
python main.py --rebuild
```

## 10 / Data Sources & Limitations｜資料來源與限制

- [Formula 1](https://www.formula1.com/en/results/2025/races)：官方賽事結果。
- [OpenF1](https://openf1.org/docs/)：歷史圈速、輪胎、天氣、進站與賽事控制等資料。
- [Jolpica F1](https://github.com/jolpica/jolpica-f1)：歷史賽事、排位與部分進站資料補充。
- 2023 年前六場進站資料使用 Jolpica 補充；不同資料來源的時間定義不應混合比較。
- 圈速篩選會排除部分進出站及安全車等異常情境，並非精確的全程綠旗辨識。
- 本系統為課堂研究，不是 F1 官方產品或即時計時服務。外部資料與圖片的使用、分享須遵守來源授權。

## 11 / Development & Collaboration｜協作紀錄

- [Development Log](development_log.md)
- [Prompt Log](prompt_log.md)

---

## 12 / Original Project Notes｜原始專案說明

# F1_Project
F1 Project - Data Analysis
