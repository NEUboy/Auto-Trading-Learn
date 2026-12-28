"""基于 SQLite 的交易订单历史存储。

用法:  python order_store.py
"""

from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Iterator, Literal, Optional

DB_PATH = Path(__file__).parent / "trade_record" / "orders.db"

Side = Literal["buy", "sell"]
Status = Literal["pending", "submitted", "partial", "filled", "cancelled", "rejected"]

SCHEMA = """
CREATE TABLE IF NOT EXISTS orders (
    order_id        TEXT PRIMARY KEY,              -- 客户端订单号/交易所订单号
    symbol          TEXT NOT NULL,                 -- 标的，如 RKLB
    side            TEXT NOT NULL CHECK (side IN ('buy', 'sell')),
    order_type      TEXT NOT NULL DEFAULT 'limit', -- limit / market
    price           REAL,                          -- 委托价，市价单为 NULL
    quantity        REAL NOT NULL,                 -- 委托数量
    filled_quantity REAL NOT NULL DEFAULT 0,       -- 已成交数量
    avg_fill_price  REAL,                          -- 成交均价
    status          TEXT NOT NULL DEFAULT 'pending'
                    CHECK (status IN ('pending','submitted','partial','filled','cancelled','rejected')),
    fee             REAL NOT NULL DEFAULT 1,       -- 手续费
    strategy        TEXT,                          -- 来源策略/标签
    remark          TEXT,
    created_at      TEXT NOT NULL,                 -- 下单时间，ISO8601
    updated_at      TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%S', 'now'))
);

CREATE INDEX IF NOT EXISTS idx_orders_symbol_created ON orders (symbol, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_orders_status ON orders (status);
"""


@dataclass
class Order:
    order_id: str
    symbol: str
    side: Side
    quantity: float
    price: Optional[float] = None
    order_type: str = "limit"
    filled_quantity: float = 0.0
    avg_fill_price: Optional[float] = None
    status: Status = "pending"
    fee: float = 0.0
    strategy: Optional[str] = None
    remark: Optional[str] = None
    created_at: str = field(default_factory=lambda: datetime.now().astimezone().isoformat(timespec="seconds"))


