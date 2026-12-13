import tempfile
import unittest
from pathlib import Path

from science_pulse.cards import render_card
from science_pulse.cards_academic import ARCHETYPES, pick_visual_type, render_academic_card
from science_pulse.models import Post


def make_post(post_id="acad1", meta=None, **fields):
    allowed = ("title", "hook", "body", "formula_latex", "formula_plain", "code", "domain", "source_name")
    post_fields = {key: fields.pop(key) for key in list(fields) if key in allowed}
    merged = dict(meta or {})
    merged.update(fields)  # простые именованные параметры уходят в meta
    values = dict(
        id=post_id,
        domain="physics",
        title="Спутниковая интерферометрия и математика кадра",
        hook="Как матричная алгебра находит сдвиги земной коры из космоса?",
        body="Достаточно длинный текст научного разбора для валидации качества поста "
             "и книжной вёрстки карточки академической серии. Продолжение текста для объёма.",
        formula_latex=r"NDVI = \frac{NIR - Red}{NIR + Red}",
        source_name="Тест · Книжная серия",
        meta=merged,
    )
    values.update(post_fields)
    return Post(**values)


class CanonFormulaRenderTests(unittest.TestCase):
    """Регрессия: КАЖДАЯ формула канона обязана рисоваться в mathtext.

    Была реальная поломка: `\\land`, `\\lor`, `\\lnot` в matplotlib mathtext
    не существуют, и три карточки канона (§ 2.2, § 6.1, § 6.3) выходили без
    формулы — молча, с warning в логе.
    """

    def test_all_canon_formulas_render(self):
        from matplotlib.font_manager import FontProperties
        from matplotlib.mathtext import MathTextParser

        from science_pulse.cards3b1b import _mathtext_normalize
        from science_pulse.sources.history_canon import CANON

        parser = MathTextParser("path")
        font = FontProperties(size=12)
        broken = []
        for item in CANON:
            latex = item.get("formula_latex") or ""
            if not latex:
                continue
            try:
                parser.parse("$" + _mathtext_normalize(latex) + "$", dpi=72, prop=font)
            except Exception as exc:  # pragma: no cover - зависит от mathtext
                broken.append((item["id"], latex[:60], str(exc).splitlines()[-1][:80]))
        self.assertEqual(broken, [], f"формулы без рендера: {broken}")

    def test_short_comparisons_are_translated(self):
        """mathtext не знает `\\ge`/`\\le`/`\\ne` — короткие формы обязаны заменяться."""
        from matplotlib.font_manager import FontProperties
        from matplotlib.mathtext import MathTextParser

        from science_pulse.cards3b1b import _mathtext_normalize

        parser = MathTextParser("path")
        font = FontProperties(size=12)
        for latex in (r"\forall S \subseteq L:\ |N(S)| \ge |S|", r"a \le b", r"x \ne y"):
            normalized = _mathtext_normalize(latex)
            self.assertNotIn(r"\ge ", normalized)
            self.assertNotIn(r"\le ", normalized)
            parser.parse("$" + normalized + "$", dpi=72, prop=font)

    def test_logic_connectives_are_translated(self):
        from science_pulse.cards3b1b import _mathtext_normalize

        text = _mathtext_normalize(
            r"a \land b, \; a \lor b, \; \lnot a, \pmod{n}, P \implies Q, R \iff S"
        )
        for bad in (r"\land", r"\lor", r"\lnot", r"\pmod", r"\implies", r"\iff"):
            self.assertNotIn(bad, text)
        for good in (r"\wedge", r"\vee", r"\neg", "mod", r"\Rightarrow", r"\Leftrightarrow"):
            self.assertIn(good, text)

    def test_logic_card_formula_renders(self):
        from matplotlib.font_manager import FontProperties
        from matplotlib.mathtext import MathTextParser

        from science_pulse.cards3b1b import _mathtext_normalize

        parser = MathTextParser("path")
        parser.parse("$" + _mathtext_normalize(r"P \implies Q") + "$", dpi=72, prop=FontProperties(size=12))


