import unittest

from science_pulse.models import Post
from science_pulse.post_proof import build_post_proof, format_proof_line
from science_pulse.text import (
    check_unmapped_latex,
    clean_latex_for_telegram,
    clean_text,
    strip_stress_marks,
    fingerprint,
    formula_kind,
    formula_to_unicode,
    hamming,
    lead_sentence,
    mask_protected,
    simhash64,
    smart_sentence_truncate,
    split_text,
    unmask_protected,
)


class TextTests(unittest.TestCase):
    def test_mask_preserves_latex_and_code(self):
        source = "Текст $E=mc^2$ и код `print(1)` и блок ```py\nx=1\n```."
        masked, saved = mask_protected(source)
        self.assertNotIn("E=mc^2", masked)
        self.assertIn("ZZZP", masked)
        restored = unmask_protected(masked, saved)
        self.assertEqual(restored, source)

    def test_split_respects_limit_and_formula(self):
        text = ("Первое предложение с формулой $a^2+b^2=c^2$. " * 40).strip()
        chunks = split_text(text, 200)
        self.assertTrue(chunks)
        self.assertTrue(all(len(chunk) <= 200 for chunk in chunks))
        self.assertEqual("".join(chunks).replace(" ", ""), text.replace(" ", ""))

    def test_split_short_text(self):
        self.assertEqual(split_text("короткий текст", 100), ["короткий текст"])

    def test_simhash_near_duplicate(self):
        a = "Квантовый осциллятор и полином Эрмита описывает нулевые колебания вакуума"
        b = "Квантовый осциллятор и полином Эрмита описывает нулевые колебания вакуума!"
        c = "Совершенно другой текст про теорию графов, алгоритмы и сложность"
        self.assertLessEqual(hamming(simhash64(a), simhash64(b)), 4)
        self.assertGreater(hamming(simhash64(a), simhash64(c)), 6)

    def test_fingerprint_stable(self):
        class Item:
            title = "Теорема"
            body = "Одинаковый текст"
            formula_plain = "x=1"

        self.assertEqual(fingerprint(Item()), fingerprint(Item()))

    def test_formula_unicode(self):
        result = formula_to_unicode(r"\frac{a}{b} = \sqrt{x^2 + \pi}")
        self.assertIn("π", result)
        self.assertIn("√", result)
        self.assertIn("/", result)

    def test_formula_unicode_nested_frac(self):
        result = formula_to_unicode(r"$\frac{\textrm{d}y}{\textrm{d}x}$")
        self.assertEqual(result, "(dy)/(dx)")

    def test_clean_latex_for_telegram(self):
        result = clean_latex_for_telegram(r"$E_n=\hbar\omega$, $\mathbb{R}$, $\mathcal{O}(n \log n)$, $10^{-6}\:\rm s$")
        self.assertIn("Eₙ", result)
        self.assertIn("ℏ", result)
        self.assertIn("ℝ", result)
        self.assertIn("O(n log n)", result)
        self.assertIn("10⁻⁶ s", result)
        self.assertNotIn("$", result)
        self.assertNotIn("\\", result)

    def test_stress_marks_are_stripped(self):
        """Знаки ударения из Википедии не должны попадать читателю."""
        self.assertEqual(strip_stress_marks("бу́фер, мн. ч. буфера́"), "буфер, мн. ч. буфера")
        self.assertEqual(clean_text("Физи́ческая величина́"), "Физическая величина")

    def test_common_latex_operators_are_not_lost(self):
        """Валидные макросы не должны уходить в карантин как «неизвестные»."""
        for formula in (r"\iint f", r"\iiint f", r"\deg p", r"\top \bot", r"\mathsf{AB}"):
            self.assertEqual(check_unmapped_latex(formula), [], formula)
        self.assertIn("∬", clean_latex_for_telegram(r"\iint f"))
        self.assertIn("⊤", clean_latex_for_telegram(r"\top"))
        self.assertEqual(clean_latex_for_telegram(r"\mathsf{AB}"), "AB")

    def test_structural_latex_not_flagged(self):
        """Структурный/греческий LaTeX не должен ложно уходить в карантин."""
        for formula in (
            r"\rm{x}", r"\langle \psi | \rangle", r"\lvert x \rvert",
            r"\lVert v \rVert", r"\overline{x}", r"\textbf{x}", r"\underline{x}",
            r"\begin{pmatrix} a & b \\ c & d \end{pmatrix}", r"\hat{x}",
        ):
            self.assertEqual(check_unmapped_latex(formula), [], formula)
        self.assertIn("⟨", clean_latex_for_telegram(r"\langle \psi | \rangle"))
        self.assertIn("ψ", clean_latex_for_telegram(r"\psi"))
        # Матрица сохраняет скобки, а `\\` не даёт мнимой команды `\c`.
        self.assertIn("(", clean_latex_for_telegram(r"\begin{pmatrix}a\\b\end{pmatrix}"))
        # Настоящая неизвестная команда по-прежнему ловится (fail-closed).
        self.assertEqual(check_unmapped_latex(r"\foobar{x}"), ["foobar"])

    def test_set_theory_latex_not_flagged(self):
        """Команды теории множеств/делимости валидны — не блокируют цепочку."""
        for formula in (
            r"\forall S \subseteq L", r"A \supseteq B", r"A \subsetneq B",
            r"\emptyset", r"A \triangle B", r"a \neq b", r"n \nmid m",
            r"\therefore", r"\because", r"\aleph_0",
        ):
            self.assertEqual(check_unmapped_latex(formula), [], formula)
        self.assertIn("⊆", clean_latex_for_telegram(r"\forall S \subseteq L"))
        self.assertIn("∅", clean_latex_for_telegram(r"\emptyset"))

    def test_truncate_balanced_keeps_brackets(self):
        """Обрезка формулы не оставляет незакрытых скобок (рубеж brackets)."""
        from science_pulse.standards import brackets_balanced
        from science_pulse.text import truncate_balanced

        long_formula = "-(x⁶·(J₀(x)/2 - J₂(x)/2) - 18·x⁵·J₁(x) - 288·x⁴·(J₀(x)/2 - J₂(x)/2) + 120·x⁴·J₀(x) + 768·x³·J₁(x) + 9600·x²·(J₀(x)/2 - J₂(x)/2))"
        out = truncate_balanced(long_formula, 60)
        self.assertLessEqual(len(out), 60)
        self.assertTrue(brackets_balanced(out)[0], out)
        # Короткая строка не трогается.
        self.assertEqual(truncate_balanced("a(b)c", 20), "a(b)c")

    def test_smart_truncate_keeps_sentence(self):
        text = "Первое предложение. Второе предложение с формулой $x^2$. Третье предложение."
        result = smart_sentence_truncate(text, 20, 40)
        self.assertTrue(result.endswith(".") or result.endswith("…"))
        self.assertNotIn("$", result)

    def test_lead_sentence(self):
        body = "Что в этом такого? Когда квантовая механика была открыта, физики получили новый язык описания мира."
        self.assertTrue(lead_sentence(body, 120).startswith("Когда квантовая"))


