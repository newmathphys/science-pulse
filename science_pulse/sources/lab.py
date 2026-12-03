"""Источник «Лаборатория»: детерминированные численные стенды как посты.

Каждый пост — реальный запуск движка из `science_pulse/simulate.py`: пост несёт
`meta["simulation"]` (карточка рисует диптих) и конкретное число из прогона
(эталон, а не пересказ). Сеть не нужна, LLM не участвует — только NumPy/SciPy.

Тир `curriculum` (не `online`): проверяемая математика есть всегда (формула +
число из прогона), поэтому рубеж `content` (D-011) не бракует.
"""
from __future__ import annotations

from typing import Any, Callable, Dict, List

from ..models import Post, make_id
from .base import Source


def _fmt(value: Any, digits: int = 6) -> str:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return str(value)
    if number == 0:
        return "0"
    if abs(number) >= 1e5 or abs(number) < 1e-3:
        return f"{number:.{digits}g}"
    return f"{number:.4f}".rstrip("0").rstrip(".")


def _np_max(grid: Any) -> float:
    """Максимум по числовому 2D-полю (без импорта NumPy в этом модуле)."""
    try:
        return float(max(float(value) for row in grid for value in row))
    except TypeError:
        try:
            return float(max(grid))
        except TypeError:
            return float(grid)


def _metric(kind: str, data: Dict[str, Any]) -> str:
    """Одно проверяемое число из прогона — то, что читатель может пересчитать."""
    if kind == "insar":
        return f"пик смещения {_fmt(max(abs(float(x)) for x in data['profile']))} м"
    if kind == "ndvi":
        values = [float(x) for x in data["profile"]]
        return f"NDVI от {_fmt(min(values))} до {_fmt(max(values))}"
    if kind == "ocean_altimetry":
        return f"перепад высот поверхности {_fmt(data['range_m'], 4)} м по модели Брауна"
    if kind == "grace_geoid":
        return f"амплитуда геоида {_fmt(_np_max(data['geoid']))} м (степень {data['degree']})"
    if kind == "wind_field":
        return f"|v|max = {_fmt(data['max_speed'])} м/с · ζmax = {_fmt(data['max_vorticity'])} с⁻¹"
    if kind == "mercury_precession":
        return f"смещение перигелия {_fmt(data['gr_arcsec_per_century'], 4)}″ за век"
    if kind == "ligo_chirp":
        return f"масса чирпа {_fmt(data['chirp_mass'])} M☉ · излучение {_fmt(data['radiated_m_sun'])} M☉"
    if kind == "seismic_ps":
        distances = data["distance_km"]
        try:
            far = float(max(distances))
        except TypeError:
            far = float(distances)
        return f"эпицентр на {_fmt(far)} км по наибольшей задержке P/S"
    if kind == "cern_dimuon":
        return f"пик {_fmt(data['peak_mass'])} ГэВ (истина {_fmt(data['true_mass'])} ГэВ)"
    if kind == "sparse_cg":
        return f"CG сошёлся за {int(data['cg_steps'])} шагов (плотность {_fmt(data['density'])}%)"
    if kind == "sat_tsp":
        return f"2-opt сократил маршрут на {_fmt(data['improvement_pct'])}%"
    if kind == "voronoi_laplacian":
        return f"число Фидлера λ₂ = {_fmt(data['fiedler'])}"
    if kind == "sat_phase":
        return f"порог выполнимости α ≈ {_fmt(data['alpha_critical'])}"
    if kind == "geodesics":
        return "отклонение луча у чёрной дыры (численное интегрирование)"
    if kind == "tunneling":
        return "коэффициент прохождения барьера T(E) из split-step FFT"
    if kind == "lorenz":
        return "аттрактор Лоренца (RK4): чувствительность к начальным данным"
    if kind == "lj":
        return "потенциал Леннард-Джонса V(r) и сила F(r)"
    return ""


