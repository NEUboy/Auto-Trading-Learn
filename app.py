import os
import sys
import threading
import webbrowser
import pandas as pd
import numpy as np
from flask import Flask, jsonify, request, send_file

from load_data import load_data
from get_data import update_or_fetch_data, update_or_fetch_cn_data
from strategy import list_strategies, get_strategy
from indicator import Indicator, EXPOSED_INDICATORS

# 兼容 PyInstaller 打包：frozen 时用可执行文件所在目录，否则用脚本目录
BASE_DIR = os.path.dirname(sys.executable) if getattr(sys, "frozen", False) else os.path.dirname(__file__)

app = Flask(__name__, template_folder=os.path.join(BASE_DIR, "templates"))

DATASET_DIR = os.path.join(BASE_DIR, "dataset")

def _list_symbols():
    """扫描 dataset 目录，返回已下载的股票代码列表。"""
    symbols = set()
    for freq in ("daily", "minute"):
        d = os.path.join(DATASET_DIR, freq)
        if not os.path.isdir(d):
            continue
        for f in os.listdir(d):
            if f.endswith(".parquet"):
                # 文件名格式: {symbol}_{freq}.parquet
                name = f[: -len(f"_{freq}.parquet")]
                symbols.add(name)
    return sorted(symbols)

def _resample_klines(df, period):
    """将日线 DataFrame 按每 period 根聚合为更大周期的 K 线。

    合并规则:
        open   = 第一根的 open
        high   = period 内最高 high
        low    = period 内最低 low
        close  = 最后一根的 close
        volume = period 内 volume 之和
    时间戳取每组第一根的时间，确保 lightweight-charts 能正确渲染。
    """
    group_keys = np.arange(len(df)) // period
    groups = df.groupby(group_keys)

    agg = groups.agg({
        "open": "first",
        "high": "max",
        "low": "min",
        "close": "last",
        "volume": "sum",
    })

    # 保留其他列（如 trade_count, vwap, symbol）取首条
    other_cols = [c for c in df.columns if c not in ("open", "high", "low", "close", "volume")]
    if other_cols:
        other = groups[other_cols].first()
        agg = pd.concat([agg, other], axis=1)

    # 用每组第一根的时间戳作为索引（而非 0,1,2... 整数）
    first_times = df.index.to_series().groupby(group_keys).first()
    agg.index = first_times.values
    # 确保索引是 DatetimeIndex
    agg.index = pd.to_datetime(agg.index)
    if agg.index.tz is None and df.index.tz is not None:
        agg.index = agg.index.tz_localize(df.index.tz)

    return agg


def _resample_minute_klines(df, minutes):
    """将分钟级 K 线 DataFrame 按指定分钟数聚合为更大周期的 K 线。

    相较于 `_resample_klines` 的"按行数简单分组"，本方法基于实际时间戳
    重采样，能正确处理跨交易日、盘中缺口等场景。

    Args:
        df: 分钟级 K 线 DataFrame，索引必须为 DatetimeIndex（带时区）。
        minutes: 目标周期分钟数，常用值: 5, 10, 30, 60, 120, 240, 480, 720。

    合并规则:
        open   = 每组第一根的 open
        high   = 每组内最高 high
        low    = 每组内最低 low
        close  = 每组最后一根的 close
        volume = 每组内 volume 之和
    时间戳取每组第一根的时间。
    """
    if df.empty:
        return df

    if not isinstance(df.index, pd.DatetimeIndex):
        raise TypeError("_resample_minute_klines 要求 DataFrame 索引为 DatetimeIndex")

    # 以目标周期对齐时间戳作为分组键，再取每组第一根的实际时间作为输出索引
    grouped = df.groupby(pd.Grouper(freq=f"{minutes}min"))

    agg = grouped.agg({
        "open": "first",
        "high": "max",
        "low": "min",
        "close": "last",
        "volume": "sum",
    })

    # 保留其他列（如 trade_count, vwap, symbol）取首条
    other_cols = [c for c in df.columns if c not in ("open", "high", "low", "close", "volume")]
    if other_cols:
        other = grouped[other_cols].first()
        agg = pd.concat([agg, other], axis=1)

    # 丢弃全为 NaN 的组（非交易时段产生的空桶）
    agg = agg.dropna(how="all", subset=["open", "high", "low", "close"])

    # 保留时区信息
    if agg.index.tz is None and df.index.tz is not None:
        agg.index = agg.index.tz_localize(df.index.tz)

    return agg


