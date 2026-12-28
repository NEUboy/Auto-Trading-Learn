"""策略包统一入口。

使用方式:
    from strategy import MACrossStrategy, get_strategy, list_strategies

    strat = MACrossStrategy(capital=100000)
    result_df, stats = strat.backtest(df)

    # 或按名称获取
    strat = get_strategy("ma_cross")(capital=100000)

新增策略时:
    1. 在 strategy/ 下新建 xxx.py，定义 XXXStrategy(BaseStrategy)
    2. 在下方 import 并注册到 _STRATEGY_REGISTRY

机器学习策略:
    新建 xxx_ml.py，继承 MLStrategyBase，实现 build_features /
    prepare_label / build_model 即可复用统一的训练(fit)/推理(predict)/
    模型持久化(save_model/load_model)流程。训练入口见 train.py。
"""
from strategy.base import BaseStrategy
from strategy.ml_base import MLStrategyBase
from strategy.ma_cross import MACrossStrategy
from strategy.VWAP import VWAPStrategy

# 策略注册表：名称 -> 策略类
_STRATEGY_REGISTRY = {
    "ma_cross": MACrossStrategy,
    "vwap": VWAPStrategy,
    "ml_base": MLStrategyBase,
}


def list_strategies():
    """返回已注册策略列表，每项为 {key, name}。

    key  用于 get_strategy() 查找；name 取自策略类的 name 属性，用于展示。
    """
    return [
        {"key": key, "name": getattr(cls, "name", key)}
        for key, cls in _STRATEGY_REGISTRY.items()
    ]


def get_strategy(name: str):
    """按 key 获取策略类。

    返回的是类本身（非实例），调用方自行实例化:
        StratCls = get_strategy("ma_cross")
        strat = StratCls(capital=100000)
    """
    if name not in _STRATEGY_REGISTRY:
        available = [item["key"] for item in list_strategies()]
        raise KeyError(f"未找到策略 '{name}'，可用策略: {available}")
    return _STRATEGY_REGISTRY[name]


__all__ = [
    "BaseStrategy",
    "MLStrategyBase",
    "MACrossStrategy",
    "VWAPStrategy",
    "list_strategies",
    "get_strategy",
]
