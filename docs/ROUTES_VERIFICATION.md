# 3-1 查證：台灣投資人投資美股的三種途徑

查證日期：2026-12-10（由 Claude 在對話中以網路搜尋查證；同日第二、三輪補上一手來源）；2026-12-11 補一手來源（3-4 前）

**3-4 之前要補一手來源的項目（只影響頁面說明，不影響回測數字）**——2026-12-11 查證結果：

| 項目 | 結果 | 一手來源 |
|---|---|---|
| 遺產稅：課稅時點、6 萬美元的性質、資產所在地 | 已確認，**修正原本寫法**（見第 3 節） | 美國法典 26 U.S.C. §2001(c)、§2101～§2105、§6018；IRS Form 706-NA 說明 |
| 台灣 ETF 價差免稅 | 已確認 | 所得稅法第 4 條之 1 |
| 二代健保 | 已確認門檻（單次 2 萬元）與股利所得範圍；不進計算、網站未使用，費率不再查證 | 全民健康保險法第 31、33 條；全民健康保險扣取及繳納補充保險費辦法第 4 條 |
| VOO／SPY 費用率 | 已確認：VOO 0.03%、SPY 0.0945% | Vanguard、State Street 官網 |
| 愛爾蘭端對非居民不扣稅 | 已確認 | 愛爾蘭稅務局 Revenue Tax and Duty Manual Part 27-01A-02 |
| 00646 基金層級的股利稅 | 不另外查證：基金層級的股利稅已反映在淨值中，本專案以實測淨值落後 0.60 個百分點計算，不另外假設稅率（見 1-3） | 實測：src/routes/nav_gap.py（00646 淨值） |
| 最低稅負制 | 不進計算、網站未使用，不再查證（條文見 4-1） | 所得基本稅額條例第 12、13 條 |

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
| 美國股息預扣稅 | 30%（投資人層級） | 基金層級（已反映在淨值，本專案不另外假設稅率） | 15%（基金層級） |
| 內扣費用 | 約 0.03%～0.09% | 0.36%（經理費 0.30% + 保管費 0.06%，依規模級距） | 0.07% |
| 配息 | 季配 | 00646 至今未配息 | CSPX 累積型不配息；VUSD 季配 |
| 美國遺產稅（非居民） | 有風險（屬美國資產；身故時美國資產超過 6 萬美元須申報） | 無（台灣基金） | 無（愛爾蘭基金，一般不屬美國資產） |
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
- **基金層級的股利稅已反映在淨值中，本專案以實測淨值落後 0.60 個百分點計算，不另外假設稅率。**
  - 美國公司配息給台灣投信時在源頭扣稅，不論 ETF 是否對投資人配息，都反映在淨值（原理與 1-1 相同）。
    參考：https://uptogo.com.tw/?p=1776047 （二手）；公開說明書 https://www.yuantafunds.com/fund/download/1129標普500傘型-公開說明書.pdf
  - 0.60 的意思：00646 淨值（新台幣）比「VOO 扣 30% 股息稅再投入、換成新台幣」每年落後 0.60 個百分點
    （src/routes/nav_gap.py，2015-12-14～2026-11-27）。這個實測差距已經包含基金層級的稅、內扣費用與追蹤誤差，
    00646 實際被扣的稅率如果不是 30%，差異也已經在 0.60 裡，所以不需要、也不另外假設 00646 的稅率。
- 實作含意：3-2 的回測用 00646 實際價格（已反映稅與內扣費用），回測不另外扣（避免重複計算）；
  3-3 長年期的代理序列用「途徑 1 代理 − 0.60」。

### 1-4 愛爾蘭註冊 ETF
- 美愛租稅協定的一般股利扣繳稅率為 15%。
  - [一手] IRS 租稅協定表 Table 1：https://www.irs.gov/pub/irs-lbi/tax-treaty-table-1.pdf （索引頁 https://www.irs.gov/individuals/international-taxpayers/tax-treaty-tables）
  - [二手，整理自 IRS Table 1] PwC Worldwide Tax Summaries：Ireland 一般股利 15%。https://taxsummaries.pwc.com/united-states/corporate/withholding-taxes
