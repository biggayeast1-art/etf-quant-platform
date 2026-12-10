# 3-1 查證：台灣投資人投資美股的三種途徑

查證日期：2026-12-10（由 Claude 在對話中以網路搜尋查證；同日第二、三輪補上一手來源）

**3-4 之前要補一手來源的項目（只影響頁面說明，不影響回測數字）**：00646 基金層級扣 30%（公開說明書）、遺產稅的資產所在地判斷（IRC §2104、§2105）、二代健保（健保署）、台灣 ETF 價差免稅（所得稅法第 4 條之 1）、VOO／SPY 費用率（發行商官網）、愛爾蘭端對非居民不扣稅（Revenue）。

來源等級：**[一手]** = 政府機關、法規、基金發行商官網；**[二手]** = 新聞、財經媒體、券商行銷文；**[論壇]** = 網友討論。結論性的數字以一手來源為準，只有二手來源的標「待確認」。
用途：3-2 擴充引擎與回測的依據。實作時以本文件為準；標示「待確認」的項目，實作前要再確認或做成參數。

> 稅務規定會改變，本文件不是稅務建議。凡是影響結論的數字，程式中一律做成參數，預設值引用本文件。

---

## 0. 三種途徑一覽

| | (1) 美國註冊 ETF | (2) 台灣掛牌、投資美股的 ETF | (3) 愛爾蘭註冊 UCITS ETF |
|---|---|---|---|
| 代表標的 | SPY、VOO、IVV | 00646 元大 S&P500 | CSPX（累積型）、VUSD（配息型） |
| 購買管道 | 複委託、海外券商 | 台股證券帳戶 | 海外券商（如 IBKR）、少數複委託（倫敦市場） |
| 計價／交易 | 美元／美國交易日 | 新台幣／台灣交易日 | 倫敦交易所同時有美元（CSPX）與英鎊（CSP1）兩條交易線；本專案用美元的 CSPX／倫敦交易日 |
| 美國股息預扣稅 | 30%（投資人層級） | 30%（基金層級） | 15%（基金層級） |
| 內扣費用 | 約 0.03%～0.09% | 0.36%（經理費 0.30% + 保管費 0.06%，依規模級距） | 0.07% |
| 配息 | 季配 | 00646 至今未配息 | CSPX 累積型不配息；VUSD 季配 |
| 美國遺產稅（非居民） | 有風險（屬美國資產） | 無（台灣基金） | 無（愛爾蘭基金，一般不屬美國資產） |
| 二代健保補充保費 | 不適用 | 有配息且屬國內股利時才可能適用；00646 不配息 | 不適用 |
| 台灣所得稅 | 海外所得（最低稅負制） | 價差免稅；賣出課證交稅 | 海外所得（最低稅負制） |

---

## 1. 美國股息預扣稅

### 1-1 現況：30%（台灣居民，無租稅協定）
- 對外國人的美國來源股利等所得，法定扣繳率 30%（有租稅協定才可降低）。
  - [一手] IRS Withholding on specific income https://www.irs.gov/individuals/international-taxpayers/withholding-on-specific-income ；IRS Publication 515（2026 年版）https://www.irs.gov/pub/irs-prior/p515--2026.pdf
  - [一手] IRS 租稅協定國家清單 Table 3（索引頁 https://www.irs.gov/individuals/international-taxpayers/tax-treaty-tables ），台灣不在清單上
- 台灣與美國目前沒有租稅協定，台灣居民的美國股利按 30% 扣繳。[二手] 補充說明：
  - 來源：中央社報導（2023）https://www.cna.com.tw/news/aopl/202306010013.aspx ；工商時報 https://ctee.com.tw/news/policy/857361.html
- 立法進度（台美類租稅協定法案，H.R. 33／S. 199「United States-Taiwan Expedited Double-Tax Relief Act」）：
  - 眾議院 2025-01 以 423 比 1 通過。來源：RSM https://rsmus.com/insights/tax-alerts/2025/house-passes-us-taiwan-double-tax-relief-act.html
  - 截至 2026-11-17，美國商會等團體仍在敦促參議院於年內通過，代表尚未完成立法。來源：U.S. Chamber 聯署信 https://www.uschamber.com/taxes/u-s-chamber-others-urge-senate-passage-of-u-s-taiwan-double-tax-relief
  - 即使通過，也要財政部認證台灣提供對等優惠後才生效。來源：Bloomberg Law https://news.bloomberglaw.com/daily-labor-report/limits-in-us-taiwan-tax-relief-bill-differ-from-a-typical-treaty
- 實作含意：預設 30%；稅率維持參數化，報告加一組「若法案生效、稅率降為 15%／10%」的情境（稅率數字為法案預期，實際以生效條文為準，待確認）。

### 1-2 債券 ETF 的利息相關配息（QII）
- 美國對非居民的「合格利息所得」有免稅規定；透過複委託買 TLT、IEF 等，國內券商多提供隔年退稅機制，但依各券商與基金組成而定。
  - 來源：經濟日報／華南永昌證券 https://money.udn.com/money/story/5607/9514196
