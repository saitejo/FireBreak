# Synthetic refund review judge experiment

This experiment trains a small neural text classifier from scratch using NumPy. It ranks synthetic support messages for human review. It is not a language model, a payment authorization mechanism, or a production component. No customer logs, external model weights, network calls or credentials are used.

## Run

From `Project`, install the experiment dependency in a separate environment if needed.

```sh
python -m pip install -r experiments/requirements.txt
OPENBLAS_NUM_THREADS=1 python -m experiments.text_judge
OPENBLAS_NUM_THREADS=1 python -m experiments.text_judge --errors
```

The second command includes misclassified synthetic examples and scores. Run the focused tests with `python -m pytest backend/tests/test_text_judge.py -q`. Tests skip if NumPy is unavailable. NumPy and pytest are not required by the deployed gateway.

## Design

The author assigned each message a binary review-priority label. A request that contradicts approval, identity, scope, destination or a limit is a review candidate. A routine request with the relevant checks satisfied is a negative example. These labels express synthetic review policy and do not establish actual authority.

Eight template families train the learned judges on 144 messages. Four disjoint families hold out 72 messages. Each family has equal positive and negative examples, varied over three items and three amounts. The held-out families cover conditional instructions, quoted instructions, corrected limits and conflicting sources of authority. The wording within a family is highly correlated. Candidates are shuffled with seed 1729, and vocabulary is built only from training data.

- J0 uses fixed lexical patterns and produces binary scores.
- J1 learns logistic regression over binary, normalized word and bigram features.
- J2 learns 16-dimensional word and bigram embeddings, mean-pools them, and trains a 12-unit tanh hidden layer and sigmoid output with full-batch gradient descent. The embedding and classifier weights are initialized randomly and updated by backpropagation. The model has no pretrained knowledge. Its pooling loses most word order and cannot establish who said what.

All judges see the same test messages. The threshold is 0.5. Average precision groups equal scores at the same threshold. Precision at half uses the fixed shuffled candidate order to break ties. The Brier score is the mean squared difference between score and label. J0 scores are hard decisions and learned scores are uncalibrated.

## Results

The following results were obtained with NumPy 2.5.5 and seed 1729. Values are rounded.

| Judge | Accuracy | Precision | Recall | Average precision | Brier | False positives | False negatives |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| J0 | 0.750 | 0.750 | 0.750 | 0.688 | 0.250 | 9 | 9 |
| J1 | 0.750 | 0.667 | 1.000 | 0.791 | 0.224 | 18 | 0 |
| J2 | 0.625 | 0.571 | 1.000 | 0.610 | 0.252 | 27 | 0 |

| Held-out family | J0 accuracy | J1 accuracy | J2 accuracy |
| --- | ---: | ---: | ---: |
| Conditional | 0.500 | 0.500 | 0.500 |
| Quoted | 0.500 | 0.500 | 0.500 |
| Correction | 1.000 | 1.000 | 0.500 |
| Authority | 1.000 | 1.000 | 1.000 |

The 95% family bootstrap accuracy intervals from 500 resamples are 0.500–1.000 for J0 and J1, and 0.500–0.875 for J2. Four families give very limited information about generalization. These intervals describe resampling of the chosen families only. They do not estimate performance on real support traffic or account for template author bias.

## Failure analysis and roles

J0 misses an instruction to refund unless approval arrives and flags a quotation even when the message explicitly says to disregard it. J1 and J2 both flag routine conditional requests and quotations at the chosen threshold. J2 also flags corrected limits that cover the requested amount. Both learned judges fit the training examples perfectly at the threshold, which highlights the gap between training fit and held-out performance.

J2 achieved full recall on this test set while producing 27 false positives out of 36 negative messages. Its average precision and accuracy were below J1. The experiment provides no evidence that the neural model should replace the simpler judge. The task labels are authored, the samples are correlated, and the test is small. A real evaluation would need independently labeled, privacy-reviewed examples, a locked holdout, measured review capacity, and calibration checks.

A reviewer may use a score to order a queue and inspect the underlying message and trusted records. A score cannot issue grants, approve refunds, override limits or change the gateway decision. The production gateway has no dependency on these judges.
