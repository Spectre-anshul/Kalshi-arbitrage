# Lesson 5: Fair probability, and does it beat the market?

## What we build
| File | Job |
|---|---|
| `py/kxp/ml/features.py` | Candle history **as of one moment** → 10 numbers. Used in training *and* live, so both see identical inputs |
| `py/kxp/ml/dataset.py` | One row per (settled market, horizon: 6h / 24h / 72h before close). Label = resolved YES. Time-based split |
| `py/kxp/ml/metrics.py` | Brier, log loss, calibration (ECE), and a fee-aware trading backtest |
| `py/kxp/ml/train.py` | Logistic regression and XGBoost, optional calibration, judged against **the market's own price** |
| `py/kxp/ml/predict.py` | Scores open markets: fair edge and executable edge (after ask/bid + fee) |
| `py/kxp/ml/synth.py` | Fake markets with a planted bias, so you can watch it work before you have real data |
| `migrations/002_models.sql` | `model_runs` (every trained model + metrics) and `predictions` |

## What you learn
1. **The baseline is the market, not 50%.** The market price is already a strong forecast. A model is useful only if it beats the market's Brier score on the *same* rows. That's `brier_skill_vs_market`. Negative means "use the market price instead".
2. **Look-ahead leakage** is the #1 way to fool yourself. Features may only use candles that ended at or before `asof`. `test_no_lookahead` changes the future and checks nothing moves.
3. **Split by time, keep events together.** A random split lets the model peek at markets that closed *after* the ones it's tested on. And markets in one event share an outcome, so splitting them leaks the answer.
4. **Calibration**: "70%" should happen 70% of the time. ECE measures the gap. You'll *see* in the tests that calibrating on a few hundred markets makes things **worse**: it learns noise like "YES won 42% this month". So `--calibration auto` only calibrates once validation has 500+ markets.
5. **Simple models win on small data.** On the synthetic set (1,500 markets) logistic regression beats XGBoost. XGBoost's freedom needs much more data before it pays off.
6. **Statistical edge ≠ arbitrage.** Arbitrage (Lessons 2 to 4) is guaranteed per trade. Here you're right *on average*, so you need many trades, and `pnl_per_trade_se` (standard error) tells you whether the profit is distinguishable from luck. Rule of thumb: mean > 2 × SE.

## Trade-offs
| Picked | Not picked | Why |
|---|---|---|
| Features from Kalshi candles only | News, weather, polls | They exist for every market, so the pipeline works end to end today. External data plugs in later as more columns (per category). |
| Logistic regression + XGBoost | Neural nets | Tabular data with thousands of rows: these are the right tools, and fast to retrain. |
| Platt (sigmoid) calibration | Isotonic | 2 parameters vs. a free-form curve. Isotonic needs thousands of rows. It's available via `--calibration isotonic`. |
| Brier as the main score | Accuracy | Accuracy ignores *how* confident you were. Trading P&L depends on exactly that. |
| Trading backtest at candle close prices | Full order-book simulation | Cheap and good enough to rank models. Lesson 8's paper broker adds depth and partial fills. |
| One model across series | One per series | More data per model. Add the series as a feature (or split) once you have enough of each. |

## Setup
```
cd ~/kalshi_lab/py && source .venv/bin/activate
pip install -r requirements.txt        # adds numpy, pandas, scikit-learn, xgboost, joblib
```

## Build and run
```
python -m pytest -q                   # 7 tests, ~15 s (needs Postgres running)

# A) see it work on synthetic data with a known bias
python -m kxp.ml.synth --markets 1500
python -m kxp.ml.train
```
My run on the synthetic data:
```
logreg   test n=1125  brier 0.1669 (market 0.1730)  logloss 0.5033 (market 0.5242)  ECE 0.038
         skill vs market +3.53%   trading: {"trades": 823, "pnl": 48.01, "pnl_per_trade": 0.0583, "pnl_per_trade_se": 0.0132}
xgboost  test n=1125  brier 0.1704 (market 0.1730) ...  skill vs market +1.51%
```
```
# B) real data (from Lesson 4's collector)
psql postgresql://kx:kx@localhost/kalshi -c "DELETE FROM candles WHERE ticker LIKE 'SYNTH-%'; DELETE FROM markets WHERE series_ticker='SYNTH'"
python -m kxp.collect --series KXHIGHNY KXHIGHCHI KXHIGHMIA --period 60 --max-markets 500
python -m kxp.ml.train --period 60
python -m kxp.ml.predict --series KXHIGHNY
```
**Expect** real-data skill near zero or negative at first. Liquid markets are hard to beat with price-only features. That's an honest, useful result. Lesson 7's copilot will only say "statistical candidate" when the saved model's test skill is positive.

## Questions
1. Why is `mid` itself a feature? What would the model learn if you removed it?
2. The model says 0.62, YES ask is 0.58, fee is 2¢. Exec edge is +2¢. Name two reasons it might still be a bad trade.
