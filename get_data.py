import os
from datetime import datetime, timedelta
from dotenv import load_dotenv
import baostock as bs
from alpaca.data import StockHistoricalDataClient
from alpaca.data.requests import StockBarsRequest
from alpaca.data.timeframe import TimeFrame
from alpaca.data.requests import StockLatestQuoteRequest
import pandas as pd

load_dotenv()
api_key = os.getenv("APCA_API_KEY_ID")
secret_key = os.getenv("APCA_API_SECRET_KEY")

# A 股数据源 baostock 相关配置
# period -> baostock frequency：日线 "d"，分钟线 "5"/"15"/"30"/"60"
CN_BS_FREQ = {"1d": "d", "5m": "5", "15m": "15", "30m": "30", "60m": "60"}
# 分钟周期 -> 分钟数，用于增量更新时推算下一步起始时间
CN_MINUTE_PERIODS = {"5m": 5, "15m": 15, "30m": 30, "60m": 60}
# K 线字段
CN_DAILY_FIELDS = "date,code,open,high,low,close,preclose,volume,amount,adjustflag,turn,tradestatus,pctChg,isST"
CN_MINUTE_FIELDS = "date,time,code,open,high,low,close,volume,amount,adjustflag"

_bs_logged_in = False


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


def _ensure_bs_login():
    """确保 baostock 已登录（进程内只登录一次）。"""
    global _bs_logged_in
    if not _bs_logged_in:
        bs.login()
        _bs_logged_in = True


def _to_bs_code(symbol):
    """将 AlphaFeed 风格代码转为 baostock 代码。

    如 "600519.SH" -> "sh.600519"、"000001.SZ" -> "sz.000001"、"920047.BJ" -> "bj.920047"；
    若已是 baostock 形式则原样返回。
    """
    code, sep, suffix = symbol.partition(".")
    if sep and suffix.upper() in ("SH", "SZ", "BJ"):
        return f"{suffix.lower()}.{code}"
    return symbol


def _to_date_str(value):
    """将 datetime / 日期字符串 / 毫秒时间戳统一转为 'YYYY-MM-DD'（baostock 时间参数所需）。"""
    if isinstance(value, str):
        return value[:10]
    if isinstance(value, datetime):
        return value.strftime("%Y-%m-%d")
    # 毫秒时间戳
    return datetime.fromtimestamp(value / 1000).strftime("%Y-%m-%d")


def _bs_normalize(df, is_minute):
    """将 baostock 返回的 DataFrame 转为数值类型，并以时间为索引（索引名 timestamp）。"""
    if df.empty:
        return df

    if is_minute and "time" in df.columns:
        # baostock time 形如 20240701093500000（YYYYMMDDHHMMSSsss），取前 14 位解析
        ts = pd.to_datetime(df["time"].str[:14], format="%Y%m%d%H%M%S", errors="coerce")
        df = df.set_index(ts)
    elif "date" in df.columns:
        df = df.set_index(pd.to_datetime(df["date"], errors="coerce"))

    df.index.name = "timestamp"

    for col in ("open", "high", "low", "close", "preclose", "volume", "amount", "pctChg"):
        if col in df.columns:
            df[col] = pd.to_numeric(df[col], errors="coerce")

    return df.sort_index()


def _fetch_bs_kline(symbol, start_time, end_time, period):
    """按 period 从 baostock 获取 K 线数据，返回以时间为索引的 DataFrame。"""
    _ensure_bs_login()

    freq = CN_BS_FREQ.get(period, period)
    is_minute = freq in ("5", "15", "30", "60")
    fields = CN_MINUTE_FIELDS if is_minute else CN_DAILY_FIELDS

    rs = bs.query_history_k_data_plus(
        _to_bs_code(symbol),
        fields,
        start_date=_to_date_str(start_time),
        end_date=_to_date_str(end_time),
        frequency=freq,
        adjustflag="3",
    )
    if rs.error_code != "0":
        raise RuntimeError(f"baostock 查询失败: {rs.error_code} {rs.error_msg}")

    data_list = []
    while rs.next():
        data_list.append(rs.get_row_data())

    df = pd.DataFrame(data_list, columns=rs.fields)
    return _bs_normalize(df, is_minute)


