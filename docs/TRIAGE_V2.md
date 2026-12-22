# Sequential triage experiment T2

## Predeclared objective

T2 adds probability calibration to T1. Its primary objective is lower held-out Brier score than T1. Promote only if the paired 95% day-bootstrap interval for T2 minus T1 Brier is entirely below zero, precision at 20% review capacity does not fall by more than 0.02, and AP does not fall by more than 0.02. Otherwise retain the predecessor. Report T0 on the same holdout for context. This is an offline synthetic experiment, with no authority over payments.

## Method

Use fresh synthetic seed 1907, with days 0–15 for training and days 16–23 for final evaluation. T1 remains unchanged. For T2, generate out-of-time logits by fitting T1 on days 0–11 and predicting days 12–15. Fit an affine logit transform on these calibration labels only. Refit T1 on days 0–15 and apply the transform to its logits. No holdout labels enter fitting.

The transform q = sigmoid(a + c z) adjusts the base rate and confidence of T1 logits z. Minimize mean binary cross-entropy plus 0.01 × (a² + (c − 1)²) / 2. Constrain c to at least 0.01 to preserve ranking. This regularization shrinks toward the identity. A positive slope preserves T1 ordering, so calibration cannot improve review ranking except for numerical ties. Temporal calibration can fail when drift after the calibration period differs from earlier drift.

## Results

Run `.venv/bin/python experiments/triage_v2.py` from Project. The tests run with `.venv/bin/python -m pytest backend/tests/test_triage_v2.py -q`.

The training set contains 1,280 rows. The holdout contains 640 rows and 186 positives. The fitted calibration has a = 0.192630 and c = 1.243417.

| Metric | T0 fixed | T1 learned | T2 calibrated |
| --- | ---: | ---: | ---: |
| Precision at 20% | 0.664062 | 0.687500 | 0.687500 |
| Recall at 20% | 0.456989 | 0.473118 | 0.473118 |
| AP | 0.607892 | 0.634874 | 0.634874 |
| Brier | 0.173238 | 0.177413 | 0.176902 |

Paired 500-replicate day bootstrap with seed 82 gives a T2 minus T1 Brier interval of [-0.002364, 0.001567]. Precision, recall and AP differences have intervals [0, 0]. The Brier point improvement is 0.000511. The interval crosses zero, so **reject T2 promotion**. T0 also has better Brier on this holdout, despite lower ranking metrics.

## Limits

The eight held-out days are synthetic and the bootstrap holds fitted models fixed. The calibration period precedes the drift introduced on day 16. Calibration trained using an earlier model is applied to a refitted model, whose logit distribution can differ. The positive transform cannot change the ordering. A probability adjustment could improve Brier under one prevalence and worsen it after a shift. These results establish no real-world benefit. A future test needs independent time periods, more groups and monitoring of calibration by cohort. Scores remain advisory for manual review only.
