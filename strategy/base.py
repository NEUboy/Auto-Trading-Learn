"""策略基类模块。

所有策略继承 BaseStrategy，只需实现 calc_indicators / generate_signals，
即可复用统一的回测框架（buy/sell 逻辑、资金管理、统计输出）。
"""
import pandas as pd


class BaseStrategy:
    """策略抽象基类。

    子类需实现:
        name            : 策略名称
        calc_indicators : 计算技术指标（在 df 上新增列）
        generate_signals: 基于指标生成 signal 列（1=买入, -1=卖出, 0=无）

    通用方法（子类通常无需重写）:
        run      : 对单根信号逐行执行买卖，输出持仓/资金/总资产
        backtest : 回测入口，返回结果 DataFrame 和统计字典
    """

    #: 策略名称，子类覆盖
    name = "base"

    def __init__(self, capital: float = 100000.0,
                 take_profit: float = 0.20, stop_loss: float = 0.05):
        self.capital = capital
        self.take_profit = take_profit
        self.stop_loss = stop_loss

    # ------------------------------------------------------------------ #
    # 子类必须实现
    # ------------------------------------------------------------------ #
    def calc_indicators(self, df: pd.DataFrame) -> pd.DataFrame:
        """计算技术指标，在 df 上新增列后返回。子类实现。"""
        raise NotImplementedError

    def generate_signals(self, df: pd.DataFrame) -> pd.DataFrame:
        """生成 signal 列（1/-1/0），返回带指标的 df。子类实现。"""
        raise NotImplementedError

    # ------------------------------------------------------------------ #
    # 通用回测框架
    # ------------------------------------------------------------------ #
    def run(self, df: pd.DataFrame, position: int = 0, capital: float = None):
        """执行策略，逐行根据信号进行买卖。

        在信号买卖的基础上增加仓位止盈止损控制：
        - 持仓期间若价格相对建仓价涨幅达到 take_profit（默认 20%）则止盈清仓
        - 持仓期间若价格相对建仓价跌幅达到 stop_loss（默认 5%）则止损清仓
        - 止盈止损优先于卖出信号执行

        参数:
            df       : 含 close 列的 K 线 DataFrame（按时间升序）
            position : 初始持仓股数，默认 0
            capital  : 初始资金，默认使用实例 self.capital

        返回:
            result_df       : 带 signal/action/holdings/cash/total 的 DataFrame
            final_position  : 最终持仓股数
            final_cash      : 最终现金
        """
        if capital is None:
            capital = self.capital

        df = self.generate_signals(df.copy())

        holdings = position
        cash = capital
        entry_price = 0.0  # 建仓价，用于止盈止损判断
        actions, holding_list, cash_list, total_list = [], [], [], []

        for _, row in df.iterrows():
            price = row["close"]
            action = "hold"

            # 持仓时优先检查止盈止损
            if holdings > 0 and entry_price > 0:
                pnl_pct = (price - entry_price) / entry_price
                if pnl_pct >= self.take_profit:
                    # 止盈：清仓
                    cash += holdings * price
                    holdings = 0
                    entry_price = 0.0
                    action = "take_profit"
                elif pnl_pct <= -self.stop_loss:
                    # 止损：清仓
                    cash += holdings * price
                    holdings = 0
                    entry_price = 0.0
                    action = "stop_loss"

            # 未触发止盈止损时按信号买卖
            if action == "hold":
                if row["signal"] == 1 and holdings == 0:
                    # 买入：全部资金建仓
                    shares = int(cash // price)
                    if shares > 0:
                        holdings += shares
                        cash -= shares * price
                        entry_price = price
                        action = "buy"

                elif row["signal"] == -1 and holdings > 0:
                    # 卖出：清仓
                    cash += holdings * price
                    holdings = 0
                    entry_price = 0.0
                    action = "sell"

            actions.append(action)
            holding_list.append(holdings)
            cash_list.append(round(cash, 2))
            total_list.append(round(cash + holdings * price, 2))

        df["action"] = actions
        df["holdings"] = holding_list
        df["cash"] = cash_list
        df["total"] = total_list

        return df, holdings, round(cash, 2)

    def backtest(self, df: pd.DataFrame, capital: float = None):
        """回测入口。

        返回:
            result_df : 回测明细 DataFrame
            stats     : 统计字典 {initial_capital, final_total,
                        final_position, final_cash, return_pct}
        """
        if capital is None:
            capital = self.capital

        result_df, final_position, final_cash = self.run(df, position=0, capital=capital)
        final_total = result_df["total"].iloc[-1] if len(result_df) > 0 else capital
        return_pct = (final_total - capital) / capital * 100 if capital > 0 else 0.0

        stats = {
            "strategy": self.name,
            "initial_capital": capital,
            "final_total": round(final_total, 2),
            "final_position": final_position,
            "final_cash": final_cash,
            "return_pct": round(return_pct, 2),
        }
        return result_df, stats
