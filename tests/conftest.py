# -*- coding: utf-8 -*-
import json
import os
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from src.llm import build_llm      # noqa: E402
from src.meko import build_client  # noqa: E402
from src.pipeline import Pipeline  # noqa: E402
from src.ledger import Ledger      # noqa: E402


@pytest.fixture(scope="session")
def data():
    with open(os.path.join(ROOT, "data", "tickets.json"), encoding="utf-8") as f:
        tickets = json.load(f)["tickets"]
    with open(os.path.join(ROOT, "data", "root_causes.json"), encoding="utf-8") as f:
        rc = json.load(f)
    kb = os.path.join(ROOT, "data", "knowledge")
    corpus = ""
    for fn in sorted(os.listdir(kb)):
        if fn.endswith(".md"):
            corpus += open(os.path.join(kb, fn), encoding="utf-8").read() + "\n"
    model = build_llm("stub", os.path.join(ROOT, "data", "root_causes.json"))
    return {"tickets": tickets, "rc": rc, "kb": kb, "corpus": corpus, "model": model}


@pytest.fixture()
def pipe_factory(data):
    def make(ledger=None, approval="gate", corpus=None):
        ledger = ledger or Ledger()
        meko = build_client("mock", knowledge_dir=data["kb"], root_causes=data["rc"])
        for c in ledger.cards.values():
            meko.memory_add(c.to_dict(), c.agent)
        pipe = Pipeline(meko, ledger, data["model"], data["rc"],
                        all_knowledge_text=corpus if corpus is None else corpus,
                        approval=approval)
        return pipe, meko, ledger
    return make