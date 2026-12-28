"""五日线十日线金叉死叉策略。"""
import pandas as pd

from strategy.base import BaseStrategy


class MACrossStrategy(BaseStrategy):
    """MA5 / MA10 金叉死叉策略。

    金叉（买入）：MA5 由下向上穿越 MA10（前一日 MA5<=MA10，当日 MA5>MA10）
    死叉（卖出）：MA5 由上向下穿越 MA10（前一日 MA5>=MA10，当日 MA5<MA10）
    """

    name = "MA5/MA10"

    def __init__(self, short: int = 5, long: int = 10, capital: float = 100000.0,
                 take_profit: float = 0.20, stop_loss: float = 0.05):
        super().__init__(capital=capital, take_profit=take_profit, stop_loss=stop_loss)
        self.short = short
        self.long = long

    def calc_indicators(self, df: pd.DataFrame) -> pd.DataFrame:
        df[f"MA{self.short}"] = df["close"].rolling(self.short).mean()
        df[f"MA{self.long}"] = df["close"].rolling(self.long).mean()
        return df

    def generate_signals(self, df: pd.DataFrame) -> pd.DataFrame:
        df = self.calc_indicators(df)

        short_col = f"MA{self.short}"
        long_col = f"MA{self.long}"

        prev_short = df[short_col].shift(1)
        prev_long = df[long_col].shift(1)

        df["signal"] = 0
        df.loc[(prev_short <= prev_long) & (df[short_col] > df[long_col]), "signal"] = 1
        df.loc[(prev_short >= prev_long) & (df[short_col] < df[long_col]), "signal"] = -1

        return df
