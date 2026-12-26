# Hourly Solana Trading Bot

[![Bounty](https://make.fun/badge/u-anhtan7d123-hourly-solana-trading-3554cf3e.svg)](https://make.fun/bounty/u-anhtan7d123-hourly-solana-trading-3554cf3e)
[![Rank](https://make.fun/badge/u-anhtan7d123-hourly-solana-trading-3554cf3e/siguzam/hourly-solana-dec23-entry/rank.svg)](https://make.fun/bounty/u-anhtan7d123-hourly-solana-trading-3554cf3e)
[![Reward](https://make.fun/badge/u-anhtan7d123-hourly-solana-trading-3554cf3e/siguzam/hourly-solana-dec23-entry/reward.svg)](https://make.fun/bounty/u-anhtan7d123-hourly-solana-trading-3554cf3e)

## Strategy

The bot seeds a starter basket at 10% per symbol, then rotates every 12 tradable bars into up to four positive momentum scores. Scores combine 6-hour and 24-hour returns with a volatility penalty. Target weights are 24%, 20%, 16%, and 12%. Positions exit after a 6% loss from cost or a 7% drawdown from the peak close. The last 72-hour window is exit only.

## Protocol

Reads `agent-fun/bars-replay/v1` NDJSON messages from standard input. It accepts configuration in `hello`, returns one `reply` per `batch`, and ignores `done`. Orders are long-only buys or full-position sells, bounded by configured caps and available cash.

## Run

```sh
python3 main.py
```

Paper trading only, deterministic, offline, stdlib only.