class OrderStore:
    def __init__(self, db_path: str | Path = DB_PATH):
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        with self._conn() as conn:
            conn.execute("PRAGMA journal_mode=WAL")
            conn.executescript(SCHEMA)

    @contextmanager
    def _conn(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def save(self, order: Order) -> None:
        """写入订单；order_id 已存在则更新成交进度与状态。"""
        now = datetime.now().astimezone().isoformat(timespec="seconds")
        with self._conn() as conn:
            conn.execute(
                """
                INSERT INTO orders (order_id, symbol, side, order_type, price, quantity,
                                    filled_quantity, avg_fill_price, status, fee,
                                    strategy, remark, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(order_id) DO UPDATE SET
                    filled_quantity = excluded.filled_quantity,
                    avg_fill_price  = excluded.avg_fill_price,
                    status          = excluded.status,
                    fee             = excluded.fee,
                    remark          = excluded.remark,
                    updated_at      = excluded.updated_at
                """,
                (order.order_id, order.symbol, order.side, order.order_type, order.price,
                 order.quantity, order.filled_quantity, order.avg_fill_price, order.status,
                 order.fee, order.strategy, order.remark, order.created_at, now),
            )

    def save_many(self, orders: list[Order]) -> None:
        """批量写入订单；order_id 已存在则更新成交进度与状态（与 save 语义一致）。"""
        now = datetime.now().astimezone().isoformat(timespec="seconds")
        with self._conn() as conn:
            conn.executemany(
                """
                INSERT INTO orders (order_id, symbol, side, order_type, price, quantity,
                                    filled_quantity, avg_fill_price, status, fee,
                                    strategy, remark, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(order_id) DO UPDATE SET
                    filled_quantity = excluded.filled_quantity,
                    avg_fill_price  = excluded.avg_fill_price,
                    status          = excluded.status,
                    fee             = excluded.fee,
                    remark          = excluded.remark,
                    updated_at      = excluded.updated_at
                """,
                [(o.order_id, o.symbol, o.side, o.order_type, o.price, o.quantity,
                  o.filled_quantity, o.avg_fill_price, o.status, o.fee, o.strategy,
                  o.remark, o.created_at, now) for o in orders],
            )

    def get(self, order_id: str) -> Optional[sqlite3.Row]:
        with self._conn() as conn:
            return conn.execute("SELECT * FROM orders WHERE order_id = ?", (order_id,)).fetchone()

    def query(
        self,
        symbol: Optional[str] = None,
        status: Optional[str] = None,
        start: Optional[str] = None,
        end: Optional[str] = None,
        limit: int = 100,
    ) -> list[sqlite3.Row]:
        sql = "SELECT * FROM orders WHERE 1 = 1"
        params: list = []
        if symbol:
            sql += " AND symbol = ?"
            params.append(symbol)
        if status:
            sql += " AND status = ?"
            params.append(status)
        if start:
            sql += " AND created_at >= ?"
            params.append(start)
        if end:
            sql += " AND created_at <= ?"
            params.append(end)
        sql += " ORDER BY created_at DESC, order_id DESC LIMIT ?"
        params.append(limit)
        with self._conn() as conn:
            return conn.execute(sql, params).fetchall()

    def stats(self, symbol: str) -> dict:
        """统计某标的的成交汇总：买卖金额、手续费、净持仓、净盈亏。

        净盈亏 = 卖出金额 - 买入金额 - 手续费（适用于已清仓的对账场景，
        若仍有持仓则结果仅反映已实现的盈亏）。
        """
        with self._conn() as conn:
            row = conn.execute(
                """
                SELECT COUNT(*)                                   AS total,
                       SUM(status = 'filled')                     AS filled,
                       SUM(CASE WHEN side = 'buy'  THEN filled_quantity ELSE 0 END) AS buy_qty,
                       SUM(CASE WHEN side = 'sell' THEN filled_quantity ELSE 0 END) AS sell_qty,
                       SUM(CASE WHEN side = 'buy'  THEN filled_quantity * COALESCE(avg_fill_price, 0) ELSE 0 END) AS buy_amount,
                       SUM(CASE WHEN side = 'sell' THEN filled_quantity * COALESCE(avg_fill_price, 0) ELSE 0 END) AS sell_amount,
                       SUM(fee)                                   AS total_fee
                FROM orders WHERE symbol = ?
                """,
                (symbol,),
            ).fetchone()
        if not row:
            return {}
        data = dict(row)
        buy_amount = data.get("buy_amount") or 0
        sell_amount = data.get("sell_amount") or 0
        total_fee = data.get("total_fee") or 0
        data["net_amount"] = sell_amount - buy_amount          # 净流出金额（负=净买入）
        data["net_pnl"] = sell_amount - buy_amount - total_fee  # 已实现净盈亏
        data["net_qty"] = (data.get("buy_qty") or 0) - (data.get("sell_qty") or 0)  # 净持仓
        return data

    def export_csv(self, path: str | Path, symbol: Optional[str] = None) -> int:
        """将交易记录导出为 CSV 文件，返回导出行数。

        Args:
            path: 导出文件路径。
            symbol: 指定标的则只导出该标的，否则导出全部。
        """
        import csv

        rows = self.query(symbol=symbol, limit=10_000_000)
        if not rows:
            return 0

        fieldnames = rows[0].keys()
        with open(path, "w", newline="", encoding="utf-8-sig") as f:
            writer = csv.DictWriter(f, fieldnames=fieldnames)
            writer.writeheader()
            writer.writerows(dict(r) for r in rows)
        return len(rows)

    def delete(self, order_id: str) -> bool:
        """删除指定订单，返回是否实际删除了记录。"""
        with self._conn() as conn:
            cur = conn.execute("DELETE FROM orders WHERE order_id = ?", (order_id,))
            return cur.rowcount > 0


if __name__ == "__main__":
    store = OrderStore()

    # 1) 保存买单
    store.save(Order(order_id="C20261201-0001", symbol="RKLB", side="buy",
                     price=1500.0, quantity=100, filled_quantity=100,
                     avg_fill_price=1499.8, status="filled", fee=15.0,
                     strategy="ma_cross", remark="首次建仓"))

    # 2) 保存卖单（部分成交），同一 order_id 再次写入会更新成交与状态
    store.save(Order(order_id="C20261201-0002", symbol="RKLB", side="sell",
                     price=1520.0, quantity=100, filled_quantity=40,
                     avg_fill_price=1520.0, status="partial", fee=6.0,
                     strategy="ma_cross"))

    # 3) 更新同一卖单为全部成交，验证 upsert 生效
    store.save(Order(order_id="C20261201-0002", symbol="RKLB", side="sell",
                     price=1520.0, quantity=100, filled_quantity=100,
                     avg_fill_price=1521.5, status="filled", fee=15.0,
                     strategy="ma_cross", remark="全部平仓"))

    print("=== RKLB 交易记录 ===")
    for row in store.query(symbol="RKLB", limit=10):
        print(dict(row))

    print("\n=== 统计 ===")
    print(store.stats("RKLB"))

    print("\n=== 导出 CSV ===")
    n = store.export_csv("orders_export.csv", symbol="RKLB")
    print(f"已导出 {n} 条记录至 orders_export.csv")
