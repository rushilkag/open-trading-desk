"""DCA bot: buy the first close back above the 20 EMA after RSI 14 went under 30.

Entry      close crosses back above EMA 20, and RSI 14 was below RSI_FLOOR at some point while
           price was at or under the EMA (the dip that just ended).
Safety     up to 3 extra buys. Each triggers 2% below the previous fill and is 1.5x its size.
Exit       take profit when price is 3% above the average entry.
Stop       none (as specified). A trade that keeps falling stays open with all 4 buys used.

Signals use closed candles only. Change the numbers below, nothing else.
"""
from datetime import datetime

import talib.abstract as ta
from pandas import DataFrame

from freqtrade.persistence import Trade
from freqtrade.strategy import IStrategy

EMA_LEN = 20
RSI_LEN = 14
RSI_FLOOR = 30
SAFETY_BUYS = 3          # extra buys after the first one
SAFETY_STEP = 0.02       # each one 2% below the previous fill
SAFETY_SCALE = 1.5       # each one 1.5x the size of the previous buy
TAKE_PROFIT = 0.03       # price 3% above the average entry
FEE = 0.001              # per side; used only to turn the price target into freqtrade's after-fee ROI


class DcaEmaRsi(IStrategy):
    INTERFACE_VERSION = 3
    timeframe = "1h"
    can_short = False
    process_only_new_candles = True
    startup_candle_count = 200

    # freqtrade's ROI is profit after both fees, measured from the average entry.
    # This value makes the exit price exactly TAKE_PROFIT above the average entry.
    minimal_roi = {"0": (1 + TAKE_PROFIT) * (1 - FEE) / (1 + FEE) - 1}
    stoploss = -0.99          # effectively off: no stop loss was specified
    use_exit_signal = False
    trailing_stop = False

    position_adjustment_enable = True
    max_entry_position_adjustment = SAFETY_BUYS
    # first buy + all safety buys, in units of the first buy: 1 + 1.5 + 2.25 + 3.375 = 8.125
    dca_total = sum(SAFETY_SCALE ** i for i in range(SAFETY_BUYS + 1))

    def populate_indicators(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        dataframe["ema"] = ta.EMA(dataframe, timeperiod=EMA_LEN)
        dataframe["rsi"] = ta.RSI(dataframe, timeperiod=RSI_LEN)
        below = dataframe["close"] <= dataframe["ema"]
        stretch = (below != below.shift(1)).cumsum()          # id of each run above / below the EMA
        # lowest RSI so far inside the current run under the EMA (looks backwards only)
        dataframe["rsi_low"] = dataframe["rsi"].where(below).groupby(stretch).cummin()
        return dataframe

    def populate_entry_trend(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        dataframe.loc[
            (dataframe["close"] > dataframe["ema"])
            & (dataframe["close"].shift(1) <= dataframe["ema"].shift(1))
            & (dataframe["rsi_low"].shift(1) < RSI_FLOOR)
            & (dataframe["volume"] > 0),
            ["enter_long", "enter_tag"],
        ] = (1, "ema_reclaim_after_rsi_dip")
        return dataframe

    def populate_exit_trend(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        return dataframe  # exits come from the take profit only

    def custom_stake_amount(self, pair: str, current_time: datetime, current_rate: float,
                            proposed_stake: float, min_stake: float | None, max_stake: float,
                            leverage: float, entry_tag: str | None, side: str, **kwargs) -> float:
        # keep room in this pair's share of the wallet for all 3 safety buys
        return proposed_stake / self.dca_total

    def adjust_trade_position(self, trade: Trade, current_time: datetime, current_rate: float,
                              current_profit: float, min_stake: float | None, max_stake: float,
                              current_entry_rate: float, current_exit_rate: float,
                              current_entry_profit: float, current_exit_profit: float, **kwargs):
        if trade.has_open_orders:
            return None
        entries = trade.select_filled_orders(trade.entry_side)
        done = len(entries) - 1                      # safety buys already filled
        if not entries or done >= SAFETY_BUYS:
            return None
        last_fill = entries[-1].safe_price
        if current_rate > last_fill * (1 - SAFETY_STEP):
            return None
        stake = entries[0].stake_amount_filled * SAFETY_SCALE ** (done + 1)
        if stake > max_stake:
            return None
        return stake, f"safety_{done + 1}"
