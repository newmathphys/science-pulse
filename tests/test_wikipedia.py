"""Источник Wikipedia (ru): формулы из текста или привязка к канону (без сети).

D-031: пост создаётся только с проверяемой математикой — формулой из
summary ($...$) или узлом канона по названию статьи; иначе статья
пропускается.
"""
import unittest

from science_pulse.sources.wikipedia import WikipediaSource

LONG = ("Достаточно длинный текст статьи с формулой $E=mc^2$ для проверки: "
        "не короче ста сорока знаков, иначе запись отсеивается по длине. ") * 2
LONG_PLAIN = ("Достаточно длинный текст статьи без формул в plain-tекстеsummary: "
              "нужна привязка к канону по названию статьи для проверяемой математики. ") * 2


def make_config(domains=("math", "physics")):
    return type("Cfg", (), {"domains": domains, "translate": False})()


class StubHttp:
    def __init__(self, titles, summaries):
        self.titles = titles
        self.summaries = summaries

    def get_json(self, url, **kwargs):
        if "categorymembers" in str(kwargs.get("params", {}).get("list", "")):
            return {"query": {"categorymembers": [{"title": t} for t in self.titles]}}
        for title, summary in self.summaries.items():
            if title.replace(" ", "_") in url:
                return summary
        return {}


def summary(title, extract, description="Описание статьи"):
    return {
        "type": "standard",
        "title": title,
        "extract": extract,
        "description": description,
        "pageid": 42,
        "content_urls": {"desktop": {"page": f"https://ru.wikipedia.org/wiki/{title}"}},
    }


class WikipediaSourceTests(unittest.TestCase):
    def test_formula_from_summary(self):
        http = StubHttp(
            ["Теория относительности"],
            {"Теория относительности": summary("Теория относительности", LONG)},
        )
        post = WikipediaSource(make_config(), http).fetch_random("physics")
        self.assertIsNotNone(post)
        self.assertIn("E=mc^2", post.formula_latex)
        self.assertEqual(post.validate(), [])

    def test_canon_title_attachs_canon_formula(self):
        """Статья об учёном канона без $...$ получает формулу узла канона."""
        http = StubHttp(
            ["Эйнштейн"],
            {"Эйнштейн": summary("Эйнштейн", LONG_PLAIN)},
        )
        post = WikipediaSource(make_config(), http).fetch_random("physics")
        self.assertIsNotNone(post)
        self.assertTrue(post.formula_latex)
        self.assertEqual(post.meta.get("canon_id"), "einstein_relativity")
        self.assertEqual(post.validate(), [])

    def test_article_without_formula_and_canon_is_skipped(self):
        http = StubHttp(
            ["Как варить борщ"],
            {"Как варить борщ": summary("Как варить борщ", LONG_PLAIN)},
        )
        post = WikipediaSource(make_config(), http).fetch_random("physics")
        self.assertIsNone(post, "обречённый пост не должен создаваться (D-031)")

    def test_fetch_collects_only_valid_posts(self):
        http = StubHttp(
            ["Как варить борщ", "Эйнштейн"],
            {
                "Как варить борщ": summary("Как варить борщ", LONG_PLAIN),
                "Эйнштейн": summary("Эйнштейн", LONG_PLAIN),
            },
        )
        posts = WikipediaSource(make_config(), http).fetch(limit=2)
        self.assertTrue(posts)
        # Все возвращённые посты валидны; статьи «борщ» среди них нет.
        for post in posts:
            self.assertEqual(post.validate(), [])
            self.assertEqual(post.meta.get("canon_id"), "einstein_relativity")


if __name__ == "__main__":
    unittest.main()
