import os
from datetime import datetime, timedelta
from dotenv import load_dotenv
from alphafeed import AlphaFeed
from alpaca.data import StockHistoricalDataClient
from alpaca.data.requests import StockBarsRequest
from alpaca.data.timeframe import TimeFrame
from alpaca.data.requests import StockLatestQuoteRequest
import pandas as pd

load_dotenv()
api_key = os.getenv("APCA_API_KEY_ID")
secret_key = os.getenv("APCA_API_SECRET_KEY")

# AlphaFeed 用于获取中国 A 股（沪深京）行情
af = AlphaFeed(api_key=os.getenv("API_KEY"))

# AlphaFeed 分钟周期 -> 分钟数，用于增量更新时推算下一步起始时间
CN_MINUTE_PERIODS = {"1m": 1, "5m": 5, "15m": 15, "30m": 30, "60m": 60}

# AlphaFeed 单次返回的 K 线数量上限（默认 100，此处取最大 10000）
CN_MAX_COUNT = 10000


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


def _to_ms(value):
    """将 datetime / 日期字符串 / 毫秒时间戳统一转为毫秒时间戳（AlphaFeed 时间参数所需）。"""
    if isinstance(value, str):
        value = datetime.fromisoformat(value)
    if isinstance(value, datetime):
        return int(value.timestamp() * 1000)
    return int(value)


def _cn_normalize(df):
    """将 AlphaFeed 返回的 DataFrame 统一以时间为索引，便于合并去重与本地加载。

    优先使用 trade_time 列（日线为当日 0 点、分钟线为对应分钟），退回到 trade_date。
    """
    if "trade_time" in df.columns:
        time_col = "trade_time"
    elif "trade_date" in df.columns:
        time_col = "trade_date"
    else:
        return df

    df[time_col] = pd.to_datetime(df[time_col])
    df = df.set_index(time_col)
    df.index.name = "timestamp"
    return df.sort_index()


def get_cn_history_data(symbol, start_time, end_time, period="1m"):
    """获取中国 A 股在某段时间内的历史行情数据并保存为 CSV。

    参数:
        symbol (str): 股票代码，如 "600519.SH"（上交所）/ "000001.SZ"（深交所）
        start_time: 开始时间（datetime / 日期字符串 / 毫秒时间戳均可）
        end_time: 结束时间（datetime / 日期字符串 / 毫秒时间戳均可）
        period (str): K 线周期。日线 "1d"/"1w"/"1M"/"1Q"/"1Y"；
                      分钟线 "1m"/"5m"/"15m"/"30m"/"60m"。默认为 "1m"

    返回:
        pd.DataFrame: 行情数据
    """
    df = af.klines.get(
        symbol,
        period=period,
        count=CN_MAX_COUNT,
        start_time=_to_ms(start_time),
        end_time=_to_ms(end_time),
        to_dataframe=True,
    )
    df = _cn_normalize(df)
    df.to_csv(f"{symbol}.csv")
    return df


