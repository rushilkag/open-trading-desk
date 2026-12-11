#!/usr/bin/env python3
"""One evening summary for both paper bots: fills, fees, P&L after fees, open inventory.

Reads the two bots' own databases (read-only). Needs only Python 3, nothing to install.

  python3 summary.py              # last 24 hours, printed and saved to summaries/YYYY-MM-DD.md
  python3 summary.py --hours 168  # last week

Optional: put TELEGRAM_TOKEN and TELEGRAM_CHAT_ID in .env (next to this file) and the summary is
also sent to you on Telegram. Without them it is only printed and saved.
"""
from __future__ import annotations

import argparse
import json
import os
import sqlite3
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
FT_DB = HERE / "freqtrade" / "user_data" / "tradesv3.sqlite"
HB_DB = HERE / "hummingbot" / "data" / "conf_pure_mm_btc.sqlite"
HB_CLIENT = HERE / "hummingbot" / "conf" / "conf_client.yml"
HB_SCALE = 1e6  # hummingbot stores prices, amounts and fees as integers x 1,000,000


def ro(path: Path) -> sqlite3.Connection:
    con = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    con.row_factory = sqlite3.Row
    return con


def money(v: float) -> str:
    return f"{v:+,.2f}"


# ------------------------------------------------------------------ freqtrade
def freqtrade_section(db: Path, since: datetime) -> list[str]:
    out = ["## freqtrade: DCA bot (dry-run)"]
    if not db.exists():
        return out + [f"No database yet at `{db}`. Is the bot running?"]
    s = since.strftime("%Y-%m-%d %H:%M:%S")
    with ro(db) as con:
        fills = con.execute(
            """select o.ft_pair pair, o.ft_order_side side, o.ft_order_tag tag, o.filled, o.average, o.cost,
                      o.order_filled_date at, t.fee_open, t.fee_close, t.is_short
               from orders o join trades t on t.id = o.ft_trade_id
               where o.status = 'closed' and o.filled > 0 and o.order_filled_date >= ?
               order by o.order_filled_date""", (s,)).fetchall()
        closed = con.execute(
            """select pair, close_profit_abs, close_profit, close_date, exit_reason from trades
               where is_open = 0 and close_date >= ? order by close_date""", (s,)).fetchall()
        total = con.execute(
            "select coalesce(sum(close_profit_abs), 0) p, count(*) n from trades where is_open = 0").fetchone()
        open_trades = con.execute(
            """select t.id, t.pair, t.amount, t.open_rate, t.stake_amount, t.open_date,
                      (select count(*) from orders o where o.ft_trade_id = t.id and o.status = 'closed'
                       and o.filled > 0 and o.ft_order_side = 'buy') buys
               from trades t where t.is_open = 1 order by t.open_date""").fetchall()

    buys = [f for f in fills if f["side"] == "buy"]
    sells = [f for f in fills if f["side"] == "sell"]
    fees = sum((f["cost"] or 0) * (f["fee_open"] if f["side"] == "buy" else f["fee_close"]) for f in fills)
    realised = sum(t["close_profit_abs"] or 0 for t in closed)
    out += [
        f"- Fills: {len(fills)} ({len(buys)} buys, {len(sells)} sells), "
        f"volume {sum(f['cost'] or 0 for f in fills):,.2f} USDT",
        f"- Fees: {fees:,.2f} USDT",
        f"- P&L after fees (trades closed in this period): {money(realised)} USDT from {len(closed)} trades",
        f"- P&L after fees (all closed trades so far): {money(total['p'])} USDT from {total['n']} trades",
    ]
    if open_trades:
        out += ["- Open inventory:", "", "| Pair | Amount | Avg entry | Cost (USDT) | Buys used | Opened |",
                "|---|---|---|---|---|---|"]
        for t in open_trades:
            out.append(f"| {t['pair']} | {t['amount']:.6f} | {t['open_rate']:,.2f} | {t['stake_amount']:,.2f} | "
                       f"{t['buys']} of 4 | {str(t['open_date'])[:16]} |")
        out.append("")
        out.append(f"  Open cost in total: {sum(t['stake_amount'] for t in open_trades):,.2f} USDT. "
                   "Open trades are not in the P&L above until they close.")
    else:
        out.append("- Open inventory: none")
    return out


# ------------------------------------------------------------------ hummingbot
def paper_start_balance() -> dict[str, float]:
    """Starting paper wallet from conf_client.yml (simple parse, no YAML library needed)."""
    bal, inside = {}, False
    if not HB_CLIENT.exists():
        return bal
    for line in HB_CLIENT.read_text().splitlines():
        if line.strip().startswith("paper_trade_account_balance"):
            inside = True
            continue
        if inside:
            if line.startswith("    ") and ":" in line:
                k, v = line.strip().split(":", 1)
                try:
                    bal[k.strip()] = float(v)
                except ValueError:
                    pass
            elif line.strip():
                break
    return bal


