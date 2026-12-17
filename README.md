# 台股每日重點戰情室（TWStock Brief）

每天花 3 分鐘一次看完**台股大盤、三大法人與融資融券籌碼、37 大類股強弱、漲跌停／爆量股、自選股雷達、美股／台積電 ADR 溢價、財經新聞與 MOPS 重大訊息**，省去每天開十幾個網站拼湊資訊的時間。

## 核心功能

1. **雙模式切換（盤前早報 / 盤後總整理）**
   - **盤前早報**：優先顯示美股（費半、那斯達克、S&P500、道瓊、VIX）、台積電 ADR 折溢價換算與美元台幣匯率、昨日法人籌碼與隔夜新聞重訊。
   - **盤後總整理**：優先顯示加權／櫃買指數走勢圖、成交值與近 5 日均量對比、上市漲跌家數結構、三大法人買賣超與土洋同買排行、37 大類股強弱與強弱勢／爆量股。
2. **3 分鐘重點解讀（內建免費引擎 + 選配 AI）**
   - 不需任何 API Key 即可運作，自動計算市場定調（偏多 / 震盪中性 / 偏空）與 5 大維度重點摘要。
   - 支援選配 **Google Gemini API** 或 **OpenAI / 相容 API**，將當日新聞與籌碼濃縮為買方研究員口吻的重點解讀。
3. **自選股雷達**
   - 支援上市（TWSE）與上櫃（TPEx）全市場自動完成搜尋新增、備註管理、單鍵追蹤。
   - 自動串接每檔自選股的收盤漲跌、三大法人買賣超張數，並標記該股當日是否出現在新聞或公開資訊觀測站（MOPS）重大訊息中。
4. **一鍵匯出與多管道定時推播**
   - 支援一鍵複製 Markdown（可直接貼進 Notion / Obsidian）、下載 `.md`、開啟列印版 `.html`。
   - 內建 **Discord Webhook、Telegram Bot、LINE Messaging API、Email SMTP** 推播，以及台北時間（UTC+8）平日自動排程器與 GitHub Actions 範本。

---

## 快速啟動

```bash
cd twstock-brief
pip install -r requirements.txt
python3 run.py serve --port 8000
```

啟動後打開瀏覽器即可使用互動儀表板，並可直接透過右上角「**設定與推播**」管理 AI API Key、推播管道與平日自動排程。

---

## CLI 指令（適合 Cron 或腳本整合）

```bash
# 產出盤後總整理並存成 Markdown + HTML 到 data/reports/
python3 run.py brief --mode postmarket --save --export-html

# 產出盤前早報並直接推播到已設定的 Discord / Telegram / LINE / Email
python3 run.py brief --mode premarket --push

# 輸出精簡推播文字預覽
python3 run.py brief --mode auto --format push
```

## 環境變數設定（選配）

複製 `.env.example` 為 `.env` 後填入所需欄位即可（或直接在網頁右上角設定抽屜填寫，會安全儲存在 `data/settings.json`）：

```bash
cp .env.example .env
```

## 執行自動化測試

```bash
python3 -m unittest discover -s tests -v
```