- 適用條件：基金本身須符合協定的居民資格與利益限制條款（LOB）。愛爾蘭 UCITS 基金實務上普遍適用 15%，但這是基金層級的條件，投資人無法自行確認；以基金年報揭露的實際扣繳為準（**待確認**：之後可查 iShares 年報）。
- 愛爾蘭對非愛爾蘭居民投資人的配息不再扣稅：已用一手來源確認（2026-12-11）。
  - [一手] Revenue Tax and Duty Manual Part 27-01A-02「Investment Undertakings」（2026-01 更新）
    https://www.revenue.ie/en/tax-professionals/tdm/income-tax-capital-gains-tax-corporation-tax/part-27/27-01a-02.pdf
    - 4.2.3：單位存放在「認可結算系統」（recognised clearing system，文中舉例 ETF）時，任何交易都不需扣愛爾蘭的
      exit tax（依 TCA 1997 第 739B(1) 條 chargeable event 定義第 (III) 款）。在交易所買賣的 ETF 屬於這種情況。
    - 4.2.8：非居民投資人，只要基金在應稅事件前持有適當的「非居民聲明」，也不需扣稅。
  - [一手] ETF 的總覽 TDM Part 27-01A-03 https://www.revenue.ie/en/tax-professionals/tdm/income-tax-capital-gains-tax-corporation-tax/part-27/27-01a-03.pdf （2025-05 檢視）
  - [二手] CMoney https://www.cmoney.tw/notes/note-detail.aspx?nid=361978
- 實作含意：CSPX 價格已反映 15% 稅與內扣費用，回測不需另外扣；VUSD（配息型）投資人層級不再扣稅。

---

## 2. 內扣費用（已反映在價格中，回測不另外扣）

| 標的 | 費用率 | 來源 | 狀態 |
|---|---|---|---|
| VOO | 0.03%（Vanguard 標示資料日 2026-04-28） | [一手] Vanguard https://investor.vanguard.com/investment-products/etfs/profile/voo | 已確認（2026-12-11；IVV 未查，本專案不用） |
| SPY | 0.0945%（gross；Fund Information 資料日 2026-12-10）；法律形式為單位投資信託（unit investment trust） | [一手] State Street https://www.ssga.com/us/en/individual/etfs/spdr-sp-500-etf-trust-spy | 已確認（2026-12-11） |
| CSPX | 0.07%；愛爾蘭註冊；累積型；基準貨幣美元；2010-05 成立 | [一手] iShares 官網 https://www.ishares.com/uk/individual/en/products/253743/ishares-sp-500-b-ucits-etf-acc-fund | 已確認 |
| 00646 | 經理費依規模級距：逾 50 億 0.30%；保管費：逾 200 億 0.06% → 目前規模約 430 億元，合計 0.36% | [一手] 元大投信 https://www.yuantaetfs.com/product/detail/00646/Basic_information ；規模：[一手] 證交所 https://www.twse.com.tw/zh/ETFortune/etfInfo/00646 | 已確認（先前二手來源的 0.21% 有誤） |

- 00646 實際追蹤差距：近三年年化約 −0.48%（來源：口袋學堂，同上）；另有來源估長期約 −1.1%（含 30% 股息稅），數字差異大；回測直接用價格資料，代理序列用本專案實測的 0.60，不採用這些估計。

---

## 3. 美國遺產稅（非美國居民）

2026-12-11 依法條原文查證，**修正原本的寫法**。原本寫「美國資產超過 6 萬美元須申報，稅率 18%～40%」，容易被讀成
「持有超過 6 萬美元就要繳稅」或「全部金額按 18% 起跳」。實際規定如下：

- **課稅時點是身故時**：稅是對「遺產的移轉」課的，對象是身故的非美國公民、非美國居民。持有期間不課稅。
  - [一手] 26 U.S.C. §2101(a)：tax is imposed "on the transfer of the taxable estate" of every decedent nonresident not a citizen
    https://www.law.cornell.edu/uscode/text/26/2101
  - [一手] §2103：遺產毛額是身故時（"at the time of his death"）位於美國的部分 https://www.law.cornell.edu/uscode/text/26/2103
- **6 萬美元是申報門檻，不是免稅額**：身故時位於美國的遺產毛額超過 6 萬美元，遺產執行人須申報 Form 706-NA，
  期限是身故後 9 個月（可申請延長 6 個月）。門檻要加上生前的應稅贈與。
  - [一手] §6018(a)(2) "exceeds $60,000, the executor shall make a return" https://www.law.cornell.edu/uscode/text/26/6018
  - [一手] IRS Form 706-NA 說明（Who Must File、When To File）https://www.irs.gov/instructions/i706na ；
    IRS https://www.irs.gov/individuals/international-taxpayers/some-nonresidents-with-u-s-assets-must-file-estate-tax-returns
    （"if the fair market value at death of the decedent's U.S.-situated assets exceeds $60,000"）