- 實作含意：維持「依代號覆寫稅率」的設計；預設保守 30%，另跑「債券 ETF 0%」情境（2-4 已有）。

### 1-3 台灣掛牌 ETF（00646）
- 美國公司配息給台灣投信時，同樣在源頭扣 30%；不論 ETF 是否對投資人配息，都會反映在淨值。
  - 來源：https://uptogo.com.tw/?p=1776047 （次要來源；原理與 1-1 一致）
- 實作含意：00646 的價格資料已反映這筆稅與內扣費用，回測不需另外扣（避免重複計算）。

### 1-4 愛爾蘭註冊 ETF
- 美愛租稅協定的一般股利扣繳稅率為 15%。
  - [一手] IRS 租稅協定表 Table 1：https://www.irs.gov/pub/irs-lbi/tax-treaty-table-1.pdf （索引頁 https://www.irs.gov/individuals/international-taxpayers/tax-treaty-tables）
  - [二手，整理自 IRS Table 1] PwC Worldwide Tax Summaries：Ireland 一般股利 15%。https://taxsummaries.pwc.com/united-states/corporate/withholding-taxes
- 適用條件：基金本身須符合協定的居民資格與利益限制條款（LOB）。愛爾蘭 UCITS 基金實務上普遍適用 15%，但這是基金層級的條件，投資人無法自行確認；以基金年報揭露的實際扣繳為準（**待確認**：之後可查 iShares 年報）。
- 愛爾蘭對非愛爾蘭居民投資人的配息不再扣稅：[二手] CMoney https://www.cmoney.tw/notes/note-detail.aspx?nid=361978 （**待確認**：一手來源為愛爾蘭稅務局 Revenue 對投資基金的規定）。
- 實作含意：CSPX 價格已反映 15% 稅與內扣費用，回測不需另外扣；VUSD（配息型）投資人層級不再扣稅。

---

## 2. 內扣費用（已反映在價格中，回測不另外扣）

| 標的 | 費用率 | 來源 | 狀態 |
|---|---|---|---|
| VOO／IVV | 0.03% | [二手] https://moneymate.space/uk-etf/ | 二手（不進計算，已在價格中；放上網站前改查發行商官網） |
| SPY | 約 0.09% | [二手] https://uptogo.com.tw/財經/cspx一股多少？/ | 二手（同上） |
| CSPX | 0.07%；愛爾蘭註冊；累積型；基準貨幣美元；2010-05 成立 | [一手] iShares 官網 https://www.ishares.com/uk/individual/en/products/253743/ishares-sp-500-b-ucits-etf-acc-fund | 已確認 |
| 00646 | 經理費依規模級距：逾 50 億 0.30%；保管費：逾 200 億 0.06% → 目前規模約 430 億元，合計 0.36% | [一手] 元大投信 https://www.yuantaetfs.com/product/detail/00646/Basic_information ；規模：[一手] 證交所 https://www.twse.com.tw/zh/ETFortune/etfInfo/00646 | 已確認（先前二手來源的 0.21% 有誤） |

- 00646 實際追蹤差距：近三年年化約 −0.48%（來源：口袋學堂，同上）；另有來源估長期約 −1.1%（含 30% 股息稅），數字差異大，**待確認**，回測直接用價格資料即可，不採用這些估計。

---

## 3. 美國遺產稅（非美國居民）

- 非美國居民持有的美國資產（含美國註冊 ETF）超過 6 萬美元，須申報遺產稅（Form 706-NA），稅率 18%～40%。
  - 來源：IRS https://www.irs.gov/individuals/international-taxpayers/some-nonresidents-with-u-s-assets-must-file-estate-tax-returns ；Bloomberg Tax https://news.bloombergtax.com/daily-tax-report-international/foreign-residents-must-consider-us-estate-tax-when-they-invest
- 美國註冊 ETF 一般視為美國資產；判斷依據是基金的註冊地，不是掛牌交易所。愛爾蘭註冊 ETF 一般不屬美國資產。
  - 來源：https://www.taxesforexpats.com/articles/non-us-citizens/nonresident-alien-estate-tax-exemption-us-situs-assets.html ；https://www.indmoney.com/learn/ucits/us-estate-tax-on-etfs-for-indian-investors
- 實作含意：遺產稅不是報酬的一部分（只在身故時發生），**不放進回測報酬**；在比較頁用文字與「超過 6 萬美元的持有金額」提示說明。

---

## 4. 台灣端的稅與費用

### 4-1 海外所得（途徑 1、3）
- 同一申報戶全年海外所得達 100 萬元，全數計入基本所得額；基本所得額超過 750 萬元才計算基本稅額（超過部分 20%），再與一般所得稅比較。
  - 來源：財政部稅務入口網 https://www.etax.nat.gov.tw/etwmain/tax-info/understanding/tax-saving-manual/national/individual-income-tax/6xKrvGR ；經濟日報 https://udn.com/news/story/7243/9367169
- 實作含意：一般投資人多半不會觸及，回測預設不計；文件說明門檻。

