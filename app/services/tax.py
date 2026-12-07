"""2026 tax rules for the Telegram bot: deadlines, thresholds and regime comparison.

Mirrors src/data.js in the frontend (genDeadlines, limitInfo, compareRegimes). When the law changes,
update both places.
"""

from dataclasses import dataclass
from datetime import date

MRP, MZP = 4325, 85000
VAT_T = 10_000 * MRP          # VAT registration threshold, 43 250 000 ₸
SIMP_LIMIT = 600_000 * MRP    # simplified declaration annual income cap
IPN_T = 230_000 * MRP         # IPN 15% above this profit (general regime, IP)
SELF_LIMIT = 3_600 * MRP      # self-employed: 300 MRP a month
SOC_M = 0.10 * MZP + 0.035 * MZP + 0.05 * MZP + 0.05 * 1.4 * MZP  # IP social payments for self, a month (21 675 ₸)
THRESHOLD_STEPS = (70, 80, 90, 100)


@dataclass
class Deadline:
    id: str            # same ids as the frontend calendar, so "done" marks match
    day: date
    kind: str          # "pay" | "report"
    title: dict        # {"ru": ..., "kk": ...}
    sub: dict
    amount: float | None = None


def fmt(n: float) -> str:
    return f"{round(n or 0):,}".replace(",", " ") + " ₸"


def fmt_m(n: float) -> str:
    v = (n or 0) / 1e6
    s = f"{v:.2f}".rstrip("0").rstrip(".").replace(".", ",")
    return f"{s} млн ₸"


def simp_rate(user) -> float:
    r = getattr(user, "simp_rate", 4) or 4
    return r if 2 <= r <= 6 else 4


def _income(entries: list[dict], year: int, months: range | None = None) -> float:
    total = 0.0
    for e in entries or []:
        try:
            y, m = int(e["date"][:4]), int(e["date"][5:7])
        except (KeyError, ValueError, TypeError):
            continue
        if e.get("type") == "inc" and y == year and (months is None or m in months):
            total += float(e.get("amount") or 0)
    return total


def ytd_income(entries: list[dict], today: date) -> float:
    return _income(entries, today.year)


def _month_add(y: int, m: int, k: int) -> tuple[int, int]:
    idx = y * 12 + (m - 1) + k
    return idx // 12, idx % 12 + 1


MONTHS = {
    "ru": ["январь", "февраль", "март", "апрель", "май", "июнь", "июль", "август", "сентябрь", "октябрь", "ноябрь", "декабрь"],
    "kk": ["қаңтар", "ақпан", "наурыз", "сәуір", "мамыр", "маусым", "шілде", "тамыз", "қыркүйек", "қазан", "қараша", "желтоқсан"],
}
MONTHS_GEN = {
    "ru": ["января", "февраля", "марта", "апреля", "мая", "июня", "июля", "августа", "сентября", "октября", "ноября", "декабря"],
    "kk": MONTHS["kk"],
}


def ddmm(d: date, lang: str) -> str:
    return f"{d.day} {MONTHS_GEN[lang][d.month - 1]}"


