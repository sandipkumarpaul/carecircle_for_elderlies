"""Train and save the synthetic-data risk model: python -m app.ml.train  (same seed, same file)"""
import json
import sys
import time

from app.ml import model


def main(argv):
    started = time.time()
    result = model.train()
    model.ARTIFACT.parent.mkdir(parents=True, exist_ok=True)
    model.ARTIFACT.write_text(json.dumps(result, indent=2, sort_keys=True) + '\n', encoding='utf-8')
    test = result['evaluation']['test']
    print(f"Saved {model.ARTIFACT} in {time.time() - started:.0f}s: SYNTHETIC data, seed {result['config']['seed']}, "
          f"held-out AUC {test['auc']}, Brier {test['brier']} (baseline {test['baseline_brier']}).")


if __name__ == '__main__':
    main(sys.argv[1:])
