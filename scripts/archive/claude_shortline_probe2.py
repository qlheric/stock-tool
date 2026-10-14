# -*- coding: utf-8 -*-
"""前置排查探针 2：financial_factor 时点可用性（ann_date 是否有值 / 覆盖率 / 每期可用股数）。只读。"""
import sqlite3, sys
import pandas as pd
sys.stdout.reconfigure(encoding='utf-8')
DB = 'G:/workagent1/stock-tool/data/stock_tool.db'
con = sqlite3.connect('file:%s?mode=ro' % DB, uri=True)

df = pd.read_sql_query("select ts_code,end_date,ann_date,roe,grossprofit_margin,netprofit_margin,dt_netprofit_yoy,debt_to_assets from financial_factor", con)
print('总行数 %d ｜ 股票 %d' % (len(df), df['ts_code'].nunique()))
print('ann_date 空值行数:', df['ann_date'].isna().sum(), '｜ ann_date 空串:', (df['ann_date'] == '').sum())
print('\n各因子非空率：')
for f in ('roe', 'grossprofit_margin', 'netprofit_margin', 'dt_netprofit_yoy', 'debt_to_assets'):
    print('  %-22s %.1f%%' % (f, 100 * df[f].notna().mean()))
print('\nann_date 与 end_date 的间隔天数分布（分位）：')
d = pd.to_datetime(df['ann_date'], errors='coerce') - pd.to_datetime(df['end_date'], errors='coerce')
print(d.dt.days.describe().to_string())
print('\n按 ann_date 排序后每季度可用股票数（ann_date 非空）：')
a = df.dropna(subset=['ann_date']).copy()
a['ann_year'] = a['ann_date'].str[:4]
print(a.groupby('ann_year')['ts_code'].nunique().to_string())
print('\nann_date 为空的样本：')
print(df[df['ann_date'].isna()].head(5).to_string())
print('\n最新 ann_date:', df['ann_date'].max(), '｜ 是否有 ann_date > end_date 的异常行:',
      (pd.to_datetime(df['ann_date'], errors='coerce') < pd.to_datetime(df['end_date'], errors='coerce')).sum())
con.close()