def deadlines(user, entries: list[dict], today: date, ahead_days: int = 400) -> list[Deadline]:
    """Upcoming deadlines for this user's entity and regime, nearest first."""
    out: list[Deadline] = []
    if user.entity == "ip":
        for k in range(-1, 14):
            y, m = _month_add(today.year, today.month, k)
            py, pm = _month_add(y, m, -1)
            out.append(Deadline(
                id=f"soc-{y:04d}-{m:02d}-25", day=date(y, m, 25), kind="pay", amount=SOC_M,
                title={"ru": "Социальные платежи", "kk": "Әлеуметтік төлемдер"},
                sub={"ru": f"За {MONTHS['ru'][pm - 1]}: ОПВ, ОПВР, СО, ВОСМС", "kk": f"{MONTHS['kk'][pm - 1].capitalize()} айы үшін: МЗЖ, ЖМЗЖ, ӘА, МӘМС"},
            ))
    rate = simp_rate(user)
    for y in (today.year - 1, today.year, today.year + 1):
        if user.regime == "simp":
            for half, (rep, pay) in enumerate([(date(y, 8, 15), date(y, 8, 25)), (date(y + 1, 2, 15), date(y + 1, 2, 25))]):
                inc = _income(entries, y, range(1, 7) if half == 0 else range(7, 13))
                h_ru, h_kk = ("1-е", "1-жартыжылдық") if half == 0 else ("2-е", "2-жартыжылдық")
                out.append(Deadline(
                    id=f"910r-{y}-{half + 1}", day=rep, kind="report",
                    title={"ru": "Сдать форму 910.00", "kk": "910.00 нысанын тапсыру"},
                    sub={"ru": f"Упрощённая декларация за {h_ru} полугодие {y}", "kk": f"{y} ж. {h_kk} үшін жеңілдетілген декларация"},
                ))
                out.append(Deadline(
                    id=f"910p-{y}-{half + 1}", day=pay, kind="pay", amount=inc * rate / 100,
                    title={"ru": "Оплатить налог по 910.00", "kk": "910.00 бойынша салық төлеу"},
                    sub={"ru": f"{h_ru.capitalize()} полугодие {y}, {rate:g}% от дохода", "kk": f"{y} ж. {h_kk}, табыстың {rate:g}%-ы"},
                ))
        else:
            form = "220.00" if user.entity == "ip" else "100.00"
            tax_ru, tax_kk = ("ИПН", "ЖТС") if user.entity == "ip" else ("КПН", "КТС")
            out.append(Deadline(
                id=f"{form}r-{y}", day=date(y + 1, 3, 31), kind="report",
                title={"ru": f"Сдать декларацию {form}", "kk": f"{form} декларациясын тапсыру"},
                sub={"ru": f"Годовая декларация за {y}", "kk": f"{y} жыл үшін жылдық декларация"},
            ))
            out.append(Deadline(
                id=f"{form}p-{y}", day=date(y + 1, 4, 10), kind="pay",
                title={"ru": f"Оплатить {tax_ru}", "kk": f"{tax_kk} төлеу"},
                sub={"ru": f"За {y}, по декларации", "kk": f"{y} жыл үшін, декларация бойынша"},
            ))
    upcoming = [d for d in out if 0 <= (d.day - today).days <= ahead_days]
    return sorted(upcoming, key=lambda d: d.day)


def limit_info(user, entries: list[dict], today: date) -> dict:
    """The annual limit that matters for this regime and how much of it is used."""
    simp = user.regime == "simp"
    limit = SIMP_LIMIT if simp else VAT_T
    inc = ytd_income(entries, today)
    months = today.month
    projection = inc / months * 12 if months else inc
    return {"simp": simp, "limit": limit, "income": inc, "pct": inc / limit * 100, "projection": projection}


def compare(income_year: float, expense_share: float = 0.3, entity: str = "ip", rate: float = 4, staff: bool = False) -> list[dict]:
    """A year's taxes on each 2026 regime; cheapest eligible one is marked best."""
    inc = max(income_year, 0)
    exp = min(max(inc * expense_share, 0), inc)
    ip = entity == "ip"
    soc = SOC_M * 12 if ip else 0
    out = []
    if ip:
        why = None
        if staff:
            why = {"ru": "нельзя нанимать работников", "kk": "жалдамалы қызметкерлерге рұқсат жоқ"}
        elif inc > SELF_LIMIT:
            why = {"ru": f"доход выше лимита {fmt_m(SELF_LIMIT)} в год", "kk": f"табыс жылдық {fmt_m(SELF_LIMIT)} шегінен асады"}
        out.append({"k": "self", "name": {"ru": "Самозанятый", "kk": "Өзін-өзі жұмыспен қамтыған"}, "total": inc * 0.04, "why": why})
    out.append({
        "k": "simp", "name": {"ru": f"Упрощёнка ({rate:g}%)", "kk": f"Жеңілдетілген декларация ({rate:g}%)"},
        "total": inc * rate / 100 + soc,
        "why": {"ru": f"доход выше лимита {fmt_m(SIMP_LIMIT)}", "kk": f"табыс {fmt_m(SIMP_LIMIT)} шегінен асады"} if inc > SIMP_LIMIT else None,
    })
    base = inc - exp
    tax = (min(base, IPN_T) * 0.10 + max(base - IPN_T, 0) * 0.15) if ip else base * 0.20
    vat = (inc - exp) * 0.16 / 1.16 if inc > VAT_T else 0
    out.append({"k": "our", "name": {"ru": "ОУР", "kk": "ЖБТ"}, "total": tax + vat + soc, "why": None, "vat": vat > 0})
    ok = [o for o in out if not o["why"]]
    best = min(ok, key=lambda o: o["total"]) if ok else None
    for o in out:
        o["best"] = o is best
    return out