def get_cn_history_data_parquet(symbol, start_time, end_time,
                                dataset_dir="dataset", minute_period="1m"):
    """获取 A 股日线和分钟级行情数据，分别保存为 Parquet 文件。

    日线数据保存至 dataset/daily/，分钟数据保存至 dataset/minute/。

    参数:
        symbol (str): 股票代码，如 "600519.SH"
        start_time: 开始时间（datetime / 日期字符串 / 毫秒时间戳均可）
        end_time: 结束时间（datetime / 日期字符串 / 毫秒时间戳均可）
        dataset_dir (str): 根目录，默认为 dataset
        minute_period (str): 分钟线周期，可选 "1m"/"5m"/"15m"/"30m"/"60m"。默认为 "1m"

    返回:
        dict: {"daily": daily_df, "minute": minute_df}
    """
    result = {}

    for label, period, subdir in [
        ("daily", "1d", "daily"),
        ("minute", minute_period, "minute"),
    ]:
        try:
            df = af.klines.get(
                symbol,
                period=period,
                count=CN_MAX_COUNT,
                start_time=_to_ms(start_time),
                end_time=_to_ms(end_time),
                to_dataframe=True,
            )
        except Exception as e:
            # 分钟 K 线可能因账号权限不足而失败，此时跳过该周期，保留已获取的日线
            print(f"[{symbol}] {label} 获取失败，已跳过: {type(e).__name__}: {e}")
            continue

        df = _cn_normalize(df)

        # 确保子目录存在
        save_dir = os.path.join(dataset_dir, subdir)
        os.makedirs(save_dir, exist_ok=True)

        file_path = os.path.join(save_dir, f"{symbol}_{subdir}.parquet")
        df.to_parquet(file_path, engine="pyarrow", index=True)
        print(f"[{symbol}] {label} Parquet 文件已保存至: {file_path}")

        result[label] = df

    return result


def update_or_fetch_cn_data(symbol, dataset_dir="dataset", minute_period="1m"):
    """获取或更新某只 A 股的全部行情数据。

    - 如果 dataset 中不存在该 symbol 的数据，则从较早时间开始获取直到当前的
      全部数据（日线 + 分钟线），分别保存为 Parquet 文件。
    - 如果已存在该 symbol 的数据，则只更新到最新时间，将新数据与已有数据
      合并去重后保存。

    参数:
        symbol (str): 股票代码，如 "600519.SH"
        dataset_dir (str): 根目录，默认为 dataset
        minute_period (str): 分钟线周期，可选 "1m"/"5m"/"15m"/"30m"/"60m"。默认为 "1m"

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
        # 不存在：从较早时间开始拉取全部数据
        # AlphaFeed 会自动过滤掉上市前的数据，因此用一个足够早的起始时间即可
        start_time = datetime(2000, 1, 1)
        end_time = now
        print(f"[{symbol}] 本地未找到数据，从 {start_time.date()} 获取到 {end_time.date()}")
        return get_cn_history_data_parquet(
            symbol, start_time, end_time,
            dataset_dir=dataset_dir, minute_period=minute_period,
        )
    else:
        # 已存在：增量更新
        result = {}
        for label, period, subdir in [
            ("daily", "1d", "daily"),
            ("minute", minute_period, "minute"),
        ]:
            file_path = existing[label]
            old_df = pd.read_parquet(file_path, engine="pyarrow")

            # 找到已有数据的最后时间戳
            if old_df.empty:
                start_time = datetime(2000, 1, 1)
            else:
                ts_index = old_df.index
                # 索引可能是 MultiIndex (symbol, timestamp) 或单层 timestamp
                if isinstance(ts_index, pd.MultiIndex):
                    ts_index = ts_index.get_level_values(-1)
                last_ts = pd.to_datetime(ts_index).max()
                # 日线按天后推，分钟线按周期分钟数后推，避免重复
                if label == "daily":
                    step = timedelta(days=1)
                else:
                    step = timedelta(minutes=CN_MINUTE_PERIODS.get(minute_period, 1))
                start_time = last_ts.to_pydatetime() + step

            end_time = now
            print(f"[{symbol}] [{label}] 更新数据：从 {start_time} 到 {end_time}")

            try:
                df = af.klines.get(
                    symbol,
                    period=period,
                    count=CN_MAX_COUNT,
                    start_time=_to_ms(start_time),
                    end_time=_to_ms(end_time),
                    to_dataframe=True,
                )
            except Exception as e:
                # 分钟 K 线可能因账号权限不足而失败，此时跳过该周期，保留日线
                print(f"[{symbol}] [{label}] 获取失败，已跳过: {type(e).__name__}: {e}")
                continue
            new_df = _cn_normalize(df)

            # 合并去重
            if not new_df.empty:
                combined = pd.concat([old_df, new_df])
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
