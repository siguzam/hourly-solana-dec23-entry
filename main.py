import json
import sys
from collections import deque


class Bot:
    def __init__(self):
        self.config = {}
        self.warmup_bars = 0
        self.symbols = []
        self.price_scales = {}
        self.qty_scales = {}
        self.histories = {}
        self.peak_closes = {}
        self.tradable_bars = 0
        self.last_rotation_bar = -12

    def on_hello(self, message):
        self.config = message
        self.warmup_bars = int(message.get("warmup_bars", 0))
        self.symbols = sorted(
            item["symbol"] for item in message.get("symbols", [])
            if isinstance(item, dict) and isinstance(item.get("symbol"), str)
        )
        entries = {
            item["symbol"]: item
            for item in message.get("symbols", [])
            if isinstance(item, dict) and isinstance(item.get("symbol"), str)
        }
        self.price_scales = {
            symbol: max(1, int(entries[symbol].get("price_scale", 1)))
            for symbol in self.symbols
        }
        self.qty_scales = {
            symbol: max(1, int(entries[symbol].get("qty_scale", 1)))
            for symbol in self.symbols
        }
        self.histories = {symbol: deque(maxlen=120) for symbol in self.symbols}

    @staticmethod
    def period_return(history, bars):
        if len(history) <= bars or history[-1] <= 0 or history[-1 - bars] <= 0:
            return None
        return history[-1] / history[-1 - bars] - 1.0

    @staticmethod
    def volatility(history, bars=24):
        if len(history) <= bars:
            return None
        returns = [history[i] / history[i - 1] - 1.0 for i in range(len(history) - bars, len(history)) if history[i - 1] > 0]
        if len(returns) < bars:
            return None
        mean = sum(returns) / len(returns)
        variance = sum((value - mean) ** 2 for value in returns) / len(returns)
        return variance ** 0.5

    def score(self, symbol):
        history = self.histories.get(symbol)
        if history is None:
            return None
        ret6 = self.period_return(history, 6)
        ret24 = self.period_return(history, 24)
        vol24 = self.volatility(history, 24)
        if ret6 is None or ret24 is None or vol24 is None:
            return None
        return ret6 + ret24 - 0.5 * vol24

    def strategy_orders(self, seq, bars, account):
        closes = {}
        for bar in bars:
            if not isinstance(bar, dict):
                continue
            symbol = bar.get("symbol")
            if symbol not in self.histories:
                continue
            try:
                close = int(bar["c"])
            except (KeyError, TypeError, ValueError):
                continue
            if close <= 0:
                continue
            closes[symbol] = close / self.price_scales[symbol]
        for symbol, close in closes.items():
            self.histories[symbol].append(close)

        positions = {}
        for position in account.get("positions", []):
            if isinstance(position, dict) and position.get("symbol") in self.histories:
                try:
                    qty = int(position.get("qty", 0))
                    cost = int(position.get("cost_quote_units", 0))
                    if qty > 0:
                        positions[position["symbol"]] = {"qty": qty, "cost": cost}
                except (TypeError, ValueError):
                    continue
        for symbol in self.symbols:
            if symbol not in positions:
                self.peak_closes.pop(symbol, None)
            elif symbol in closes:
                self.peak_closes[symbol] = max(self.peak_closes.get(symbol, closes[symbol]), closes[symbol])

        self.tradable_bars += 1
        if seq < self.warmup_bars:
            return []
        try:
            cash = int(account.get("cash_quote_units", 0))
            equity = int(account.get("equity_quote_units", 0))
        except (TypeError, ValueError):
            return []
        if cash <= 0 or equity <= 0:
            cash = max(0, cash)
        quote_scale = max(1, int(self.config.get("capital", {}).get("quote_scale", 1)))
        min_notional = max(0, int(self.config.get("fees", {}).get("min_notional_quote_units", 0)))
        final_window = self.tradable_bars >= 68
        orders = []

        for symbol in sorted(positions):
            position = positions[symbol]
            close = closes.get(symbol)
            if close is None:
                continue
            cost_per_unit = position["cost"] / position["qty"] if position["qty"] else 0
            peak = self.peak_closes.get(symbol, close)
            if (cost_per_unit > 0 and close <= cost_per_unit * 0.94) or close <= peak * 0.93 or final_window:
                orders.append({"side": "sell", "client_id": f"s{seq}-{symbol}", "symbol": symbol,
                               "qty": str(position["qty"]), "max_slippage_bps": 100})

        if final_window:
            return orders

        first_bar = self.tradable_bars == 1
        rotating = (self.tradable_bars - self.last_rotation_bar) >= 12
        if first_bar:
            targets = {symbol: 0.10 for symbol in self.symbols}
        elif rotating:
            ranked = [(self.score(symbol), symbol) for symbol in self.symbols]
            ranked = sorted(((score, symbol) for score, symbol in ranked if score is not None and score > 0),
                            key=lambda item: (-item[0], item[1]))[:4]
            weights = (0.24, 0.20, 0.16, 0.12)
            targets = {symbol: weight for (_, symbol), weight in zip(ranked, weights)}
            self.last_rotation_bar = self.tradable_bars
        else:
            return orders

        max_weight_bps = max(0, int(self.config.get("caps", {}).get("max_weight_bps", 10000)))
        cap_weight = max(0.0, (max_weight_bps - 100) / 10000.0)
        available_cash = cash
        for symbol in sorted(targets):
            if symbol not in closes or symbol in positions:
                continue
            target_weight = min(targets[symbol], cap_weight)
            notional = min(int(equity * target_weight), available_cash)
            if notional < min_notional:
                continue
            orders.append({"side": "buy", "client_id": f"b{seq}-{symbol}", "symbol": symbol,
                           "notional_quote_units": str(notional), "max_slippage_bps": 100})
            available_cash -= notional
        return orders

    def handle_batch(self, message):
        seq = int(message.get("seq", 0))
        account = message.get("account", {})
        orders = self.strategy_orders(seq, message.get("bars", []), account)
        caps = self.config.get("caps", {})
        max_orders = max(0, int(caps.get("max_orders_per_bar", len(orders))))
        max_positions = max(0, int(caps.get("max_open_positions", len(self.symbols))))
        max_weight_bps = max(0, int(caps.get("max_weight_bps", 10000)))
        positions = {
            p.get("symbol"): p for p in account.get("positions", [])
            if isinstance(p, dict) and isinstance(p.get("symbol"), str)
        }
        held = {symbol for symbol, position in positions.items() if int(position.get("qty", 0)) > 0}
        kept = []
        for order in orders:
            symbol = order.get("symbol")
            if order.get("side") == "sell":
                if symbol in held:
                    kept.append(order)
                    held.discard(symbol)
            elif order.get("side") == "buy":
                if symbol in held or len(held) >= max_positions or max_weight_bps < 100:
                    continue
                kept.append(order)
                held.add(symbol)
            if len(kept) >= max_orders:
                break
        return {"type": "reply", "seq": seq, "orders": kept}


def main():
    bot = Bot()
    for raw_line in sys.stdin:
        try:
            message = json.loads(raw_line)
            if not isinstance(message, dict):
                continue
            message_type = message.get("type")
            if message_type == "hello":
                bot.on_hello(message)
            elif message_type == "batch":
                reply = bot.handle_batch(message)
                sys.stdout.write(json.dumps(reply, separators=(",", ":")) + "\n")
                sys.stdout.flush()
            elif message_type == "done":
                continue
        except (ValueError, TypeError, KeyError, OverflowError):
            continue


if __name__ == "__main__":
    main()