- **稅額的算法**：用一般遺產稅的累進稅率表（18%～40%）算出稅額，再扣 13,000 美元的抵免額。
  - [一手] §2101(b)：稅率表引用 §2001(c)；§2102(b)(1)："A credit of $13,000 shall be allowed" https://www.law.cornell.edu/uscode/text/26/2102
  - [一手] §2001(c) 稅率表：4 萬～6 萬美元為 8,200 加超過部分的 24% → 6 萬美元的稅剛好 13,000；
    6 萬～8 萬美元為 13,000 加 26%；超過 100 萬美元為 345,800 加 40%。https://www.law.cornell.edu/uscode/text/26/2001
  - 結論（由上面兩條推得）：抵免額剛好抵掉前 6 萬美元的稅，**效果相當於前 6 萬美元不課稅、超過的部分邊際稅率 26%～40%**。
    例：美國遺產 10 萬美元，稅 = 23,800 − 13,000 = 10,800 美元（超過 6 萬的 4 萬美元的 27%）。
    IRS 說明沒有直接寫「抵免額相當於 6 萬美元免稅」，這是用稅率表算出來的。
- **資產所在地**：非美國居民持有的股票，**只有美國公司發行的才算美國資產**。
  - [一手] §2104(a)："deemed property within the United States only if issued by a domestic corporation" https://www.law.cornell.edu/uscode/text/26/2104
  - [一手] IRS 列為美國資產："Stock of corporations organized in or under U.S. law"（即使股票放在國外或以名義人持有）。
  - [一手] §2105(d) 對共同基金（受規範投資公司，RIC）的穿透規定，只適用到 2011-12-31 以前身故者，
    已失效 https://www.law.cornell.edu/uscode/text/26/2105 → 美國註冊的 ETF 現在不能依基金持有的資產主張部分不算美國資產。
  - 美國註冊 ETF（途徑 1 的 VOO）視為美國資產、愛爾蘭註冊 ETF（途徑 3 的 CSPX，屬外國公司）不算美國資產：
    這是把上面的條文套用到 ETF 的推論。IRS 的頁面沒有直接寫出「ETF」，
    以下二手來源也採相同結論：https://www.taxesforexpats.com/articles/non-us-citizens/nonresident-alien-estate-tax-exemption-us-situs-assets.html ；
    https://www.indmoney.com/learn/ucits/us-estate-tax-on-etfs-for-indian-investors 。
    （SPY 的法律形式是單位投資信託，認定方式可能不同；本專案的途徑 1 用 VOO。）
- **租稅協定**：IRS Form 706-NA 說明列出的遺產稅協定國家沒有台灣（澳洲、奧地利、加拿大、丹麥、芬蘭、法國、德國、
  希臘、愛爾蘭、義大利、日本、荷蘭、南非、瑞士、英國），所以台灣居民適用上面的一般規定。
- 網站文字（2026-12-11 修正，src/web/planning.py 的 ESTATE_TAX_NOTE）：身故時才課、6 萬美元是申報門檻、
  超過部分邊際稅率 26%～40%、台美沒有遺產稅協定。
- 實作含意：遺產稅不是報酬的一部分（只在身故時發生），**不放進回測報酬**；在比較頁用文字與「超過 6 萬美元的持有金額」提示說明。
  「持有市值超過 6 萬美元」的日期只代表「若在這之後身故就須申報」，不是開始課稅的日期。

---

## 4. 台灣端的稅與費用

### 4-1 海外所得（途徑 1、3）
- 同一申報戶全年海外所得達 100 萬元，全數計入基本所得額；基本所得額超過 750 萬元才計算基本稅額（超過部分 20%），再與一般所得稅比較。
  - 來源：財政部稅務入口網 https://www.etax.nat.gov.tw/etwmain/tax-info/understanding/tax-saving-manual/national/individual-income-tax/6xKrvGR ；經濟日報 https://udn.com/news/story/7243/9367169