def hummingbot_section(db: Path, since: datetime) -> list[str]:
    out = ["## hummingbot: market maker (paper trade)"]
    if not db.exists():
        return out + [f"No database yet at `{db}`. Is the bot running?"]
    ms = int(since.timestamp() * 1000)
    with ro(db) as con:
        rows = con.execute("select * from TradeFill order by timestamp").fetchall()
    if not rows:
        return out + ["- Fills: 0", "- Fees: 0.00", "- P&L after fees: +0.00",
                      "- Open inventory: unchanged from the starting paper wallet"]

    def stats(fills):
        buy_q = sum(r["price"] * r["amount"] for r in fills if r["trade_type"] == "BUY") / HB_SCALE ** 2
        sell_q = sum(r["price"] * r["amount"] for r in fills if r["trade_type"] == "SELL") / HB_SCALE ** 2
        buy_b = sum(r["amount"] for r in fills if r["trade_type"] == "BUY") / HB_SCALE
        sell_b = sum(r["amount"] for r in fills if r["trade_type"] == "SELL") / HB_SCALE
        fee = sum((r["trade_fee_in_quote"] or 0) for r in fills) / HB_SCALE
        return buy_q, sell_q, buy_b, sell_b, fee

    base, quote = rows[-1]["base_asset"], rows[-1]["quote_asset"]
    last_price = rows[-1]["price"] / HB_SCALE
    day = [r for r in rows if r["timestamp"] >= ms]
    bq, sq, bb, sb, fee = stats(day)
    # cash received minus cash paid minus fees, plus the net coins bought valued at the last fill price
    pnl = sq - bq - fee + (bb - sb) * last_price
    abq, asq, abb, asb, afee = stats(rows)
    pnl_all = asq - abq - afee + (abb - asb) * last_price
    n_buy = sum(r["trade_type"] == "BUY" for r in day)
    out += [
        f"- Fills: {len(day)} ({n_buy} buys, {len(day) - n_buy} sells), volume {bq + sq:,.2f} {quote}",
        f"- Fees: {fee:,.2f} {quote}",
        f"- P&L after fees (this period, inventory valued at the last fill {last_price:,.2f}): {money(pnl)} {quote}",
        f"- P&L after fees (all fills so far): {money(pnl_all)} {quote}",
    ]
    start = paper_start_balance()
    net_b, net_q = abb - asb, asq - abq - afee
    if base in start and quote in start:
        out.append(f"- Open inventory: {start[base] + net_b:.6f} {base} and {start[quote] + net_q:,.2f} {quote} "
                   f"(started with {start[base]:g} {base} and {start[quote]:,.0f} {quote})")
    else:
        out.append(f"- Open inventory change since start: {net_b:+.6f} {base}, {net_q:+,.2f} {quote}")
    return out


# ------------------------------------------------------------------ output
def load_env() -> None:
    p = HERE / ".env"
    if p.exists():
        for line in p.read_text().splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


def send_telegram(text: str) -> str:
    token, chat = os.environ.get("TELEGRAM_TOKEN", ""), os.environ.get("TELEGRAM_CHAT_ID", "")
    if not token or not chat:
        return "not sent to Telegram (no TELEGRAM_TOKEN / TELEGRAM_CHAT_ID in .env)"
    data = urllib.parse.urlencode({"chat_id": chat, "text": text[:4000]}).encode()
    try:
        with urllib.request.urlopen(f"https://api.telegram.org/bot{token}/sendMessage", data, timeout=20) as r:
            return "sent to Telegram" if json.load(r).get("ok") else "Telegram refused the message"
    except Exception as e:  # never show the token
        return f"Telegram send failed: {type(e).__name__}"


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--hours", type=float, default=24, help="how far back to look (default 24)")
    ap.add_argument("--ft-db", type=Path, default=FT_DB)
    ap.add_argument("--hb-db", type=Path, default=HB_DB)
    ap.add_argument("--no-save", action="store_true")
    a = ap.parse_args()
    load_env()
    now = datetime.now(timezone.utc)
    since = now - timedelta(hours=a.hours)
    lines = [f"# Bot summary, {now:%Y-%m-%d %H:%M} UTC (last {a.hours:g} hours)",
             "Paper only: freqtrade dry-run and hummingbot paper trade. No real orders.", ""]
    lines += freqtrade_section(a.ft_db, since) + [""] + hummingbot_section(a.hb_db, since)
    text = "\n".join(lines)
    print(text)
    if not a.no_save:
        d = HERE / "summaries"
        d.mkdir(exist_ok=True)
        (d / f"{now:%Y-%m-%d}.md").write_text(text + "\n")
    print("\n(" + send_telegram(text) + ")")


if __name__ == "__main__":
    main()
