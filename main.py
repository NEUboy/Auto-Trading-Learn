from ib_insync import *
import pandas as pd

if __name__ == "__main__":
    ib = IB()
    ib.connect('127.0.0.1', 7496, clientId = 1)
    contract = Stock('AAPL', 'SMART', 'USD')

    intraday_bars = ib.reqHistoricalData(
        contract, endDateTime='', durationStr='5 D',
        barSizeSetting='5 mins', whatToShow='TRADES', useRTH=True)

    intraday_df = util.df(intraday_bars)
    print(f"Intraday bars: {len(intraday_df)} rows")

    ib.disconnect()