def _run(kind: str) -> Dict[str, Any]:
    from .. import simulate

    engines: Dict[str, Callable[[], Dict[str, Any]]] = {
        "insar": simulate.insar_interferogram,
        "ndvi": simulate.ndvi_map,
        "ocean_altimetry": simulate.ocean_altimetry,
        "grace_geoid": simulate.grace_geoid,
        "wind_field": simulate.wind_field,
        "mercury_precession": simulate.mercury_precession,
        "ligo_chirp": simulate.ligo_chirp,
        "seismic_ps": simulate.seismic_triangulation,
        "cern_dimuon": simulate.cern_dimuon_peak,
        "sparse_cg": simulate.sparse_cg_convergence,
        "sat_tsp": simulate.tsp_route,
        "voronoi_laplacian": simulate.voronoi_delaunay_laplacian,
        "sat_phase": simulate.sat_phase_transition,
    }
    engine = engines.get(kind)
    return engine() if engine else {}


# kind → (domain, заголовок, крючок, формула, начальный пост)
LABS: Dict[str, Dict[str, str]] = {
    "insar": {
        "domain": "physics",
        "title": "InSAR: интерферограмма Sentinel-1 и подъём очага",
        "hook": "Как по фазе радарного сигнала из космоса увидеть подъём вулкана на сантиметры?",
        "formula": r"\Delta\varphi = \frac{4\pi}{\lambda}\,\Delta R",
        "body": (
            "Радар Sentinel-1 (C-диапазон, λ ≈ 5.56 см) дважды снимает одну и ту же "
            "полосу Земли. Разность фаз двух снимков линейно связана со смещением "
            "поверхности вдоль луча: Δφ = 4π·ΔR/λ. Модель: подъём вулканического очага "
            "плюс сброс по разлому плюс атмосферный шум. Кольца интерферограммы — это "
            "изолинии смещения с шагом λ/2 ≈ 2.8 см."
        ),
    },
    "ndvi": {
        "domain": "physics",
        "title": "NDVI: индекс растительности из полос NIR и Red",
        "hook": "Почему два снимка в разных каналах дают карту живой растительности?",
        "formula": r"\mathrm{NDVI} = \frac{\mathrm{NIR} - \mathrm{Red}}{\mathrm{NIR} + \mathrm{Red}}",
        "body": (
            "Здоровая листва отражает ближний инфракрасный свет и поглощает красный. "
            "Нормированная разность (NIR−Red)/(NIR+Red) даёт индекс от −1 до 1: "
            "плотная растительность — ближе к 1, вода и асфальт — около нуля и ниже. "
            "Стенд строит синтетические полосы NIR/Red и карту индекса."
        ),
    },
    "ocean_altimetry": {
        "domain": "physics",
        "title": "Альтиметрия океана: Sentinel-6 и форма отражённого импульса",
        "hook": "Как спутник измеряет высоту волны, не касаясь воды?",
        "formula": r"h = c\,\Delta t / 2",
        "body": (
            "Альтиметр шлёт радиоимпульс вниз и ловит отражение: высота поверхности — "
            "половина произведения скорости света на задержку. Форма отражённого "
            "импульса (модель Брауна: ведущий край, плато, спад) кодирует высоту волн. "
            "Миссии Sentinel-6 и Jason-3 меряют топографию океана с точностью до сантиметров."
        ),
    },
    "grace_geoid": {
        "domain": "physics",
        "title": "GRACE-FO: аномалии геоида по сферическим гармоникам",
        "hook": "Как взвесить воду в океане и лёд в Гренландии, не выходя из космоса?",
        "formula": r"N(\theta,\varphi) = R\sum_{l,m}\left(\frac{R}{r}\right)^{l+1} C_{lm} Y_{lm}(\theta,\varphi)",
        "body": (
            "Два спутника GRACE-FO летят друг за другом; изменения расстояния между ними "
            "чувствуют перераспределение массы. Разложение гравитационного поля по "
            "сферическим гармоникам даёт геоид: там, где масса больше (лёд, вода, горы), "
            "поверхность уровня моря «вспухает». Стенд строит синтетические аномалии."
        ),
    },
    "wind_field": {
        "domain": "physics",
        "title": "Поле ветра GOES/Meteosat: функция тока и завихрённость",
        "hook": "Как из снимков облаков восстановить поле ветра и найти циклоны?",
        "formula": r"\mathbf{u} = \nabla\times(\psi\,\hat{z}),\quad \zeta = \nabla\times\mathbf{u}",
        "body": (
            "Движение облаков между двумя кадрами даёт оптический поток — поле скоростей. "
            "Если поле бездивергентно, его задаёт скалярная функция тока ψ: u = −∂ψ/∂y, "
            "v = ∂ψ/∂x. Завихрённость ζ = ∂v/∂x − ∂u/∂y показывает, где крутится воздух: "
            "локальные максимумы ζ — центры циклонов."
        ),
    },
    "mercury_precession": {
        "domain": "physics",
        "title": "Смещение перигелия Меркурия: проверка общей теории относительности",
        "hook": "Почему орбита Меркурия медленно поворачивается, и кто это предсказал точнее Ньютона?",
        "formula": r"\Delta\omega_{\mathrm{GR}} = \frac{6\pi GM}{c^2 a(1-e^2)}",
        "body": (
            "Ньютоновская механика не объясняла лишние 43″ за век в повороте перигелия "
            "Меркурия. Общая теория относительности даёт точную поправку "
            "6πGM/(c²a(1−e²)) на оборот. Стенд интегрирует орбиту с поправкой ОТО "
            "и сравнивает с наблюдением JPL Horizons."
        ),
    },
    "ligo_chirp": {
        "domain": "physics",
        "title": "LIGO: чирп слияния чёрных дыр (GW150914)",
        "hook": "Как звучит слияние двух чёрных дыр и что в нём можно измерить?",
        "formula": r"f(t) \propto \left(t_c - t\right)^{-3/8},\quad \mathcal{M} = \frac{(m_1 m_2)^{3/5}}{(m_1+m_2)^{1/5}}",
        "body": (
            "Перед слиянием частота гравитационной волны растёт по закону "
            "(t_c − t)^(−3/8) — это «чирп». По его наклону восстанавливают массу чирпа "
            "M = (m₁m₂)^(3/5)/(m₁+m₂)^(1/5), а по амплитуде — расстояние. "
            "GW150914: две чёрных дыры ~36 и ~29 масс Солнца, излучение ~3 M☉."
        ),
    },
    "seismic_ps": {
        "domain": "physics",
        "title": "Сейсмическая триангуляция: расстояние до эпицентра по P/S-волнам",
        "hook": "Как по разнице прихода двух волн узнать, где произошло землетрясение?",
        "formula": r"d = \Delta t\,\frac{v_P\,v_S}{v_P - v_S}",
        "body": (
            "Продольная P-волна приходит раньше поперечной S-волны. Разница времён "
            "прихода Δt растёт с расстоянием: d = Δt·v_P·v_S/(v_P−v_S). "
            "Три станции дают три окружности, пересечение которых и есть эпицентр."
        ),
    },
    "cern_dimuon": {
        "domain": "physics",
        "title": "Z-бозон: пик в инвариантной массе димюонов",
        "hook": "Как из шума событий вытащить частицу, живущую 10⁻²⁵ секунды?",
        "formula": r"M = \sqrt{(E_1+E_2)^2 - |\mathbf{p}_1+\mathbf{p}_2|^2}",
        "body": (
            "Инвариантная масса пары мюонов M = √((E₁+E₂)² − |p₁+p₂|²) не зависит от "
            "системы отсчёта. На фоне Дрелл–Яна вырастает резонанс с формой "
            "Брейта — Вигнера: M ≈ 91.19 ГэВ — это Z-бозон. Пик виден, хотя частица "
            "живёт ~10⁻²⁵ с."
        ),
    },
    "sparse_cg": {
        "domain": "cs",
        "title": "Метод сопряжённых градиентов против градиентного спуска",
        "hook": "Почему симметричная разреженная система решается за десятки шагов, а не тысячи?",
        "formula": r"A\mathbf{x} = \mathbf{b},\quad \mathbf{x}_{k+1} = \mathbf{x}_k + \alpha_k\mathbf{p}_k",
        "body": (
            "Для симметричной положительно определённой матрицы A сопряжённые "
            "направления p_k ортогональны в метрике A: каждый шаг не портит предыдущие. "
            "На дискретном лапласиане это даёт сходимость за O(√κ) шагов против "
            "медленного спуска по градиенту."
        ),
    },
    "sat_tsp": {
        "domain": "cs",
        "title": "Задача коммивояжёра: жадный обход и улучшение 2-opt",
        "hook": "Насколько коротким можно сделать маршрут, переставляя всего два ребра за раз?",
        "formula": r"L = \sum_{i} \lVert \mathbf{x}_{\pi(i+1)} - \mathbf{x}_{\pi(i)} \rVert",
        "body": (
            "Жадный алгоритм строит маршрут «к ближайшему городу», но он часто "
            "самопересекается. 2-opt убирает пересечения: разворачивает участок между "
            "двумя точками, если длина падает. Каждый разворот строго уменьшает L."
        ),
    },
    "voronoi_laplacian": {
        "domain": "cs",
        "title": "Сетка Вороного—Делоне и число Фидлера λ₂",
        "hook": "Как из геометрии точек понять, насколько хорошо связана сеть?",
        "formula": r"L = D - A,\quad \lambda_2 = \min_{\mathbf{x}\perp\mathbf{1}} \frac{\mathbf{x}^\top L\mathbf{x}}{\mathbf{x}^\top\mathbf{x}}",
        "body": (
            "Диаграмма Вороного делит плоскость по ближайшей точке, Делоне соединяет "
            "соседей. Матрица Лапласиана L = D − A графа: её второе собственное значение "
            "λ₂ (число Фидлера) — мера связности. Малое λ₂ — сеть распадается на "
            "плохо связанные кластеры."
        ),
    },
    "sat_phase": {
        "domain": "cs",
        "title": "Фазовый переход 3-SAT при α ≈ 4.26",
        "hook": "Почему задачи выполнимости внезапно становятся неразрешимыми при определённой плотности?",
        "formula": r"\alpha = m/n \approx 4.26",
        "body": (
            "Случайная 3-CNF с m дизъюнктов на n переменных выполнима при малой "
            "плотности α = m/n и почти наверняка невыполнима при большой. Переход "
            "резкий, около α ≈ 4.26: там же взрывается время работы решателя. "
            "Стенд строит кривую «доля выполнимых» и трудоёмкость."
        ),
    },
}


