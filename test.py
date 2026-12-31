from alphafeed import AlphaFeed
from dotenv import load_dotenv
import os
import baostock as bs
import pandas as pd
load_dotenv()

af = AlphaFeed(api_key=os.getenv("API_KEY"))


if __name__ == "__main__":
    # 获取日K线
    # df = af.klines.get("600519.SH", to_dataframe=True)
    # print(df[["trade_date", "open", "close", "volume"]].tail())

    # 批量获取实时行情
    # df = af.quotes.get(symbols=["600519.SH", "000001.SZ"], to_dataframe=True)
    # print(df[["symbol", "last_price", "ext.name"]])
    lg = bs.login()

    # 获取日K线
    rs = bs.query_history_k_data_plus("sh.600000",
        "date,code,open,high,low,close,preclose,volume,amount,adjustflag,turn,tradestatus,pctChg,isST",
        start_date='2024-07-01', end_date='2024-12-31',
        frequency="d", adjustflag="3")

    # 获取分钟线
    rs = bs.query_history_k_data_plus("sh.600000",
      "date,time,code,open,high,low,close,volume,amount,adjustflag",
      start_date='2024-07-01', end_date='2024-12-31',
      frequency="5", adjustflag="3")

    data_list = []
    while (rs.error_code == '0') & rs.next():
        # 获取一条记录，将记录合并在一起
        data_list.append(rs.get_row_data())
    result = pd.DataFrame(data_list, columns=rs.fields)
    print(result)