"""Approved, file-backed fixtures shared by the adult voice and online reading labs."""
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DETAILS = ROOT / "hardware/mock/fixtures/story-details.json"


def fixture_books(path=DETAILS):
    document = json.loads(path.read_text(encoding="utf-8"))
    if document.get("demoOnly") is not True or not isinstance(document.get("items"), list):
        raise ValueError("A course demo fixture is required")
    return document["items"]


def online_pages(path=DETAILS):
    # The H11 lab binds its own temporary catalog to book/version 1/1.
    return fixture_books(path)[0]["pages"][:3]


def approved_pages(path=DETAILS, online=False):
    pages = {}
    for book in fixture_books(path):
        for page in book["pages"]:
            key = ("local", book["storybookId"], book["storyVersionId"], page["pageNumber"])
            pages[key] = page["text"]
    if online:
        for page in online_pages(path):
            pages[("online", 1, 1, page["pageNumber"])] = page["text"]
    return pages
