"""Builds a made-up `~/.claude` to try the real server by hand: py tests/fake_home.py DIR [PID]
The chats count as open while the process PID runs, normally the terminal.
Then: CLAUDE_CONFIG_DIR=DIR KNOCKPIT_HOME=DIR/knockpit python -m knockpit"""
import json
import os
import re
import sys
import time
from pathlib import Path

from helpers import items, plan, request, result, row, text, tool, wrap_up, write

ASK = {"questions": [{"question": "How many people should the recipes serve?", "header": "Portions", "multiSelect": False, "options": [
    {"label": "All for 4 people (Recommended)", "description": "The size people search for most."}, {"label": "Let the reader choose", "description": "Takes one more day."}]}]}


def build(root, pid=None):
    now = time.time()
    root = Path(root).resolve()

    def chat(key, project, title, rows, status=None):
        folder = root / "code" / project
        folder.mkdir(parents=True, exist_ok=True)
        path = root / "projects" / re.sub(r"[^A-Za-z0-9]", "-", str(folder)) / f"{key}.jsonl"
        write(path, [dict(r, cwd=str(folder), sessionId=key) for r in rows] + [{"type": "custom-title", "customTitle": title, "sessionId": key}], "w")
        if status:
            s = root / "sessions" / f"{key}.json"
            s.parent.mkdir(exist_ok=True)
            s.write_text(json.dumps({"pid": pid or os.getppid(), "sessionId": key, "status": status, "cwd": str(folder)}), encoding="utf-8")
        return path

    chat("c-window", "recipe-book", "Recipe portions", [request("Even out the portions", now - 900), text("The amounts in 86 recipes do not match.", now - 130, False), tool("AskUserQuestion", ASK, now - 120, "ask")], "waiting")
    chat("c-text", "word-cards", "Example sentences", [request("Write example sentences", now - 800), text("The first 200 cards are done. Shall I go on with the remaining 200 cards?", now - 200)], "idle")
    chat("c-work", "bike-map", "Climbs on the map", [request("Colour the climbs", now - 700), tool("TodoWrite", {"todos": [
        {"content": "Load the height data", "status": "completed", "activeForm": "Loading the height data"}, {"content": "Colour the climbs", "status": "in_progress", "activeForm": "Colouring the climbs"},
        {"content": "Check the legend", "status": "pending", "activeForm": "Checking the legend"}]}, now - 60, "todo"), result("todo", now - 59)], "busy")
    chat("c-work2", "podcast-archive", "Episode transcripts", [request("Transcribe the episodes", now - 600), plan(now - 90, items=items(("Mark the speakers", "in_progress"), ("Build the index", "pending"))), result("plan", now - 89)], "busy")
    chat("c-box", "book-club", "Member sign-in page", [request("Build the sign-in page", now - 500), wrap_up("The sign-in page is ready.", "Publish the page?", [{"label": "Publish"}, {"label": "Not yet"}], now - 100), result("box", now - 99), text("Ready.", now - 98)], "idle")
    chat("c-stuck", "chess-clock", "Vibration on phones", [request("Make it vibrate", now - 500), row("assistant", {"role": "assistant", "content": [{"type": "text", "text": "You've hit your limit"}], "stop_reason": "stop_sequence"}, now - 300, isApiErrorMessage=True, error="rate_limit")], "idle")
    chat("c-done", "plant-calendar", "Watering days", [request("Work out the watering days", now - 400), text("Watering days are in the calendar.", now - 50)])
    chat("c-rest", "pocket-money", "Monthly overview", [request("Draw the overview", now - 9000), text("The monthly overview is ready.", now - 7000)], "idle")
    return root


if __name__ == "__main__":
    print(build(sys.argv[1], int(sys.argv[2]) if len(sys.argv) > 2 else None))
