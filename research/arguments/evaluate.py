"""Per-slot accuracy of argument extraction on the training split (ASST-06).

Runs `app.services.arguments.extract_args` with the real Model B ranker on
`load_split("train")` and prints, per slot, exact-match accuracy against the labels and the
rows that were wrong. Only rows whose intent uses the slot are counted. The test split is
scored once, together with the router, in ASST-05b.

Run: uv run python -m research.arguments.evaluate
"""


def main():
    raise NotImplementedError


if __name__ == "__main__":
    main()
