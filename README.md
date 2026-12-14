# BC_Project - 多人幾A幾B網路對戰系統

## 專案介紹

本專題使用 Python 開發多人幾A幾B網路對戰系統，透過 TCP Socket 建立玩家連線，並使用 JSON 傳輸訊息。

## 已實作功能

- 四位不重複數字產生與驗證
- 幾A幾B結果計算
- SHA256 Commit-Reveal 驗證
- TCP Socket 網路連線
- JSON 通訊協定
- 真人玩家 Client
- AI 玩家
- 多人遊戲流程
- 玩家淘汰機制

## 專案架構

```text
BC_Project/
├── BC.py
├── game/
│   ├── core.py
│   └── commit_reveal.py
├── network/
│   ├── client.py
│   ├── protocol.py
│   └── server.py
├── players/
│   └── ai.py
├── requirements.txt
├── README.md
└── .gitignore
