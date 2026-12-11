# Python Lab

Small, tested Python experiments and reusable utilities.

## Current example

`lab_math.py` contains a tiny, dependency-free helper for safe integer clamping.
It is intentionally small so the lab can grow through useful experiments,
benchmarks, and tests.

## Usage

Use Python 3.11 or newer. This example needs no third-party packages or
installation. Run Python from the repository root so the import resolves:

```bash
python
```

```python
>>> from labs.python.lab_math import clamp
>>> clamp(5, 0, 10)    # A value inside the interval is unchanged.
5
>>> clamp(-2, 0, 10)   # A value below the interval uses the lower bound.
0
>>> clamp(12, 0, 10)   # A value above the interval uses the upper bound.
10
>>> clamp(99, 4, 4)    # Equal bounds are valid.
4
```

`clamp(value, lower, upper)` is intended for integers and includes both bounds.
If `lower > upper`, it raises `ValueError` with the message
`lower must be less than or equal to upper`.

## Tests

Run only the Python lab tests from the repository root:

```bash
python -m unittest discover -s tests -p 'test_lab_math.py'
```

Run the full repository test suite:

```bash
python -m unittest discover -s tests
```
