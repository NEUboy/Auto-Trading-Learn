from alphafeed import AlphaFeed
from dotenv import load_dotenv
import os

load_dotenv()

af = AlphaFeed(api_key=os.getenv("API_KEY"))

if __name__ == "__main__":
    # 获取日K线
    df = af.klines.get("600519.SH", to_dataframe=True)
    print(df[["trade_date", "open", "close", "volume"]].tail())

    # 批量获取实时行情
    df = af.quotes.get(symbols=["600519.SH", "000001.SZ"], to_dataframe=True)
    print(df[["symbol", "last_price", "ext.name"]])