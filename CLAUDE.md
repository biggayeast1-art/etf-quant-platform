# CLAUDE.md

## 專案簡介
美股 ETF 量化平台：ETF 篩選、策略回測、績效評估、台灣投資人的投資途徑比較與規劃工具，最後做成網站展示。
以「台灣投資人視角」為差異化：報酬以新台幣計算，納入匯率、手續費、股息預扣稅。
選做：機器學習（驗證是否勝過簡單規則）、比特幣（共用同一套回測與績效模組）。

## 關於我
- 財金系大四學生，懂財金理論，程式還在學習中。
- Python 程度：會 pandas 基本操作，沒寫過完整專案
- 用繁體中文跟我溝通；程式碼的變數與函式名稱用英文，註解可用中文。
- 這是作品集專案：寫完一段後，用幾句話解釋做了什麼、為什麼這樣設計，讓我學得會、面試講得出來。

## 技術選擇
- Python 3.11+，套件管理用 venv + requirements.txt
- 資料處理：pandas、numpy
- 網站（初期）：Streamlit
- 測試：pytest
- 新增套件前先跟我說明用途，不要隨意加依賴。

## 資料夾結構
- src/data/          資料抓取與清理
- src/screener/      ETF 篩選器
- src/backtest/      回測引擎
- src/ml/            機器學習（階段 4，選做）
- src/metrics/       績效指標
- src/routes/        台灣投資人的投資途徑比較（階段 3-2）
- src/research/      研究結果版本（snapshot）與結論檢查（claims）
- src/web/           網站用的計算（有單元測試，頁面只負責顯示）
- notebooks/         研究用筆記本
- tests/             測試
- app/               網站（Streamlit 多頁，app/views/ 為各頁）
- results/           研究結果固定版本（進 Git）
- docs/              計畫（PLAN.md）、研究紀錄（RESEARCH_LOG.md）、操作說明（USAGE.md）、查證文件
- data/              下載的資料（不進 Git）

## 常用指令
- 啟動虛擬環境：source .venv/bin/activate（Windows：.venv\Scripts\activate）
- 執行測試：pytest
- 啟動網站：streamlit run app/main.py
- 給我的 Windows 指令一律用 .venv\Scripts\python 開頭（我的電腦無法 activate）；新功能的指令補進 docs/USAGE.md 的表格。

## 金融計算規則（最重要）
- 回測不可有前視偏誤：任何時點的決策只能用「當時已知」的資料；訊號在 t 日收盤產生，最快 t+1 日成交。
- 價格用還原權值價格（adjusted close），或明確處理配息與分割。
- 回測一定要計入手續費與滑價，並可設定參數。
- 新台幣報酬用複利關係計算：(1 + 台幣報酬) = (1 + 美元報酬) × (1 + 匯率變動)，不可直接相加；美元報酬與匯率影響都要能分開顯示。
- 配息要考慮股息預扣稅，稅率做成可設定的參數，不要寫死。
- 每個策略都要和基準比較（預設 SPY 買進持有、定期定額）。
- 機器學習一律用滾動式驗證（walk-forward），不可用隨機切分的訓練/測試集；結果要和簡單規則策略比較。
- 績效指標（年化報酬、波動、Sharpe、Sortino、最大回撤、alpha/beta）都要有對應的單元測試，用手算得出答案的小資料驗證。

## 安全規則
- API 金鑰與密碼只放 .env，絕不寫進程式碼，也不能 commit。
- 不執行任何真實下單（本專案不做模擬交易，見 PLAN.md 階段 4）。
- data/、.env、.venv/ 必須在 .gitignore 裡。
- 執行 git reset --hard、git push --force、刪除檔案等不可逆的操作前，一定要先問我。

## 工作方式
- 開始新任務前先讀 docs/PLAN.md；需要某一步的細節時再查 docs/RESEARCH_LOG.md。
- 完成任務後在 PLAN.md 勾選，並用一兩句記錄新的設計決定；詳細結果、驗算過程與表格寫進 RESEARCH_LOG.md 對應的階段與步驟。
- 一次只做一個小步驟，完成並測試通過後再進行下一步。
- 修改既有模組前，先說明要改什麼。
- Commit 訊息用英文、簡短描述做了什麼（例如：add max drawdown calculation）。

## 目前進度
- 階段 1：資料層 + ETF 篩選器（已完成）
- 階段 2：回測引擎 + 績效評估 + 回測／研究網頁（已完成，2026-12-10）
- 階段 3：台灣投資人的投資途徑比較（複委託美股 ETF／台灣掛牌 ETF／UCITS ETF）、結果範圍規劃工具、介面重新設計、部署
- 階段 4：機器學習（選做）、比特幣（選做）；模擬交易不做
