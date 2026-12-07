# Bloomberg-style market screen (open source rebuild)

A live market screen in the style of a Bloomberg launchpad, built with
[Textual](https://github.com/Textualize/textual), [OpenBB](https://github.com/OpenBB-finance/OpenBB),
yfinance, ccxt and [Kronos](https://github.com/shiyu-coder/Kronos).

**Read-only.** It shows data. There is no order entry, no broker connection, and it never asks for
exchange keys. The only key it can use is a free FRED key, which you put in `.env` yourself.

## Setup

```bash
python3.12 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env        # optional: add your FRED key
python check_feeds.py       # calls every feed once and prints panel / source / symbol / last / time
./run.sh                    # then open http://localhost:8000
```

`python app.py` runs it straight in your terminal instead of the browser.

