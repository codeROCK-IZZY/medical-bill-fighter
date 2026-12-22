# How Itemize is tested

Everything in this folder was fixed before the parser existed (commit "Freeze the evaluation").

| Set | What | Size | Rule |
| --- | --- | --- | --- |
| Real dev | public sample bills and EOBs ([manifest](../data/real/manifest.json), [answers](../data/real/truth.json)) | 6 documents | may be looked at while building |
| Real test | the same kind of documents from other hospitals | 8 documents | scored once |
| Synthetic dev | `synth.py --split dev`, layouts A-D | 60 statements | may be tuned on |
| Synthetic test | `synth.py --split test`, layouts E-H | 160 statements | scored once |
| Rights | CMS's own worked examples ([cases](rights_cases.json)) | 12 cases | rules written after reading them |

`synth.py` is deterministic. The answer files it writes on Windows hash to:

```
dev   90954d2c138277c8df3e7b691c696af76f50c6d6e79d1c9e2b9310d3ef5ec04e
test  b97aad07e0d087395c71ebb8357193377ebefa81342c0810c32f4d8c633a4179
```
