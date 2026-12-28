import pandas as pd
import numpy as np
from typing import Optional


class Indicator:
    """指标计算类，包含各种技术指标的静态计算方法。"""

    @staticmethod
    def ma(data: pd.Series, period: int = 20) -> pd.Series:
        """
        简单移动平均线（SMA）。

        Parameters
        ----------
        data : pd.Series
            价格序列（如收盘价）。
        period : int
            移动平均周期（天数），默认为 20。

        Returns
        -------
        pd.Series
            移动平均线序列。
        """
        return data.rolling(window=period).mean()

    @staticmethod
    def ema(data: pd.Series, period: int = 20) -> pd.Series:
        """
        指数移动平均线（EMA）。

        Parameters
        ----------
        data : pd.Series
            价格序列（如收盘价）。
        period : int
            EMA 周期（天数），默认为 20。

        Returns
        -------
        pd.Series
            指数移动平均线序列。
        """
        return data.ewm(span=period, adjust=False).mean()

    @staticmethod
    def rsi(data: pd.Series, period: int = 14) -> pd.Series:
        """
        相对强弱指标（RSI）。

        Parameters
        ----------
        data : pd.Series
            价格序列（如收盘价）。
        period : int
            RSI 周期（天数），默认为 14。

        Returns
        -------
        pd.Series
            RSI 值序列（0-100）。
        """
        delta = data.diff()
        gain = delta.clip(lower=0)
        loss = -delta.clip(upper=0)
        avg_gain = gain.ewm(alpha=1 / period, adjust=False).mean()
        avg_loss = loss.ewm(alpha=1 / period, adjust=False).mean()
        rs = avg_gain / avg_loss
        rsi = 100.0 - (100.0 / (1.0 + rs))
        return rsi

    @staticmethod
    def macd(
        data: pd.Series,
        fast_period: int = 12,
        slow_period: int = 26,
        signal_period: int = 9,
    ) -> pd.DataFrame:
        """
        MACD 指标（指数平滑异同移动平均线）。

        Parameters
        ----------
        data : pd.Series
            价格序列（如收盘价）。
        fast_period : int
            快线周期，默认 12。
        slow_period : int
            慢线周期，默认 26。
        signal_period : int
            信号线周期，默认 9。

        Returns
        -------
        pd.DataFrame
            包含 'macd'、'signal'、'histogram' 三列。
        """
        ema_fast = data.ewm(span=fast_period, adjust=False).mean()
        ema_slow = data.ewm(span=slow_period, adjust=False).mean()
        macd_line = ema_fast - ema_slow
        signal_line = macd_line.ewm(span=signal_period, adjust=False).mean()
        histogram = macd_line - signal_line
        return pd.DataFrame({
            "macd": macd_line,
            "signal": signal_line,
            "histogram": histogram,
        })