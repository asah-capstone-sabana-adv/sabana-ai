"""Builds the answer evaluation set (Q-jawaban, ASST-14a).

Each case pairs one employee question with the function result the answer composer would
receive, so templates (ASST-09) and LLM answers (ASST-11, ASST-14b) can be scored without
the backend. Results use the shapes in `app/schemas/assistant_internal.py` and contain no real
personal data.

Output: data/assistant/answer_questions.jsonl, one JSON object per line:
    id          "aq-<function>-NN"
    question    the employee question
    function    cari_stok | info_alat | rekap_harian | cari_pesanan
    result      the result shape as JSON (StockResult list, CatalogItem list, RecapResult,
                or OrderSearchResult)
    tags        e.g. kosong, terlambat, ambigu, lebih_dari_lima, jaminan
    notes       what a correct answer must contain (numbers, codes, names)

Target: 20-30 cases, including empty results, late orders, ambiguous items, more than five
rows, and collateral status.

Run: uv run python -m scripts.build_answer_questions
"""


def main():
    raise NotImplementedError


if __name__ == "__main__":
    main()
