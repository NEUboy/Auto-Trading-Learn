"""机器学习策略训练脚本。

使用方式:
    # 训练指定策略（需已注册到 _STRATEGY_REGISTRY）
    python train.py --strategy ml_base --symbol AAPL --freq daily

    # 指定时间范围与模型保存路径
    python train.py --strategy ml_base --symbol RKLB --start 2020-01-01 --end 2026-01-01 --out models/rklb_model.pkl

    # 加载已有模型继续训练或仅查看信息（load + predict 示例）
    python train.py --strategy ml_base --symbol AAPL --load models/aapl_model.pkl

说明:
    - 训练数据通过 load_data 从 dataset/ 加载，与回测/可视化共用同一数据源
    - 训练完成后模型自动保存到 models/{strategy}_{symbol}.pkl（可用 --out 覆盖）
    - 脚本仅负责组装数据与策略实例、调用 fit/save_model；
      具体特征/标签/模型由各 MLStrategyBase 子类定义
"""
import argparse
import os

from load_data import load_data
from strategy import get_strategy, list_strategies


def parse_args():
    """解析命令行参数。"""
    parser = argparse.ArgumentParser(
        description="机器学习策略训练脚本：加载行情数据，训练指定策略并保存模型"
    )
    parser.add_argument(
        "--strategy", required=True,
        help=f"策略名称（已注册: {[s['key'] for s in list_strategies()]}）"
    )
    parser.add_argument(
        "--symbol", required=True,
        help="股票代码，如 AAPL（需已在 dataset/ 下存在对应 parquet）"
    )
    parser.add_argument("--freq", default="daily", choices=["daily", "minute"],
                        help="数据频率：daily 或 minute（默认 daily）")
    parser.add_argument("--start", default=None,
                        help="训练数据起始时间，如 2020-01-01（默认不限）")
    parser.add_argument("--end", default=None,
                        help="训练数据结束时间，如 2026-01-01（默认不限）")
    parser.add_argument("--period", type=int, default=1,
                        help="K 线聚合周期，1=原始频率（默认 1）")
    parser.add_argument("--out", default=None,
                        help="模型保存路径，默认 models/{strategy}_{symbol}.pkl")
    parser.add_argument("--load", default=None,
                        help="已有模型路径，加载后可查看特征名等信息（不训练）")
    return parser.parse_args()


def main():
    args = parse_args()

    # 获取策略类
    try:
        StratCls = get_strategy(args.strategy)
    except KeyError as e:
        print(f"错误: {e}")
        return

    # 仅加载已有模型
    if args.load:
        if not hasattr(StratCls, "load_model"):
            print(f"错误: 策略 '{args.strategy}' 不支持模型加载（非 ML 策略）")
            return
        strat = StratCls()
        strat.load_model(args.load)
        print(f"已加载模型: {args.load}")
        print(f"  策略名称: {strat.name}")
        print(f"  特征列  : {strat.feature_names}")
        print(f"  是否已训练: {strat.is_fitted}")
        return

    # 校验是否为 ML 策略（具备 fit 方法）
    if not hasattr(StratCls, "fit"):
        print(f"错误: 策略 '{args.strategy}' 不是机器学习策略，不支持训练")
        return

    # 加载训练数据
    print(f"加载 {args.symbol} {args.freq} 数据...")
    try:
        df = load_data(args.symbol, start_time=args.start,
                       end_time=args.end, freq=args.freq)
    except FileNotFoundError as e:
        print(f"错误: {e}")
        return

    if df.empty:
        print("错误: 指定范围内无数据")
        return

    print(f"数据行数: {len(df)}，时间范围: {df.index[0]} ~ {df.index[-1]}")

    # 实例化策略并训练
    model_path = args.out or os.path.join(
        "models", f"{args.strategy}_{args.symbol}.pkl"
    )
    strat = StratCls(model_path=model_path)

    print(f"开始训练策略 '{args.strategy}'...")
    try:
        strat.fit(df)
    except Exception as e:
        print(f"训练失败: {type(e).__name__}: {e}")
        return

    # 保存模型
    saved_path = strat.save_model()
    print(f"训练完成，模型已保存到: {saved_path}")
    print(f"  特征列: {strat.feature_names}")


if __name__ == "__main__":
    main()
