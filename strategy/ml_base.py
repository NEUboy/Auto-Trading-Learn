"""机器学习策略基类模块。

继承 BaseStrategy，在保留统一回测框架（run/backtest）的基础上，新增:
    - 特征工程 build_features : 子类定义特征列
    - 标签构建 prepare_label  : 子类定义预测目标
    - 模型构建 build_model     : 子类返回具体的 sklearn/xgboost 等模型
    - 训练     fit             : 通用训练流程（特征+标签 -> 模型）
    - 推理     predict         : 通用推理流程（特征 -> 预测值/信号）
    - 持久化   save_model/load_model

子类实现一个具体 ML 策略时只需:
    1. 实现 build_features(df) -> (feature_df, feature_names)
    2. 实现 prepare_label(df) -> label_series
    3. 实现 build_model() -> 模型对象（含 fit/predict 接口）
    4. 可选重写 generate_signals，默认实现会调用 predict 把预测转为 signal
"""
import os
import pickle
from typing import Tuple, List, Optional

import pandas as pd

from strategy.base import BaseStrategy


class MLStrategyBase(BaseStrategy):
    """机器学习策略抽象基类。

    子类需实现:
        name          : 策略名称
        build_features: 从行情 df 构造特征矩阵，返回 (feature_df, feature_names)
        prepare_label : 从行情 df 构造标签序列，用于监督训练
        build_model   : 构造并返回模型对象（需实现 fit / predict 接口）

    通用方法:
        fit        : 训练入口，返回 self
        predict    : 推理入口，返回预测结果（pd.Series 或 np.ndarray）
        save_model : 将模型与元信息序列化到磁盘
        load_model : 从磁盘加载模型与元信息
        generate_signals: 默认把预测结果转换为 signal 列后复用 BaseStrategy.run

    约定:
        - 训练用 df 必须含 close 列，其余由子类在 build_features 中定义
        - 标签与特征行对齐：prepare_label 返回的 Series 索引须与 build_features 的 df 对齐，
          训练前会自动 dropna 对齐
        - 模型文件默认保存到 models/{strategy_name}_{symbol}.pkl
    """

    #: 策略名称，子类覆盖
    name = "ml_base"

    def __init__(self, capital: float = 100000.0,
                 take_profit: float = 0.20, stop_loss: float = 0.05,
                 model_path: Optional[str] = None):
        super().__init__(capital=capital, take_profit=take_profit, stop_loss=stop_loss)
        self.model = None
        self.feature_names: List[str] = []
        self.model_path = model_path
        self.is_fitted = False

    # ------------------------------------------------------------------ #
    # 子类必须实现
    # ------------------------------------------------------------------ #
    def build_features(self, df: pd.DataFrame) -> Tuple[pd.DataFrame, List[str]]:
        """从行情 df 构造特征矩阵。

        返回:
            feature_df    : 含特征列的 DataFrame（索引与 df 对齐）
            feature_names : 特征列名列表，如 ["ma5", "rsi14", ...]

        子类实现示例:
            df = df.copy()
            df["ma5"] = df["close"].rolling(5).mean()
            df["ret1"] = df["close"].pct_change(1)
            return df, ["ma5", "ret1"]
        """
        raise NotImplementedError

    def prepare_label(self, df: pd.DataFrame) -> pd.Series:
        """从行情 df 构造标签序列，用于监督训练。

        返回:
            label : pd.Series，索引与 df 对齐
                    分类任务常用 {0,1} 或 {-1,0,1}；
                    回归任务为连续值（如未来 N 日收益率）

        子类实现示例（未来 5 日涨跌分类）:
            forward_ret = df["close"].shift(-5) / df["close"] - 1
            return (forward_ret > 0).astype(int)
        """
        raise NotImplementedError

    def build_model(self):
        """构造并返回模型对象。

        模型需实现 fit(X, y) / predict(X) 接口（兼容 sklearn / xgboost / lightgbm 等）。

        子类实现示例:
            from sklearn.ensemble import RandomForestClassifier
            return RandomForestClassifier(n_estimators=200, random_state=42)
        """
        raise NotImplementedError

    # ------------------------------------------------------------------ #
    # 通用训练 / 推理
    # ------------------------------------------------------------------ #
    def fit(self, df: pd.DataFrame) -> "MLStrategyBase":
        """训练入口。

        参数:
            df : 含原始行情列的 DataFrame（close 等）

        返回:
            self（便于链式调用）

        流程:
            1. build_features 构造特征
            2. prepare_label  构造标签
            3. 对齐特征与标签，丢弃 NaN 行
            4. build_model 构造模型
            5. model.fit(X, y)
            6. 标记 is_fitted=True
        """
        feature_df, feature_names = self.build_features(df)
        label = self.prepare_label(df)

        # 组装训练矩阵：特征 + 标签按索引对齐，丢弃任一缺失的行
        data = feature_df[feature_names].copy()
        data["__label__"] = label
        data = data.dropna()

        if len(data) == 0:
            raise ValueError("训练数据为空：特征或标签全为 NaN，请检查数据范围与窗口参数")

        X = data[feature_names]
        y = data["__label__"]

        self.feature_names = feature_names
        self.model = self.build_model()
        self.model.fit(X, y)
        self.is_fitted = True

        return self

    def predict(self, df: pd.DataFrame) -> pd.Series:
        """推理入口。

        参数:
            df : 含原始行情列的 DataFrame

        返回:
            predictions : pd.Series，索引与 df 对齐，值为模型预测结果
                          NaN 表示该行特征不足无法预测

        要求:
            调用前必须已完成 fit 或 load_model，否则抛出 RuntimeError
        """
        if not self.is_fitted or self.model is None:
            raise RuntimeError("模型未训练或未加载，请先调用 fit() 或 load_model()")

        feature_df, feature_names = self.build_features(df)

        # 校验特征列一致（防止训练/推理特征不一致）
        missing = [c for c in self.feature_names if c not in feature_df.columns]
        if missing:
            raise ValueError(f"推理数据缺少特征列: {missing}，训练时使用的特征: {self.feature_names}")

        X = feature_df[self.feature_names]
        preds = self.model.predict(X)

        result = pd.Series(index=df.index, dtype=float)
        valid_mask = X.notna().all(axis=1)
        result.loc[valid_mask] = preds
        return result

    # ------------------------------------------------------------------ #
    # 默认信号生成：把预测结果转为 signal 列
    # ------------------------------------------------------------------ #
    def generate_signals(self, df: pd.DataFrame) -> pd.DataFrame:
        """默认信号生成逻辑：调用 predict，把预测结果映射为 signal。

        默认映射规则（子类可按需重写）:
            - 分类任务（预测值为类别）：
                预测 1 -> signal 1（买入）
                预测 0 -> signal -1（卖出）
                其余 -> 0
            - 回归任务（预测值为连续值）：
                预测 > 0 -> signal 1
                预测 <= 0 -> signal -1

        子类可重写此方法以自定义预测到信号的映射规则。
        """
        if not self.is_fitted or self.model is None:
            raise RuntimeError("模型未训练或未加载，generate_signals 需要 fit() 或 load_model() 后调用")

        feature_df, _ = self.build_features(df)
        preds = self.predict(df)

        signal = pd.Series(0, index=df.index)

        # 判断是分类还是回归：预测值为整数且取值集合小则视为分类
        unique_vals = set(pd.unique(preds.dropna()))
        is_classification = unique_vals.issubset({0, 1, -1, 2})

        if is_classification:
            signal.loc[preds == 1] = 1
            signal.loc[preds == 0] = -1
            # 若存在 -1 类别也映射为卖出
            signal.loc[preds == -1] = -1
        else:
            # 回归：按正负映射
            signal.loc[preds > 0] = 1
            signal.loc[preds <= 0] = -1

        feature_df["signal"] = signal
        return feature_df

    # ------------------------------------------------------------------ #
    # 模型持久化
    # ------------------------------------------------------------------ #
    def save_model(self, path: Optional[str] = None) -> str:
        """将模型与元信息（特征名等）序列化保存到磁盘。

        参数:
            path : 保存路径，默认使用 self.model_path，再默认 models/{name}.pkl

        返回:
            实际保存路径
        """
        if not self.is_fitted or self.model is None:
            raise RuntimeError("模型未训练，无法保存")

        save_path = path or self.model_path
        if save_path is None:
            save_path = os.path.join("models", f"{self.name}.pkl")

        os.makedirs(os.path.dirname(os.path.abspath(save_path)), exist_ok=True)

        payload = {
            "strategy_name": self.name,
            "model": self.model,
            "feature_names": self.feature_names,
            "capital": self.capital,
            "take_profit": self.take_profit,
            "stop_loss": self.stop_loss,
        }
        with open(save_path, "wb") as f:
            pickle.dump(payload, f)

        return save_path

    def load_model(self, path: Optional[str] = None) -> "MLStrategyBase":
        """从磁盘加载模型与元信息。

        参数:
            path : 模型文件路径，默认使用 self.model_path

        返回:
            self（便于链式调用）
        """
        load_path = path or self.model_path
        if load_path is None:
            raise ValueError("未指定模型路径，请传入 path 或设置 self.model_path")

        with open(load_path, "rb") as f:
            payload = pickle.load(f)

        self.name = payload.get("strategy_name", self.name)
        self.model = payload["model"]
        self.feature_names = payload["feature_names"]
        self.capital = payload.get("capital", self.capital)
        self.take_profit = payload.get("take_profit", self.take_profit)
        self.stop_loss = payload.get("stop_loss", self.stop_loss)
        self.is_fitted = True
        self.model_path = load_path

        return self