def get_cn_history_data(symbol, start_time, end_time, period="1d"):
    """获取中国 A 股在某段时间内的历史行情数据并保存为 CSV（数据源：baostock）。

    参数:
        symbol (str): 股票代码，如 "600519.SH"（上交所）/ "000001.SZ"（深交所）
        start_time: 开始时间（datetime / 日期字符串 / 毫秒时间戳均可）
        end_time: 结束时间（datetime / 日期字符串 / 毫秒时间戳均可）
        period (str): K 线周期。日线 "1d"；分钟线 "5m"/"15m"/"30m"/"60m"

    返回:
        pd.DataFrame: 行情数据
    """
    df = _fetch_bs_kline(symbol, start_time, end_time, period)
    df.to_csv(f"{symbol}.csv")
    return df


def get_cn_history_data_parquet(symbol, start_time, end_time,
                                dataset_dir="dataset", minute_period="5m"):
    """获取 A 股日线和分钟级行情数据，分别保存为 Parquet 文件（数据源：baostock）。

    日线数据保存至 dataset/daily/，分钟数据保存至 dataset/minute/。

    参数:
        symbol (str): 股票代码，如 "600519.SH"
        start_time: 开始时间（datetime / 日期字符串 / 毫秒时间戳均可）
        end_time: 结束时间（datetime / 日期字符串 / 毫秒时间戳均可）
        dataset_dir (str): 根目录，默认为 dataset
        minute_period (str): 分钟线周期，可选 "5m"/"15m"/"30m"/"60m"。默认为 "5m"

    返回:
        dict: {"daily": daily_df, "minute": minute_df}
    """
    result = {}

    for label, period, subdir in [
        ("daily", "1d", "daily"),
        ("minute", minute_period, "minute"),
    ]:
        try:
            df = _fetch_bs_kline(symbol, start_time, end_time, period)
        except Exception as e:
            # 某一周期获取失败时跳过，保留其它周期已获取的数据
            print(f"[{symbol}] {label} 获取失败，已跳过: {type(e).__name__}: {e}")
            continue

        # 确保子目录存在
        save_dir = os.path.join(dataset_dir, subdir)
        os.makedirs(save_dir, exist_ok=True)

        file_path = os.path.join(save_dir, f"{symbol}_{subdir}.parquet")
        df.to_parquet(file_path, engine="pyarrow", index=True)
        print(f"[{symbol}] {label} Parquet 文件已保存至: {file_path}")

        result[label] = df

    return result


def update_or_fetch_cn_data(symbol, dataset_dir="dataset", minute_period="5m"):
    """获取或更新某只 A 股的全部行情数据（数据源：baostock）。

    - 如果 dataset 中不存在该 symbol 的数据，则从较早时间开始获取直到当前的
      全部数据（日线 + 分钟线），分别保存为 Parquet 文件。
    - 如果已存在该 symbol 的数据，则只更新到最新时间，将新数据与已有数据
      合并去重后保存。

    参数:
        symbol (str): 股票代码，如 "600519.SH"
        dataset_dir (str): 根目录，默认为 dataset
        minute_period (str): 分钟线周期，可选 "5m"/"15m"/"30m"/"60m"。默认为 "5m"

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
        # baostock 会自动过滤掉上市前的数据，因此用一个足够早的起始时间即可
        start_time = datetime(2000, 1, 1)
        print(f"[{symbol}] 本地未找到数据，从 {start_time.date()} 获取到 {now.date()}")
        return get_cn_history_data_parquet(
            symbol, start_time, now,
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
                    step = timedelta(minutes=CN_MINUTE_PERIODS.get(minute_period, 5))
                start_time = last_ts.to_pydatetime() + step

            print(f"[{symbol}] [{label}] 更新数据：从 {start_time} 到 {now}")

            try:
                new_df = _fetch_bs_kline(symbol, start_time, now, period)
            except Exception as e:
                # 某一周期获取失败时跳过，保留其它周期数据
                print(f"[{symbol}] [{label}] 获取失败，已跳过: {type(e).__name__}: {e}")
                continue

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
