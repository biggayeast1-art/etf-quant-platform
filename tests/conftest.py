"""整個測試不連網路：網站頁面的資料同步（src/data/sync.py）只用現有檔案與備份檔。

需要網路的測試（例如批次下載比對）自己用 monkeypatch 拿掉這個變數，並另外用 ETF_NETWORK_TESTS 開關。
"""

import os

os.environ.setdefault("ETF_NO_DOWNLOAD", "1")