@app.route("/")
def index():
    return send_file(os.path.join(BASE_DIR, "templates", "index.html"))


def _symbol_market(symbol):
    """根据代码后缀判断所属市场：A 股（.SH/.SZ/.BJ）返回 'cn'，其余（美股）返回 'us'。"""
    m = symbol.upper()
    if m.endswith(".US"):
        return "us"
    for suffix in (".SH", ".SZ", ".BJ"):
        if m.endswith(suffix):
            return "cn"
    return "us"


@app.route("/api/symbols")
def api_symbols():
    market = request.args.get("market", "us")
    symbols = _list_symbols()
    if market in ("us", "cn"):
        symbols = [s for s in symbols if _symbol_market(s) == market]
    return jsonify(symbols)


@app.route("/api/data")
def api_data():
    """返回指定 symbol 的行情数据。

    参数:
        symbol: 股票代码
        freq:   daily | minute  (默认 daily)
        period: 聚合周期
                freq=daily 时: 1=日线(默认), 2=2日, 5=周线, 15=半月线, 30=月线
                freq=minute 时: 1=1分钟(默认), 5=5min, 10=10min, 30=30min,
                                60=1小时, 120=2小时, 240=4小时, 480=8小时, 720=12小时
        offset: 从聚合后数据末尾往前偏移的根数，默认 0（取最近 500 根）
                offset=500 表示取倒数第 501~1000 根
    """
    symbol = request.args.get("symbol", "").upper()
    freq = request.args.get("freq", "daily")
    period = request.args.get("period", "1")
    offset = request.args.get("offset", "0")

    if not symbol:
        return jsonify({"error": "缺少 symbol 参数"}), 400
    if freq not in ("daily", "minute"):
        return jsonify({"error": "freq 只能为 daily 或 minute"}), 400

    try:
        period = int(period)
    except ValueError:
        return jsonify({"error": "period 必须为整数"}), 400

    try:
        offset = int(offset)
        if offset < 0:
            offset = 0
    except ValueError:
        return jsonify({"error": "offset 必须为非负整数"}), 400

    # 周期聚合：日线用 _resample_klines（按行数分组），分钟线用 _resample_minute_klines（按时间重采样）
    # 加载数据并统一索引为 DatetimeIndex
    try:
        df = load_data(symbol, freq=freq, base_dir=DATASET_DIR)
    except FileNotFoundError as e:
        return jsonify({"error": str(e)}), 404

    if df.empty:
        return jsonify({"data": [], "total": 0})

    if isinstance(df.index, pd.MultiIndex):
        df = df.reset_index(level=list(range(df.index.nlevels - 1)))
    if not isinstance(df.index, pd.DatetimeIndex):
        df.index = pd.to_datetime(df.index)

    if period > 1 and freq == "daily":
        df = _resample_klines(df, period)
    elif freq == "minute" and period > 1:
        df = _resample_minute_klines(df, period)

    total = len(df)
    page_size = 500

    # offset 表示从末尾往前的偏移量，取对应区间的 500 根
    end_pos = len(df) - offset
    start_pos = end_pos - page_size
    if end_pos <= 0:
        return jsonify({"data": [], "total": total})
    if start_pos < 0:
        start_pos = 0
    df = df.iloc[start_pos:end_pos]

    # 转为 lightweight-charts 需要的格式: {time, open, high, low, close, volume}
    # 日线及聚合周期用 business day 字符串 'YYYY-MM-DD'，分钟线用 UNIX 时间戳
    records = []
    use_business_day = (freq == "daily")
    for ts, row in df.iterrows():
        ts = pd.to_datetime(ts)
        if use_business_day:
            # 去掉时区，取 UTC 日期，避免不同时区导致日期偏移
            if ts.tz is not None:
                ts = ts.tz_convert("UTC")
            time_val = ts.strftime("%Y-%m-%d")
        else:
            time_val = int(ts.timestamp())
        records.append({
            "time": time_val,
            "open": round(float(row["open"]), 2),
            "high": round(float(row["high"]), 2),
            "low": round(float(row["low"]), 2),
            "close": round(float(row["close"]), 2),
            "volume": int(row["volume"]),
        })

    # 返回是否还有更早/更晚的数据，供前端判断是否继续加载
    has_more_before = start_pos > 0
    has_more_after = end_pos < total

    return jsonify({
        "data": records,
        "total": total,
        "offset": offset,
        "has_more_before": has_more_before,
        "has_more_after": has_more_after,
    })