class AcademicCardTests(unittest.TestCase):
    def test_pick_visual_type_meta_override(self):
        for archetype in ARCHETYPES:
            post = make_post(meta={"visual_type": archetype})
            # «standard_plot» — обещание честного графика; структурная формула
            # (NDVI) его не выполняет, поэтому уходит в «концепт».
            expected = "concept" if archetype == "standard_plot" else archetype
            self.assertEqual(pick_visual_type(post), expected)

    def test_non_arithmetic_formula_avoids_random_curve(self):
        """∇/∫/∑/mod-формула не рисуется как случайная кривая f(x).

        Для 15 неарифметических формул канона (Максвелл, Архимед, Фурье,
        Пифагор в норме вектора) чертёж переключается на сводную карточку —
        детерминированно, без дефолтной синусоиды.
        """
        post = make_post(
            "nabla1",
            title="Уравнения Максвелла",
            formula_latex=r"\nabla \cdot \mathbf{E} = \frac{\rho}{\varepsilon_0}",
            formula_plain="∇·E = ρ/ε₀",
            source_name="Фундамент Науки · Максвелл",
        )
        self.assertEqual(pick_visual_type(post), "concept")
        with tempfile.TemporaryDirectory() as tmp:
            artifact = render_academic_card(post, Path(tmp) / "maxwell.png")
            self.assertIsNotNone(artifact)
            self.assertEqual((artifact.width, artifact.height), (1080, 1080))

    def test_pick_visual_type_simulation_implies_diptych(self):
        post = make_post(meta={"simulation": "tunneling"})
        self.assertEqual(pick_visual_type(post), "diptych_insar")

    def test_pick_visual_type_default(self):
        # NDVI-формула структурная (не y=f(x)) → «концепт», а не фейковый график.
        self.assertEqual(pick_visual_type(make_post()), "concept")

    def test_pick_visual_type_plottable_is_plot(self):
        post = make_post(formula_latex="", formula_plain="y = x² + 1")
        self.assertEqual(pick_visual_type(post), "standard_plot")

    def test_pick_visual_type_code(self):
        post = make_post(formula_latex="", formula_plain="", code="def solve():\n    return 42\n")
        post.title = "Алгоритм быстрой сортировки"
        self.assertEqual(pick_visual_type(post), "code_booktabs")

    def test_all_archetypes_render_1080(self):
        cases = {
            "standard_plot": make_post("a1"),
            "diptych_insar": make_post("a2", visual_type="diptych_insar", simulation="insar"),
            "cheatsheet_table": make_post("a3", visual_type="cheatsheet_table"),
            "timeline_evolution": make_post("a4", visual_type="timeline_evolution"),
            "code_booktabs": make_post("a5", visual_type="code_booktabs"),
        }
        with tempfile.TemporaryDirectory() as tmp:
            for name, post in cases.items():
                artifact = render_academic_card(post, Path(tmp) / f"{name}.png")
                self.assertIsNotNone(artifact, name)
                self.assertEqual((artifact.width, artifact.height), (1080, 1080), name)
                self.assertGreater(len(artifact.data), 10_000, name)

    def test_diptych_simulations_render(self):
        for simulation in ("insar", "ndvi", "geodesics", "tunneling", "lorenz", "lj"):
            post = make_post(f"sim_{simulation}", simulation=simulation)
            with tempfile.TemporaryDirectory() as tmp:
                artifact = render_academic_card(post, Path(tmp) / "card.png")
                self.assertIsNotNone(artifact, simulation)

    def test_render_card_auto_uses_academic_for_meta(self):
        post = make_post(meta={"visual_type": "cheatsheet_table"})
        with tempfile.TemporaryDirectory() as tmp:
            artifact = render_card(post, out_path=Path(tmp) / "card.png")
            self.assertEqual((artifact.width, artifact.height), (1080, 1080))

    def test_render_card_engine_academic(self):
        post = make_post()
        with tempfile.TemporaryDirectory() as tmp:
            artifact = render_card(post, out_path=Path(tmp) / "card.png", engine="academic")
            self.assertEqual((artifact.width, artifact.height), (1080, 1080))

    def test_meta_modern_application_visible(self):
        post = make_post(modern_application="Sentinel-1: мониторинг вулканов")
        with tempfile.TemporaryDirectory() as tmp:
            artifact = render_academic_card(post, Path(tmp) / "card.png")
            self.assertIsNotNone(artifact)


    def test_logic_proof_archetype(self):
        """6-й архетип: логика/аксиомы (логические символы, нет переменной x)."""
        post = make_post(formula_latex="", formula_plain=r"P \implies Q", source_name="Логика")
        self.assertEqual(pick_visual_type(post), "logic_proof")
        with tempfile.TemporaryDirectory() as tmp:
            artifact = render_academic_card(post, Path(tmp) / "logic.png")
            self.assertIsNotNone(artifact)
            self.assertEqual((artifact.width, artifact.height), (1080, 1080))

    def test_number_sequence_archetype(self):
        """7-й архетип: числовой ряд (OEIS / Фибоначчи)."""
        post = make_post(hook="Какой закон скрыт: 0,1,1,2,3,5,8,13,21,34,55,89?", source_name="OEIS A000045")
        self.assertEqual(pick_visual_type(post), "number_sequence")
        with tempfile.TemporaryDirectory() as tmp:
            artifact = render_academic_card(post, Path(tmp) / "seq.png")
            self.assertIsNotNone(artifact)
            self.assertEqual((artifact.width, artifact.height), (1080, 1080))

    def test_matrix_grid_archetype(self):
        post = make_post(title="Собственные значения матрицы линейного оператора")
        self.assertEqual(pick_visual_type(post), "matrix_grid")
        with tempfile.TemporaryDirectory() as tmp:
            artifact = render_academic_card(post, Path(tmp) / "matrix.png")
            self.assertIsNotNone(artifact)
            self.assertEqual((artifact.width, artifact.height), (1080, 1080))

    def test_prob_tree_archetype(self):
        post = make_post(title="Теорема Байеса и цепи Маркова", hook="Как считать вероятность?")
        self.assertEqual(pick_visual_type(post), "prob_tree")
        with tempfile.TemporaryDirectory() as tmp:
            artifact = render_academic_card(post, Path(tmp) / "prob.png")
            self.assertIsNotNone(artifact)
            self.assertEqual((artifact.width, artifact.height), (1080, 1080))

    def test_card_has_where_vars_and_qr(self):
        """«где: …» (из formula_vars/constants_used), §-номер и QR-код рисуются."""
        from science_pulse.cards_academic import qr_image

        post = make_post(meta={"section_num": "1.1", "constants_used": ["c", "hbar"]})
        with tempfile.TemporaryDirectory() as tmp:
            artifact = render_academic_card(post, Path(tmp) / "card.png")
            self.assertIsNotNone(artifact)
            self.assertGreater(len(artifact.data), 10_000)
        qr = qr_image("https://example.org/post/x.html", 68)
        self.assertIsNotNone(qr)
        self.assertEqual(qr.size, (68, 68))


if __name__ == "__main__":
    unittest.main()