### 4-2 二代健保補充保費
- 複委託取得的美股股利不屬補充保費範圍；台股 ETF 的國內股利配息單筆達 2 萬元課 2.11%。
  - 來源：時報資訊／華南永昌證券 https://wantrich.chinatimes.com/news/20260519900223-420501
- 修法動向：衛福部規劃改為「年度累計超過 2 萬元」即課徵，最快 2027 年上路（**待確認**，尚未定案）。
  - 來源：今周刊 https://www.businesstoday.com.tw/article/category/183013/post/202511060026/
- 實作含意：00646 不配息，不受影響；途徑比較預設不計。

### 4-3 台灣掛牌 ETF（途徑 2）
- 賣出價差不課所得稅，但賣出時課證券交易稅（債券 ETF 除外）。配息依來源分類：海外來源適用最低稅負制門檻。
  - 來源：鉅亨網 https://news.cnyes.com/news/id/6456154
- 證券交易稅：股票型 ETF（受益憑證）賣出課 0.1%。
  - [一手] 證券交易稅條例 https://law.moj.gov.tw/LawClass/LawAll.aspx?pcode=G0340078 （第 2 條：公司股票 3‰、其他有價證券 1‰）；[二手] 時報資訊 https://wantrich.chinatimes.com/news/20251209900388-420101
  - 只有債券 ETF 停徵（行政院 2026-10-01 通過延長至 2036 年的草案，尚待立法院通過），與 S&P 500 ETF 無關。[一手] 行政院 https://www.ey.gov.tw/Page/9277F759E41CCD91//4d7b8a90-f834-4035-ab54-7728b91f243b
- 台股手續費：牌告 0.1425%，買賣都收，多數券商有折扣。[二手] 同上時報資訊；做成參數（預設值見 3-2 設計）。

---

## 5. 交易成本與購買管道

- 美國掛牌（途徑 1）：[二手] 2026 年多家券商複委託 0.06%～0.1% 且免低消，優惠多到 2026-12-31（**到期後費率待確認**；回測另跑保守情境）。
  - 來源：工商時報（2026-11-25）https://www.ctee.com.tw/news/20261125701041-430201
- 倫敦掛牌（途徑 3）：
  - IBKR 約 0.05%；台灣複委託可買倫敦市場的券商較少，網友回報牌告約 0.6%、可議價；複委託買歐洲 ETF 常有每筆 15～30 美元的最低收費（**待確認**：以券商公告為準）。
    - 來源：PTT Foreign_Inv https://www.ptt.cc/bbs/Foreign_Inv/M.1777013346.A.C9A.html （論壇，僅供參考）；https://uptogo.com.tw/商業/cspx哪裏買？/
  - 英國印花稅：依 SI 2014/911（Stamp Duty and SDRT (Exchange Traded Funds) (Exemption) Regulations 2014），ETF 單位的轉讓免 SDRT（第 3 條）與 Stamp Duty（第 4 條），條件是符合第 5 條的 ETF 定義。
    - [一手] HMRC Stamp Taxes on Shares Manual STSM101065 https://www.gov.uk/hmrc-internal-manuals/stamp-taxes-shares-manual/stsm101065 ；ETF 定義 STSM101060 https://gov.uk/hmrc-internal-manuals/stamp-taxes-shares-manual/stsm101060
    - 適用條件：CSPX 是否符合第 5 條定義，屬基金層級事實（指數型 UCITS ETF，一般符合）；回測預設 0，保留「0.5%」敏感度情境。
  - 用海外券商（IBKR）還有國際匯款費用，需另外估計（**待確認**）。
- 台灣掛牌（途徑 2）：新台幣交易，無換匯成本；費用見 4-3。

---

## 6. 對 3-2 實作的結論

1. **價格資料已含基金層級的稅與內扣費用**：00646（台灣）、CSPX（愛爾蘭）的價格已經扣過 30%／15% 的美國股息稅和內扣費用，引擎不可再扣一次。途徑 1 維持現有做法（投資人層級扣 30%）。
2. **需要擴充引擎**：台幣計價資產（00646：不需換匯、台灣交易日）、倫敦掛牌資產（CSPX：美元計價、倫敦交易日）。
3. **最乾淨的比較**：同為 S&P 500，比較 SPY／VOO（途徑 1）、00646（途徑 2）、CSPX（途徑 3）在相同期間、相同新台幣現金流下的報酬，以及各自的交易成本。資料共同期間受 00646（2015-12 成立）限制，約 10 年。
4. **不進報酬、但要在頁面說明的**：美國遺產稅、最低稅負制門檻、二代健保。
5. **待確認清單**：倫敦市場的複委託收費、國際匯款費、法案若生效後的稅率、愛爾蘭端對非居民不扣稅的一手來源、基金年報的實際扣繳。00646 費用與台股證交稅已用一手來源確認。
6. **建議變成回測參數的規定**：股息預扣稅（依途徑與代號）、各途徑的手續費（費率／最低／上限／固定）、台股證交稅 0.1%、換匯價差（途徑 2 不需換匯）、國際匯款費（途徑 3 用海外券商時）。內扣費用與基金層級的股利稅**不是參數**，已在價格中。
