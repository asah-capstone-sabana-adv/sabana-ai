"""Routing policy for the intent router: rule baseline (R0) and the decision applied to model probabilities."""

import numpy as np

from app.intent.features import (
    INFO,
    INTENTS,
    OFF_SCOPE,
    ORDER,
    ORDER_CODE,
    RECAP,
    STOCK,
    WRITE,
)


def r0_predict(question):
    """Keyword rules with fixed priority: write, off-scope, order code, recap, order, info, stock."""
    if WRITE.search(question) or OFF_SCOPE.search(question):
        return "tidak_dikenal"
    if ORDER_CODE.search(question):
        return "cari_pesanan"
    if RECAP.search(question):
        return "rekap_harian"
    if ORDER.search(question):
        return "cari_pesanan"
    if INFO.search(question):
        return "info_alat"
    if STOCK.search(question):
        return "cari_stok"
    return "tidak_dikenal"


def decide(question, proba_row, t_clarify):
    """Routing policy for one question: ("ditolak", None), ("clarify", None) or ("dijawab", intent).

    Order: write-command guard, off-scope guard (checked before the order-code rule so that
    "alamat pelanggan ORD-..." is rejected), order-code rule, rejection of the out-of-scope class
    at any confidence, then the confidence threshold below which the assistant asks back.
    """
    if WRITE.search(question) or OFF_SCOPE.search(question):
        return "ditolak", None
    if ORDER_CODE.search(question):
        return "dijawab", "cari_pesanan"
    top = int(np.argmax(proba_row))
    if INTENTS[top] == "tidak_dikenal":
        return "ditolak", None
    if proba_row[top] < t_clarify:
        return "clarify", None
    return "dijawab", INTENTS[top]


def decide_r0(question):
    """R0 under the same outcome shape; R0 has no confidence, so it never asks to clarify."""
    predicted = r0_predict(question)
    return ("ditolak", None) if predicted == "tidak_dikenal" else ("dijawab", predicted)
