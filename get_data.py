import os
from datetime import datetime, timedelta
from dotenv import load_dotenv
from alpaca.data import StockHistoricalDataClient
from alpaca.data.requests import StockBarsRequest
from alpaca.data.timeframe import TimeFrame
from alpaca.data.requests import StockLatestQuoteRequest
import pandas as pd

load_dotenv()
api_key = os.getenv("APCA_API_KEY_ID")
secret_key = os.getenv("APCA_API_SECRET_KEY")


def get_history_data(symbol, start_time, end_time):
    client = StockHistoricalDataClient(
        api_key=api_key,
        secret_key=secret_key
    )

    request = StockBarsRequest(
        symbol_or_symbols=symbol,
        timeframe=TimeFrame.Minute,
        start=start_time,
        end=end_time
    )
    bars = client.get_stock_bars(request)
    df = bars.df
    df.to_csv(f"{symbol}.csv")
    return df


def get_history_data_parquet(symbol, start_time, end_time, dataset_dir="dataset"):
    """获取日线和分钟级行情数据，分别保存为 Parquet 文件。

    日线数据保存至 dataset/daily/，分钟数据保存至 dataset/minute/。

    参数:
        symbol (str): 股票代码
        start_time: 开始时间
        end_time: 结束时间
        dataset_dir (str): 根目录，默认为 dataset

    返回:
        dict: {"daily": daily_df, "minute": minute_df}
    """
    client = StockHistoricalDataClient(
        api_key=api_key,
        secret_key=secret_key
    )

    result = {}

    for label, timeframe, subdir in [
        ("daily", TimeFrame.Day, "daily"),
        ("minute", TimeFrame.Minute, "minute"),
    ]:
        request = StockBarsRequest(
            symbol_or_symbols=symbol,
            timeframe=timeframe,
            start=start_time,
            end=end_time
        )
        bars = client.get_stock_bars(request)
        df = bars.df

        # 确保子目录存在
        save_dir = os.path.join(dataset_dir, subdir)
        os.makedirs(save_dir, exist_ok=True)

        file_path = os.path.join(save_dir, f"{symbol}_{subdir}.parquet")
        df.to_parquet(file_path, engine="pyarrow", index=True)
        print(f"{label} Parquet 文件已保存至: {file_path}")

        result[label] = df

    return result


def update_or_fetch_data(symbol, dataset_dir="dataset"):
    """获取或更新某只股票的全部行情数据。

    - 如果 dataset 中不存在该 symbol 的数据，则从该股票上市日期开始
      获取直到当前的全部数据（日线 + 分钟线），分别保存为 Parquet 文件。
    - 如果已存在该 symbol 的数据，则只更新到最后交易日，将新数据与
      已有数据合并去重后保存。

    参数:
        symbol (str): 股票代码
        dataset_dir (str): 根目录，默认为 dataset

    返回:
        dict: {"daily": daily_df, "minute": minute_df} 更新后的完整数据
    """
    now = datetime.now()

    # 检查 daily / minute 两个子目录下是否存在该 symbol 的 parquet 文件
    subdirs = {"daily": "daily", "minute": "minute"}
    existing = {}
    missing = []
    for label, subdir in subdirs.items():
        file_path = os.path.join(dataset_dir, subdir, f"{symbol}_{subdir}.parquet")
        if os.path.exists(file_path):
            existing[label] = file_path
        else:
            missing.append(label)

    if missing:
        # 不存在：从上市日期开始拉取全部数据
        # Alpaca 会自动过滤掉上市前的数据，因此用一个足够早的起始时间即可
        start_time = datetime(2000, 1, 1)
        end_time = now - timedelta(days=1)
        print(f"[{symbol}] 本地未找到数据，从 {start_time.date()} 获取到 {end_time.date()}")
        return get_history_data_parquet(
            symbol, start_time, end_time, dataset_dir=dataset_dir
        )
    else:
        # 已存在：更新到最后交易日
        result = {}
        for label, timeframe, subdir in [
            ("daily", TimeFrame.Day, "daily"),
            ("minute", TimeFrame.Minute, "minute"),
        ]:
            file_path = existing[label]
            old_df = pd.read_parquet(file_path, engine="pyarrow")

            # 找到已有数据的最后时间戳
            if old_df.empty:
                start_time = datetime(2000, 1, 1)
            else:
                idx = old_df.index
                # 索引可能是 MultiIndex (symbol, timestamp) 或单层 timestamp
                if isinstance(idx, pd.MultiIndex):
                    ts_index = idx.get_level_values(-1)
                else:
                    ts_index = idx
                last_ts = pd.to_datetime(ts_index).max()
                # 从最后时间戳往后略取一点，避免重复
                start_time = last_ts.to_pydatetime() + timedelta(minutes=1)

            # API 权限无法获取真实实时数据，结束时间前推 15 分钟
            end_time = now - timedelta(days=1)
            print(f"[{symbol}] [{label}] 更新数据：从 {start_time} 到 {end_time}")

            client = StockHistoricalDataClient(
                api_key=api_key,
                secret_key=secret_key
            )
            request = StockBarsRequest(
                symbol_or_symbols=symbol,
                timeframe=timeframe,
                start=start_time,
                end=end_time
            )
            bars = client.get_stock_bars(request)
            new_df = bars.df

            # 合并去重
            if not new_df.empty:
                combined = pd.concat([old_df, new_df])
                # 去重：按索引去重，保留最后一条
                if isinstance(combined.index, pd.MultiIndex):
                    combined = combined[~combined.index.duplicated(keep="last")]
                else:
                    combined = combined[~combined.index.duplicated(keep="last")]
                combined = combined.sort_index()
            else:
                combined = old_df.sort_index()

            save_dir = os.path.join(dataset_dir, subdir)
            os.makedirs(save_dir, exist_ok=True)
            combined.to_parquet(file_path, engine="pyarrow", index=True)
            print(f"[{symbol}] [{label}] 已更新并保存至: {file_path}")

            result[label] = combined

        return result


if __name__ == "__main__":
    update_or_fetch_data("RKLB")