@app.route("/api/strategies")
def api_strategies():
    """返回已注册的交易策略名称列表。"""
    return jsonify(list_strategies())


@app.route("/api/indicator")
def api_indicator():
    """计算并返回指定技术指标数据。

    参数:
        symbol           : 股票代码
        freq             : daily | minute (默认 daily)
        period           : K 线聚合周期 (默认 1)
        indicator        : 指标名称, 如 MA, EMA
        indicator_period : 指标参数周期 (默认 20)

    返回:
        data : [{time, value}, ...]  全部数据的指标值
    """
    symbol = request.args.get("symbol", "").upper()
    freq = request.args.get("freq", "daily")
    period = request.args.get("period", "1")
    indicator_name = (request.args.get("indicator") or "").upper()
    indicator_period = int(request.args.get("indicator_period") or 20)

    if not symbol:
        return jsonify({"error": "缺少 symbol 参数"}), 400
    if freq not in ("daily", "minute"):
        return jsonify({"error": "freq 只能为 daily 或 minute"}), 400
    if indicator_name not in EXPOSED_INDICATORS:
        return jsonify({"error": f"不支持的指标: {indicator_name}，可选: {list(EXPOSED_INDICATORS.keys())}"}), 400

    try:
        period = int(period)
    except ValueError:
        return jsonify({"error": "period 必须为整数"}), 400

    # 加载并聚合数据（与 /api/data 逻辑一致）
    try:
        df = load_data(symbol, freq=freq, base_dir=DATASET_DIR)
    except FileNotFoundError as e:
        return jsonify({"error": str(e)}), 404

    if df.empty:
        return jsonify({"data": []})

    if isinstance(df.index, pd.MultiIndex):
        df = df.reset_index(level=list(range(df.index.nlevels - 1)))
    if not isinstance(df.index, pd.DatetimeIndex):
        df.index = pd.to_datetime(df.index)

    if period > 1 and freq == "daily":
        df = _resample_klines(df, period)
    elif freq == "minute" and period > 1:
        df = _resample_minute_klines(df, period)

    # 计算指标
    indicator_func = EXPOSED_INDICATORS[indicator_name][0]

    use_business_day = (freq == "daily")
    records = []

    if indicator_name == "MACD":
        # MACD 需要额外参数，且返回 DataFrame
        macd_fast = int(request.args.get("macd_fast") or 12)
        macd_slow = int(request.args.get("macd_slow") or 26)
        macd_signal = int(request.args.get("macd_signal") or 9)
        macd_df = indicator_func(df["close"], fast_period=macd_fast, slow_period=macd_slow, signal_period=macd_signal)

        for ts, row in macd_df.iterrows():
            if pd.isna(row.get("macd")):
                continue
            ts = pd.to_datetime(ts)
            if use_business_day:
                if ts.tz is not None:
                    ts = ts.tz_convert("UTC")
                time_val = ts.strftime("%Y-%m-%d")
            else:
                time_val = int(ts.timestamp())
            records.append({
                "time": time_val,
                "macd": round(float(row["macd"]), 4),
                "signal": round(float(row["signal"]), 4),
                "histogram": round(float(row["histogram"]), 4),
            })
    else:
        # MA / EMA / RSI：返回 pd.Series
        indicator_values = indicator_func(df["close"], period=indicator_period)

        for ts, val in indicator_values.items():
            if pd.isna(val):
                continue
            ts = pd.to_datetime(ts)
            if use_business_day:
                if ts.tz is not None:
                    ts = ts.tz_convert("UTC")
                time_val = ts.strftime("%Y-%m-%d")
            else:
                time_val = int(ts.timestamp())
            records.append({
                "time": time_val,
                "value": round(float(val), 2),
            })

    return jsonify({"data": records})


