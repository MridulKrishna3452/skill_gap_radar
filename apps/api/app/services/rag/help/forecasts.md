# How demand forecasts work

A forecast estimates the share of job postings that will mention a skill over the next three months. It is computed from stored postings only.

A forecast is shown only when all of these hold. There are at least 18 consecutive months in which the role or market had 30 or more postings. The latest, possibly incomplete month is not used, and a month with fewer than 30 postings counts as missing, not as zero demand. The chosen model, picked from seasonal naive, ETS and gradient boosting by rolling backtests, beat the seasonal naive baseline, and on the final months it had never seen its error stayed at or under 30 percent sMAPE.

When any check fails the page says insufficient data or not publishable and gives the reason, and no predicted numbers are shown. Shaded bands show the prediction interval, which is the range the real value fell in about 80 percent of the backtest errors.

A forecast is a statistical estimate. It cannot see layoffs, new technology or a change in how postings are collected.
