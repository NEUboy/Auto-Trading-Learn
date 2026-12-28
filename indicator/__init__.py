"""
指标模块 —— 对外提供所有技术指标计算方法。

使用方式:
    from indicator import Indicator
    ma_20 = Indicator.ma(close_prices, period=20)
    ema_12 = Indicator.ema(close_prices, period=12)
    rsi_14 = Indicator.rsi(close_prices, period=14)
    macd_df = Indicator.macd(close_prices, fast_period=12, slow_period=26, signal_period=9)
"""

from .indicator import Indicator

# 对外暴露的指标名称及对应方法映射
# key: 显示名称, value: (方法引用, 描述)
EXPOSED_INDICATORS = {
    "MA":    (Indicator.ma,   "简单移动平均线"),
    "EMA":   (Indicator.ema,  "指数移动平均线"),
    "RSI":   (Indicator.rsi,  "相对强弱指标"),
    "MACD":  (Indicator.macd, "指数平滑异同移动平均线"),
}

__all__ = ["Indicator", "EXPOSED_INDICATORS"]