@app.route("/api/update_data", methods=["POST"])
def api_update_data():
    """获取或更新指定股票的行情数据。

    请求 JSON:
        symbol: 股票代码
        market: us | cn，缺省时按代码后缀自动判断（.SH/.SZ/.BJ 视为 A 股）

    如果本地不存在该 symbol 的数据，则从上市起全量拉取（日线+分钟线）；
    如果已存在，则增量更新到最后交易日。

    返回:
        symbol : 股票代码
        daily  : 日线数据条数
        minute : 分钟线数据条数
    """
    body = request.get_json(silent=True) or {}
    symbol = (body.get("symbol") or "").upper()

    if not symbol:
        return jsonify({"error": "缺少 symbol 参数"}), 400

    # A 股代码带 .SH/.SZ/.BJ 后缀，直接按后缀路由到 AlphaFeed，避免误走美股(Alpaca)通道
    detected = _symbol_market(symbol)
    market = "cn" if detected == "cn" else (body.get("market") or detected)

    try:
        if market == "cn":
            result = update_or_fetch_cn_data(symbol, dataset_dir=DATASET_DIR)
        else:
            result = update_or_fetch_data(symbol, dataset_dir=DATASET_DIR)
    except BaseException as e:
        return jsonify({"error": f"获取数据失败: {type(e).__name__}: {e}"}), 500

    daily_count = len(result.get("daily", [])) if result.get("daily") is not None else 0
    minute_count = len(result.get("minute", [])) if result.get("minute") is not None else 0

    return jsonify({
        "symbol": symbol,
        "daily": daily_count,
        "minute": minute_count,
    })