- 實作含意：一般投資人多半不會觸及，回測不計、網站未使用；750 萬元是二手來源的數字，不再查證
  （條文：所得基本稅額條例第 12 條海外所得 100 萬元、第 13 條扣除額 600 萬元並依物價指數調整，見 4-3）。

### 4-2 二代健保補充保費
- 複委託取得的美股股利不屬補充保費範圍；台股 ETF 的國內股利配息單筆達 2 萬元課 2.11%。
  - 來源：時報資訊／華南永昌證券 https://wantrich.chinatimes.com/news/20260519900223-420501
  - [一手]（2026-12-11）全民健康保險法第 31 條：股利所得屬補充保險費的所得類別；單次給付逾 1,000 萬元的部分與
    「未達一定金額者」免扣，金額由主管機關訂定 https://law.moj.gov.tw/LawClass/LawSingle.aspx?pcode=L0060001&flno=31
  - [一手] 全民健康保險扣取及繳納補充保險費辦法（113-03-20 修正）第 4 條：單次給付金額「達新臺幣二萬元者」扣取；
    股利所得指所得稅法第 14 條第一類「公司股東所獲分配之股利」 https://law.moj.gov.tw/LawClass/LawAll.aspx?pcode=L0060027
  - [一手] 全民健康保險法第 33 條：費率第一年 2%，之後依一般保險費率的成長率調整、由主管機關逐年公告
    https://law.moj.gov.tw/LawClass/LawSingle.aspx?pcode=L0060001&flno=33 。2.11% 是二手來源的數字；
    本專案不計入、網站未使用，不再查證。
- 修法動向：衛福部規劃改為「年度累計超過 2 萬元」即課徵，最快 2027 年上路（尚未定案；本專案不計入）。
  - 來源：今周刊 https://www.businesstoday.com.tw/article/category/183013/post/202511060026/
- 實作含意：00646 不配息，不受影響；途徑比較預設不計。

### 4-3 台灣掛牌 ETF（途徑 2）
- 賣出價差不課所得稅，但賣出時課證券交易稅（債券 ETF 除外）。配息依來源分類：海外來源適用最低稅負制門檻。
  - 來源：鉅亨網 https://news.cnyes.com/news/id/6456154
  - [一手]（2026-12-11）所得稅法第 4 條之 1：「自中華民國七十九年一月一日起，證券交易所得停止課徵所得稅，
    證券交易損失亦不得自所得額中減除。」https://law.moj.gov.tw/LawClass/LawSingle.aspx?pcode=G0340003&flno=4-1
  - [一手] 所得基本稅額條例第 12 條：海外所得一申報戶全年未達 100 萬元免計入；第 13 條：扣除額條文為 600 萬元、
    依物價指數調整（現行金額由財政部公告；本專案不計入，不再查證）
    https://law.moj.gov.tw/LawClass/LawAll.aspx?pcode=G0340115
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

1. **價格資料已含基金層級的稅與內扣費用**：00646（台灣）、CSPX（愛爾蘭，15%）的價格已經扣過基金層級的美國股息稅和內扣費用，引擎不可再扣一次（00646 不另外假設稅率，見 1-3）。途徑 1 維持現有做法（投資人層級扣 30%）。
2. **需要擴充引擎**：台幣計價資產（00646：不需換匯、台灣交易日）、倫敦掛牌資產（CSPX：美元計價、倫敦交易日）。
3. **最乾淨的比較**：同為 S&P 500，比較 SPY／VOO（途徑 1）、00646（途徑 2）、CSPX（途徑 3）在相同期間、相同新台幣現金流下的報酬，以及各自的交易成本。資料共同期間受 00646（2015-12 成立）限制，約 10 年。
4. **不進報酬、但要在頁面說明的**：美國遺產稅、最低稅負制門檻、二代健保。
5. **待確認清單**：倫敦市場的複委託收費、國際匯款費、法案若生效後的稅率、基金年報的實際扣繳（CSPX 的 15%）。00646 費用、台股證交稅、愛爾蘭端對非居民不扣稅已用一手來源確認。
6. **建議變成回測參數的規定**：股息預扣稅（依途徑與代號）、各途徑的手續費（費率／最低／上限／固定）、台股證交稅 0.1%、換匯價差（途徑 2 不需換匯）、國際匯款費（途徑 3 用海外券商時）。內扣費用與基金層級的股利稅**不是參數**，已在價格中。
