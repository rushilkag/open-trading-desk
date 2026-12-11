# 3Commas replacement: two open-source bots on your own machine

- `freqtrade/`: a signal + DCA bot ([freqtrade](https://github.com/freqtrade/freqtrade)), running in **dry-run** with a $5,000 paper wallet.
- `hummingbot/`: a pure market making bot ([hummingbot](https://github.com/hummingbot/hummingbot)), running on the **paper trade** connector.
- `summary.py`: one evening summary for both.

**Paper only.** `dry_run` is `true` and the market maker uses a `_paper_trade` connector. Neither bot
has, needs or asks for exchange keys. Do not change either setting until you decide to go live.

## Start (Docker; on Windows do all of this inside WSL2)

```bash
cd freqtrade
docker compose pull
docker compose up -d
docker compose logs -f          # look for "Dry run is enabled" and "Bot heartbeat"
```

```bash
cd hummingbot
cp .env.example .env            # then open .env and choose any password
docker compose pull
docker compose up -d
docker exec hummingbot hbot status
```

Stop either bot with `docker compose stop` in its folder.