@app.route("/api/backtest", methods=["POST"])
def api_backtest():
    """执行策略回测。

    请求 JSON:
        symbol       : 股票代码
        strategy     : 策略名称
        freq         : daily | minute (默认 daily)
        period       : 聚合周期，与页面选择一致（默认 1）
        start        : 起始日期 YYYY-MM-DD (可选)
        end          : 结束日期 YYYY-MM-DD (可选)
        capital      : 初始资金 (默认 100000)
        take_profit  : 止盈比例，0~1 之间 (默认 0.20)
        stop_loss    : 止损比例，0~1 之间 (默认 0.05)

    返回:
        stats : 统计指标字典
        trades: 交易明细列表 [{time, action, price, holdings, cash, total}]
        equity: 净值曲线 [{time, total}]
    """
    body = request.get_json(silent=True) or {}
    symbol = (body.get("symbol") or "").upper()
    strat_name = body.get("strategy") or ""
    freq = body.get("freq") or "daily"
    period = body.get("period") or 1
    start = body.get("start") or None
    end = body.get("end") or None
    capital = float(body.get("capital") or 100000)
    take_profit = float(body.get("take_profit") or 0.20)
    stop_loss = float(body.get("stop_loss") or 0.05)

    if not symbol:
        return jsonify({"error": "缺少 symbol 参数"}), 400
    if not strat_name:
        return jsonify({"error": "缺少 strategy 参数"}), 400
    if freq not in ("daily", "minute"):
        return jsonify({"error": "freq 只能为 daily 或 minute"}), 400

    try:
        period = int(period)
        if period < 1:
            period = 1
    except (ValueError, TypeError):
        return jsonify({"error": "period 必须为正整数"}), 400

    # 获取策略类
    try:
        StratCls = get_strategy(strat_name)
    except KeyError as e:
        return jsonify({"error": str(e)}), 400

    # 加载行情数据（按起止时间筛选）
    try:
        df = load_data(symbol, start_time=start, end_time=end, freq=freq, base_dir=DATASET_DIR)
    except FileNotFoundError as e:
        return jsonify({"error": str(e)}), 404

    if df.empty:
        return jsonify({"error": "指定时间范围内无数据"}), 400

    # 统一索引为 DatetimeIndex
    if isinstance(df.index, pd.MultiIndex):
        df = df.reset_index(level=list(range(df.index.nlevels - 1)))
    if not isinstance(df.index, pd.DatetimeIndex):
        df.index = pd.to_datetime(df.index)

    # 按页面选择的周期聚合 K 线，使回测频率与页面展示一致
    if period > 1 and freq == "daily":
        df = _resample_klines(df, period)
    elif freq == "minute" and period > 1:
        df = _resample_minute_klines(df, period)

    # 执行回测
    strat = StratCls(capital=capital, take_profit=take_profit, stop_loss=stop_loss)
    try:
        result_df, stats = strat.backtest(df, capital=capital)
    except Exception as e:
        return jsonify({"error": f"回测执行失败: {e}"}), 500

    # 序列化时间索引
    use_business_day = (freq == "daily")

    def fmt_time(ts):
        """格式化为可读字符串，用于交易明细表格展示。"""
        ts = pd.to_datetime(ts)
        if use_business_day:
            if ts.tz is not None:
                ts = ts.tz_convert("UTC")
            return ts.strftime("%Y-%m-%d")
        else:
            if ts.tz is not None:
                ts = ts.tz_convert("UTC")
            return ts.strftime("%Y-%m-%d %H:%M")

    def fmt_chart_time(ts):
        """格式化为 lightweight-charts 所需的时间格式。
        日线返回 'YYYY-MM-DD' 字符串，分钟线返回 UNIX 时间戳（秒）。
        """
        ts = pd.to_datetime(ts)
        if use_business_day:
            if ts.tz is not None:
                ts = ts.tz_convert("UTC")
            return ts.strftime("%Y-%m-%d")
        else:
            if ts.tz is not None:
                ts = ts.tz_convert("UTC")
            return int(ts.timestamp())

    # 交易明细（买入/卖出/止盈/止损）
    trades = []
    for ts, row in result_df.iterrows():
        if row["action"] in ("buy", "sell", "take_profit", "stop_loss"):
            trades.append({
                "time": fmt_time(ts),
                "action": row["action"],
                "price": round(float(row["close"]), 2),
                "holdings": int(row["holdings"]),
                "cash": float(row["cash"]),
                "total": float(row["total"]),
            })

    # 净值曲线（lightweight-charts 需要时间戳或日期字符串）
    equity = []
    for ts, row in result_df.iterrows():
        equity.append({
            "time": fmt_chart_time(ts),
            "total": float(row["total"]),
        })

    return jsonify({
        "stats": stats,
        "trades": trades,
        "equity": equity,
    })

if __name__ == "__main__":
    PORT = 5000
    # 延迟打开浏览器，等待 Flask 服务就绪
    threading.Timer(1.0, lambda: webbrowser.open(f"http://localhost:{PORT}")).start()
    print(f"服务启动中... 浏览器将自动打开 http://localhost:{PORT}")
    print(f"如未自动打开，请手动访问 http://localhost:{PORT}")
    app.run(debug=False, port=PORT)
