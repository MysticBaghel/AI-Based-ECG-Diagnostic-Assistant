"""The five-model ECG machine-learning package.

``registry``    the committed facts about each exported artifact
``runtime``     lazy TensorFlow loading and one-model-at-a-time inference
``preprocess``  resampling, filtering, normalization, windows and regions
``quality``     Model 5 and the usable-signal mask
``beats``       the shared R-peak timeline and per-model beat windows
``predictors``  Models 1-4 inference
``aggregate``   the deterministic result contract and clinical policy

Importing this package does not import TensorFlow, NumPy or SciPy.
"""

__all__ = [
    "aggregate",
    "beats",
    "predictors",
    "preprocess",
    "quality",
    "registry",
    "runtime",
]
