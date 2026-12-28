import os
import pandas as pd
pd.set_option('display.max_columns', None)

def load_data(symbol, start_time=None, end_time=None, freq="daily", market="US", base_dir=r"dataset"):
    """加载指定股票在给定时间范围内的行情数据。

    参数:
        symbol (str): 股票代码，如 "AAPL"
        start_time (str, optional): 开始时间，如 "2026-06-20"。默认为 None（不限制起始）
        end_time (str, optional): 结束时间，如 "2026-06-30"。默认为 None（不限制截止）
        freq (str): 数据频率，"daily"（日线）或 "minute"（分钟级）。默认为 "daily"
        market (str): 市场标识，如 "US"。默认为 "US"
        base_dir (str): 行情数据根目录。默认为 D:\\QuantSystem\\market_data

    返回:
        pd.DataFrame: 符合时间范围的行情数据
    """
    file_path = os.path.join(base_dir, freq, f"{symbol}_{freq}.parquet")

    if not os.path.exists(file_path):
        raise FileNotFoundError(f"未找到行情数据文件: {file_path}")

    df = pd.read_parquet(file_path, engine="pyarrow")

    # Alpaca 返回的数据可能是 MultiIndex（如 symbol, timestamp）
    # 需要先处理为单级 DatetimeIndex 再做时间筛选
    if isinstance(df.index, pd.MultiIndex):
        # 取最后一级作为时间索引，丢弃 symbol 等前缀级别
        df = df.reset_index(level=list(range(df.index.nlevels - 1)))

    if not isinstance(df.index, pd.DatetimeIndex):
        df.index = pd.to_datetime(df.index)

    if start_time is not None:
        start_ts = pd.to_datetime(start_time)
        # 对齐时区：索引有时区则给 start_ts 加上同一时区，反之去掉
        if df.index.tz is not None:
            start_ts = start_ts.tz_localize(df.index.tz)
        df = df[df.index >= start_ts]

    if end_time is not None:
        end_ts = pd.to_datetime(end_time)
        if df.index.tz is not None:
            end_ts = end_ts.tz_localize(df.index.tz)
        df = df[df.index <= end_ts]

    return df


if __name__ == "__main__":
    # 示例：加载 AAPL 在 2026-06-20 至 2026-06-30 的日线数据
    df = load_data("RKLB", start_time="2026-06-20", end_time="2026-06-30", freq="daily")
    print(df)
