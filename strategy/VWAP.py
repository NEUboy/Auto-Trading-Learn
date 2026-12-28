"""VWAP 穿越策略。

基于价格与 VWAP（成交量加权平均价）的穿越关系生成买卖信号。
适用于分钟级数据：当日收盘价由 VWAP 之下上穿且放量时买入，
由 VWAP 之上下穿时卖出。
"""
import pandas as pd

from strategy.base import BaseStrategy


class VWAPStrategy(BaseStrategy):
    """VWAP 穿越策略。

    买入信号:
        - 当日 close > VWAP（价格在 VWAP 之上）
        - 前一根 close <= 前一根 VWAP（由下向上穿越）
        - 成交量大于其 20 周期均线（放量确认）

    卖出信号:
        - 当日 close < VWAP（价格在 VWAP 之下）
        - 前一根 close >= 前一根 VWAP（由上向下穿越）
    """

    name = "VWAP"

    def __init__(self, volume_ma: int = 20, capital: float = 100000.0,
                 take_profit: float = 0.20, stop_loss: float = 0.05):
        super().__init__(capital=capital, take_profit=take_profit, stop_loss=stop_loss)
        self.volume_ma = volume_ma

    def calc_indicators(self, df: pd.DataFrame) -> pd.DataFrame:
        """计算 VWAP、trading_date、volume_ma20 等指标。

        - 若数据中已存在 VWAP / vwap 列则直接复用（如 Alpaca 原始数据中的 vwap）。
        - 否则按交易日分组，用日内累计成交额 / 累计成交量计算 VWAP。
        - trading_date 取索引的日期部分，用于按交易日分组。
        - volume_ma{N} 为成交量的 N 周期移动平均。
        """
        df = df.copy()

        # 确保有 trading_date 列：取索引日期部分（兼容分钟级与日线）
        if "trading_date" not in df.columns:
            ts = df.index
            if not isinstance(ts, pd.DatetimeIndex):
                ts = pd.to_datetime(ts)
            df["trading_date"] = ts.date

        # 确保 close/open/high/low 列为浮点
        for col in ("open", "high", "low", "close"):
            if col in df.columns:
                df[col] = pd.to_numeric(df[col], errors="coerce")
        if "volume" in df.columns:
            df["volume"] = pd.to_numeric(df["volume"], errors="coerce")

        # VWAP：若原始数据已有（Alpaca 提供 vwap 小写列），统一为大写 VWAP
        if "VWAP" not in df.columns:
            if "vwap" in df.columns:
                df["VWAP"] = pd.to_numeric(df["vwap"], errors="coerce")
            else:
                # 日内累计 VWAP = cumsum(price*vol) / cumsum(vol)
                typical_price = (df["high"] + df["low"] + df["close"]) / 3.0
                vol = df["volume"]
                tpv = typical_price * vol
                cum_tpv = tpv.groupby(df["trading_date"]).cumsum()
                cum_vol = vol.groupby(df["trading_date"]).cumsum()
                df["VWAP"] = cum_tpv / cum_vol

        # 成交量均线
        ma_col = f"volume_ma{self.volume_ma}"
        df[ma_col] = df["volume"].rolling(self.volume_ma).mean()

        return df

    def generate_signals(self, df: pd.DataFrame) -> pd.DataFrame:
        """基于 VWAP 穿越生成 signal 列（1=买入, -1=卖出, 0=无）。"""
        df = self.calc_indicators(df)

        # 按交易日分组取前一根的 close / VWAP，实现日内穿越判断
        prev_close = df.groupby("trading_date")["close"].shift(1)
        prev_vwap = df.groupby("trading_date")["VWAP"].shift(1)

        ma_col = f"volume_ma{self.volume_ma}"

        buy_signal = (
            (df["close"] > df["VWAP"]) &
            (prev_close <= prev_vwap) &
            (df["volume"] > df[ma_col])
        )

        sell_signal = (
            (df["close"] < df["VWAP"]) &
            (prev_close >= prev_vwap)
        )

        df["signal"] = 0
        df.loc[buy_signal, "signal"] = 1
        df.loc[sell_signal, "signal"] = -1

        return df