class LabSource(Source):
    """Детерминированные численные стенды (InSAR, GRACE, LIGO, 3-SAT …)."""

    name = "lab"
    domains = ("physics", "cs", "math")
    # `curriculum`, не `online`: проверяемая математика есть всегда — рубеж
    # `content` (D-011) не должен браковать стенд за «отсутствие формулы».
    tier = "curriculum"

    def fetch(self, limit: int = 2, cycle: int = 0) -> List[Post]:
        order = list(LABS.keys())
        posts: List[Post] = []
        for offset in range(min(max(limit, 1), len(order))):
            kind = order[(int(cycle) + offset) % len(order)]
            spec = LABS[kind]
            try:
                data = _run(kind)
            except Exception:  # pragma: no cover - движок не должен ронять добычу
                continue
            metric = _metric(kind, data)
            if not metric:
                continue
            post = Post(
                id=make_id("lab", kind),
                domain=str(spec["domain"]),
                title=str(spec["title"]),
                hook=str(spec["hook"]),
                body=f"{spec['body']}\n\nРезультат прогона: {metric}. "
                     "Число воспроизводится запуском стенда — оно детерминировано "
                     "(фиксированное зерно), LLM не участвует.",
                formula_latex=str(spec["formula"]),
                formula_plain=str(spec["formula"]),
                source_name="Лаборатория SCM · численный стенд",
                source_url="",
                tier=self.tier,
                quality=0.85,
            )
            post.meta.update({
                "simulation": kind,
                "lab": True,
                "rubric": "sensor",
                "measured": metric,
            })
            posts.append(post)
        return posts

    def available(self) -> bool:
        return True

    def summary(self) -> Dict[str, Any]:
        return {"labs": len(LABS), "kinds": list(LABS.keys())}
