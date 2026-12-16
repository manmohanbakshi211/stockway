"""Once-a-day job markers that survive a restart (gun, 3.76).

The engine's after-close jobs (trade journeys, Strict, decision check, excursion, exit shadow, the evening research
and analyst, the Lab, the briefs...) are guarded by `brief_done`, a set of (job, day[, slot]) markers. It lived in
memory only, so every restart in the evening ran all of them again: on 15 Dec 2026 three times (15:50, 16:02, 17:29),
three Multiverse runs of ~3 minutes each and three AI analyst calls, until the AI plan's limit was reached.

DoneSet is that set, kept in the store under "jobs_done" as well (markers of the last `keep_days` days), so a restart
finds what already ran today. It behaves like the set it replaces (`in`, `add`); markers are compared as text, so a
date object and its ISO string are the same marker.
"""
from __future__ import annotations

import datetime as dt
import re

KV = "jobs_done"
_DAY = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def _norm(k) -> tuple:
    return tuple(str(x) for x in k) if isinstance(k, (tuple, list)) else (str(k),)


class DoneSet(set):
    def __init__(self, store=None, keep_days: int = 7):
        super().__init__()
        self.store, self.keep_days = store, keep_days
        try:
            for x in (store.get(KV) or []) if store is not None else []:
                super().add(_norm(x))
        except Exception:
            pass

    def __contains__(self, k) -> bool:
        return super().__contains__(_norm(k))

    def add(self, k):
        k = _norm(k)
        if super().__contains__(k):
            return
        super().add(k)
        self._save()

    def discard(self, k):
        super().discard(_norm(k))
        self._save()

    def _save(self):
        if self.store is None:
            return
        try:
            cut = (dt.date.today() - dt.timedelta(days=self.keep_days)).isoformat()
            keep = [list(x) for x in sorted(self)
                    if not any(_DAY.match(p) for p in x) or max(p for p in x if _DAY.match(p)) >= cut]
            self.store.put(KV, keep)
        except Exception:
            pass