class ReadableMathTests(unittest.TestCase):
    """Сырой sympy-вывод не должен попадать читателю (`x**6`, `besselj(0, x)`)."""

    def test_sympy_names_and_powers_are_humanized(self):
        raw = "-(x**6*besselj(1, x) + 24*x**5*besselj(0, x))/x**6"
        pretty = formula_to_unicode(raw, 140)
        self.assertNotIn("**", pretty)
        self.assertNotIn("besselj", pretty)
        self.assertIn("J₁(x)", pretty)
        self.assertIn("J₀(x)", pretty)
        self.assertIn("x⁶", pretty)
        self.assertIn("·", pretty)

    def test_latex_formula_still_converted(self):
        self.assertIn("x²", formula_to_unicode(r"x^2 + y^2 = z^2"))

    def test_code_is_left_alone(self):
        code = "def solve(self):\n    return self.value ** 2"
        out = formula_to_unicode(code)
        self.assertIn("def solve(self):", out)
        self.assertIn("**", out, "степень в коде не превращается в знак умножения")
        self.assertNotIn("·", out)

    def test_kind_recognizes_python_power_as_math(self):
        self.assertEqual(formula_kind("x**6 + 1"), "math")


class ProofLineTests(unittest.TestCase):
    """`nan` из разрывов не показывается как результат точного расчёта."""

    def test_nan_points_are_skipped(self):
        post = Post(id="nan1", domain="math", title="Разрыв в нуле",
                    hook="Что будет при делении на ноль?",
                    body="Функция 1/x имеет разрыв в нуле, поэтому точка x = 0 пропускается. " * 3,
                    formula_latex=r"\frac{1}{x}", formula_plain="1/x", source_name="Тест")
        line = format_proof_line(build_post_proof(post))
        self.assertNotIn("nan", line.lower())
        self.assertIn("x(1)", line)

    def test_all_points_non_finite_gives_empty_line(self):
        post = Post(id="nan2", domain="math", title="Логарифм нуля",
                    hook="Где функция не определена?",
                    body="Логарифм определён только для положительных чисел, остальное не считаем. " * 3,
                    formula_latex=r"\log(x)/x", formula_plain="log(x)/x", source_name="Тест")
        proof = build_post_proof(post)
        self.assertNotIn("nan", str(proof.get("computed_example", "")).lower())


if __name__ == "__main__":
    unittest.main()
