"""Тесты предполётной нормализации внешних текстов (D-033, шаг 2).

Новые чистые функции подключены в clean_text и внешние источники;
старые тесты test_text.py не изменялись и должны оставаться зелёными.
"""
import unicodedata
import unittest

from science_pulse.text import (
    check_unmapped_latex,
    clean_latex_for_telegram,
    clean_text,
    dedup_adjacent_paragraphs,
    strip_cyrillic_stress_marks,
    trim_truncated_tail,
)


class CyrillicStressTests(unittest.TestCase):
    def test_cyrillic_stress_removed_latin_preserved(self):
        text = "Физи́ческая величина́ у Пуанкаре и Шрёдингера"
        out = strip_cyrillic_stress_marks(text)
        self.assertIn("Физическая величина", out)
        self.assertIn("Пуанкаре", out)
        self.assertIn("Шрёдингера", out)

    def test_latin_diacritics_survive_nfd_and_nfc(self):
        nfd = unicodedata.normalize("NFD", "Poincaré и Schrödinger")
        out = strip_cyrillic_stress_marks(nfd)
        self.assertEqual(out, "Poincaré и Schrödinger")

    def test_clean_text_keeps_latin_but_strips_cyrillic(self):
        out = clean_text("Физи́ческая теорема Пуанкаре")
        self.assertEqual(out, "Физическая теорема Пуанкаре")


class ParagraphDedupTests(unittest.TestCase):
    def test_identical_adjacent_paragraphs_collapsed(self):
        text = "Первый абзац.\n\nПервый абзац.\n\nСовершенно другой абзац."
        out = dedup_adjacent_paragraphs(text)
        self.assertEqual(out, "Первый абзац.\n\nСовершенно другой абзац.")

    def test_similar_paragraphs_above_threshold_collapsed(self):
        first = "Квантовый осциллятор описывает колебания частицы в потенциале."
        second = "Квантовый осциллятор описывает колебания частицы в потенциале!"
        out = dedup_adjacent_paragraphs(f"{first}\n\n{second}")
        self.assertEqual(out, first)

    def test_different_paragraphs_kept(self):
        text = "Про теорию графов.\n\nПро алгоритм сортировки."
        self.assertEqual(dedup_adjacent_paragraphs(text), text)

    def test_non_adjacent_duplicates_kept(self):
        text = "Повтор.\n\nДругой текст.\n\nПовтор."
        self.assertEqual(dedup_adjacent_paragraphs(text), text)

    def test_clean_text_dedups_paragraphs(self):
        out = clean_text("Один абзац.\n\nОдин абзац.\n\nДругой абзац.")
        self.assertEqual(out, "Один абзац.\n\nДругой абзац.")


class TruncatedTailTests(unittest.TestCase):
    def test_tail_ellipsis_cut_at_sentence_boundary(self):
        text = "Первое предложение. Второе предложение. Хвост обрывается…"
        out = trim_truncated_tail(text)
        self.assertEqual(out, "Первое предложение. Второе предложение.")

    def test_tail_three_dots_cut(self):
        text = "Первое предложение. Второе предложение. Третий обрыв..."
        self.assertEqual(
            trim_truncated_tail(text), "Первое предложение. Второе предложение."
        )

    def test_no_sentence_boundary_leaves_text(self):
        text = "Просто обрыв без точки…"
        self.assertEqual(trim_truncated_tail(text), text)

    def test_middle_ellipsis_untouched(self):
        text = "Диапазон a…b и код `f(...)` внутри текста. Конец."
        self.assertEqual(trim_truncated_tail(text), text)

    def test_text_without_ellipsis_untouched(self):
        text = "Полный текст без обрыва."
        self.assertEqual(trim_truncated_tail(text), text)


class FormulaOperatorPreservationTests(unittest.TestCase):
    """Фикстуры потерь операторов, всплывших в ленте (D-033)."""

    def test_unicode_operators_survive_clean_text(self):
        for sample in ("a · b", "√(a²)", "‖a‖", "mẍ + kx = 0"):
            self.assertIn(sample, clean_text(f"Уравнение: {sample}"), sample)

    def test_latex_scalar_product_and_root(self):
        self.assertIn("·", clean_latex_for_telegram(r"a \cdot b"))
        self.assertIn("√", clean_latex_for_telegram(r"\sqrt{a^2}"))
        self.assertIn("‖", clean_latex_for_telegram(r"\lVert a \rVert"))

    def test_time_derivative_double_dot_preserved(self):
        """m\\ddot{x} не должен превращаться в «mx» — терялась ẍ."""
        out = clean_latex_for_telegram(r"m\ddot{x} + kx = 0")
        self.assertIn("ẍ", out)
        self.assertNotIn("mx +", out)

    def test_time_derivative_single_dot_preserved(self):
        out = clean_latex_for_telegram(r"\dot{x} + \hat{a}")
        self.assertIn("ẋ", out)
        self.assertIn("â", out)

    def test_operators_not_flagged_as_unmapped(self):
        for formula in (r"a \cdot b", r"\sqrt{a^2}", r"\lVert a \rVert", r"m\ddot{x}"):
            self.assertEqual(check_unmapped_latex(formula), [], formula)


if __name__ == "__main__":
    unittest.main()
