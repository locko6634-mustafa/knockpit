"""Questions whose hook is waiting for an answer from the screen."""
import threading
import time

from .links import clean_text

HOLD = 20         # one request of the hook stays open this long, then it asks again
GONE = 6          # without a new request for this long, the hook is gone
MAX_QUESTIONS = 32


class Held:
    def __init__(self, now=time.time, clock=time.monotonic):
        self._now, self._clock = now, clock
        self._cond = threading.Condition()
        self._items = {}   # id -> {chat, since, questions, answers, waiting, seen, released}

    def open(self):
        """Chat id -> the question held last."""
        with self._cond:
            self._drop_old()
            return {q["chat"]: {"id": k, "since": q["since"], "questions": q["questions"]}
                    for k, q in self._items.items() if q["answers"] is None and not q["released"]}

    def waiting(self):
        """All of them: [(id, chat id, since, texts of its questions)]. The screen shows one of a chat at a time."""
        with self._cond:
            return [(k, q["chat"], q["since"], [x["question"] for x in q["questions"]]) for k, q in self._items.items() if q["answers"] is None and not q["released"]]

    def _drop_old(self):
        now = self._clock()
        for k in [k for k, q in self._items.items() if not q["waiting"] and now - q["seen"] > GONE]:
            del self._items[k]

    def wait(self, key, chat, questions, gone=lambda: False, hold=HOLD):
        """Called by the request of the hook: {"state": "answer", "answers"} | {"state": "wait"} | {"state": "release"}."""
        with self._cond:
            self._drop_old()
            if key not in self._items:
                if len(self._items) >= MAX_QUESTIONS:
                    return {"state": "release"}
                self._items[key] = {"chat": chat, "since": self._now(), "questions": questions, "answers": None, "waiting": 0, "seen": 0, "released": False}
            q = self._items[key]
            q["waiting"] += 1
            end = self._clock() + hold
            try:
                while q["answers"] is None and not q["released"]:
                    left = end - self._clock()
                    if left <= 0:
                        return {"state": "wait"}
                    self._cond.wait(min(left, 0.5))
                    if gone():
                        q["released"] = True
                if q["released"]:
                    self._items.pop(key, None)
                    return {"state": "release"}
                return {"state": "answer", "answers": q["answers"]}
            finally:
                q["waiting"] -= 1
                q["seen"] = self._clock()

    def delivered(self, key):
        """The answer was written to the hook."""
        with self._cond:
            q = self._items.pop(key, None)
            if q:
                q["delivered"] = True
            self._cond.notify_all()

    def release(self, key):
        """The question was answered somewhere else."""
        with self._cond:
            if q := self._items.get(key):
                q["released"] = True
                self._cond.notify_all()

    def answer(self, key, picks, patience=3):
        """`picks`: one {"options": [index], "text": str} per question. True once the hook has the answer; ValueError if the picks do not fit."""
        with self._cond:
            q = self._items.get(key)
            if not q or q["answers"] is not None or q["released"]:
                return False
            q["answers"] = build_answers(q["questions"], picks)
            self._cond.notify_all()
            end = self._clock() + patience
            while not q.get("delivered") and self._clock() < end and not q["released"]:
                self._cond.wait(0.2)
            if not q.get("delivered"):
                q["released"] = True
            return bool(q.get("delivered"))


def build_answers(questions, picks):
    """{question: answer} as Claude Code expects it: the exact label, several labels joined with a comma, or the person's own words."""
    if not isinstance(picks, list) or len(picks) != len(questions):
        raise ValueError("picks")
    out = {}
    for q, p in zip(questions, picks):
        chosen, text = (p.get("options"), p.get("text")) if isinstance(p, dict) and set(p) <= {"options", "text"} else (None, None)
        labels = [o["label"] for o in q["options"]]
        if not isinstance(chosen, list) or any(type(i) is not int or not 0 <= i < len(labels) for i in chosen) or len(set(chosen)) != len(chosen):
            raise ValueError("picks")
        words = [labels[i] for i in sorted(chosen)]
        if text not in (None, ""):
            words.append(clean_text(text))
        if not words or len(words) > 1 and not q["multiSelect"]:
            raise ValueError("picks")
        out[q["question"]] = ", ".join(words)
    return out


def check_questions(raw):
    """The `questions` of an AskUserQuestion call, reduced to what is used; ValueError if they have another shape."""
    if not isinstance(raw, list) or not 1 <= len(raw) <= 10:
        raise ValueError("questions")
    out = []
    for q in raw:
        options = q.get("options") if isinstance(q, dict) else None
        if (not isinstance(options, list) or len(options) > 20 or not isinstance(q.get("question"), str) or not q["question"].strip()
                or any(not isinstance(o, dict) or not isinstance(o.get("label"), str) or not o["label"] for o in options)):
            raise ValueError("questions")
        out.append({"question": q["question"], "multiSelect": q.get("multiSelect") is True,
                    "options": [{"label": o["label"], "description": o["description"] if isinstance(o.get("description"), str) else ""} for o in options]})
    if len({q["question"] for q in out}) != len(out):
        raise ValueError("questions")
    return out
