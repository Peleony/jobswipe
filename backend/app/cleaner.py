import hashlib
import html
import re
import unicodedata
from typing import Literal

from bs4 import BeautifulSoup

from .models import CleanJob, RawJob, SalaryDetails


INDUSTRY_RULES: dict[str, tuple[str, ...]] = {
    "gastro": (
        r"\bkelner\w*\b",
        r"\bkucharz\w*\b",
        r"\bbarist\w*\b",
        r"\bzmywak\w*\b",
        r"\bgastronomi\w*\b",
        r"\bkuchni\w*\b",
        r"\bpizz\w*\b",
    ),
    "magazyn": (
        r"\bmagazynier\w*\b",
        r"\bkompletacj\w*\b",
        r"\bwóz(?:ek|ka|kiem|ku|ki|ków|kami)\s+widłow(?:y|ego|emu|ym|e|ych|ymi)\b",
        r"\blogistyk\w*\b",
    ),
    "transport": (
        r"\bkierowc\w*\b",
        r"\bkurier\w*\b",
        r"\bprzew(?:óz|oz)\w*\b",
        r"\btaxi\b",
        r"\bautobus\w*\b",
        r"\bciężarow\w*\b",
    ),
    "sprzedaz_d2d": (
        r"\bprzedstawiciel\s+handlow\w*\b",
        r"\bakwizytor\w*\b",
        r"\bcall\s+center\b",
        r"\btelemarket\w*\b",
    ),
}

TAG_RULES: dict[str, tuple[str, ...]] = {
    "kat_b": (
        r"\bkat\s*\.?\s*b\b",
        r"\bprawo jazdy\s+(?:kat\s*\.?\s*|kategori\w*\s*)?b\b",
        r"\bkategoria\s+b\b",
    ),
    "sep": (
        r"\bsep\b",
        r"\bs\s*e\s*p\b",
        r"\buprawnieni\w*\s+elektrycz\w*\b",
    ),
    "kat_d": (
        r"\bkat\s*\.?\s*d(?:\s*\+\s*e)?\b",
        r"\bprawo jazdy\s+(?:kat\s*\.?\s*)?d\b",
        r"\bkategoria\s+d\b",
        r"\bkierowc\w*\s+autobus\w*\b",
    ),
    "kat_c": (
        r"\bkat\s*\.?\s*c(?:\s*\+\s*e)?\b",
        r"\bprawo jazdy\s+(?:kat\s*\.?\s*)?c\b",
        r"\bkategoria\s+c(?:\s*\+\s*e)?\b",
        r"\bkierowc\w*\s+(?:samochod\w*\s+)?ciężarow\w*\b",
    ),
    "udt": (r"\budt\b", r"\buprawnienia\s+na\s+w[oó]zk\w*\b"),
    "sanepid": (
        r"\bsanepid\w*\b",
        r"\bksiążeczk\w*\s+sanepidowsk\w*\b",
        r"\bksiazeczk\w*\s+sanepidowsk\w*\b",
    ),
    "noce_weekendy": (
        r"\b3\s*[- ]?\s*zmian\w*\b",
        r"\btrzy\s+zmian\w*\b",
        r"\bzmian\w*\s+nocn\w*\b",
        r"\bpraca\s+w\s+weekend\w*\b",
        r"\bdyspozycyjno\w*\s+w\s+weekend\w*\b",
    ),
    "prowizja_scam": (
        r"\bwynagrodzeni\w*\s+prowizyjn\w*\b",
        r"\bnieograniczon\w*\s+zarobk\w*\b",
        r"\bwłasn\w*\s+działaln\w*\b",
        r"\bwlasn\w*\s+dzialaln\w*\b",
        r"\bb2b\b",
    ),
    "orzeczenie": (
        r"\borzeczeni\w*\s+o\s+(?:stop(?:ie|ni)\w*\s+)?niepełnosprawnoś\w*\b",
        r"\borzeczeni\w*\s+o\s+(?:stop(?:ie|ni)\w*\s+)?niepelnosprawnosc\w*\b",
        r"\bstop(?:ie|ni)\w*\s+niepełnosprawnoś\w*\b",
        r"\bstop(?:ie|ni)\w*\s+niepelnosprawnosc\w*\b",
    ),
    "zlecenie_student": (
        r"\bumow\w*\s+zlecen\w*\b",
        r"\bzlecen\w*\s+dla\s+student\w*\b",
        r"\bstatus\s+student\w*\b",
    ),
    "bez_doswiadczenia": (
        r"\bbez\s+(?:wymagan\w*\s+)?doświadczen\w*\b",
        r"\bbez\s+(?:wymagan\w*\s+)?doswiadczen\w*\b",
        r"\bnie\s+wymagamy\s+doświadczen\w*\b",
        r"\bnie\s+wymagamy\s+doswiadczen\w*\b",
        r"\bprzyuczym\w*\b",
    ),
}

_AMOUNT = r"(?:\d{1,3}(?:[ .\u00a0\u202f]\d{3})+|\d+)(?:[,.]\d{1,2})?"
_THOUSANDS = r"tys(?:\.|(?!\w))"
_QUALIFIER = r"(?:brutto|netto|na\s+rękę)"
_AMOUNT_RANGE = (
    rf"(?:(?P<bound>od|do)\s+)?(?P<low>{_AMOUNT})(?:\s*(?P<low_scale>{_THOUSANDS}))?"
    rf"(?:\s*(?:-|–|—|\bdo\b)\s*(?P<high>{_AMOUNT})(?:\s*(?P<high_scale>{_THOUSANDS}))?)?"
)
_PERIOD_SUFFIX = (
    r"(?:\s*/\s*(?:h\b|godz(?:ina)?\b\.?|mies\b\.?|miesiąc\w*\b|miesiac\w*\b|mc\b)"
    r"|\s+(?:na\s+godzinę|na\s+godzine|za\s+godzinę|za\s+godzine|"
    r"godzinę|godzine|miesięcznie|miesiecznie|monthly|hourly))?"
)
_CURRENCY = r"(?:zł|pln)\b"
_SUFFIX = rf"(?:\s+{_QUALIFIER})?{_PERIOD_SUFFIX}(?:\s+{_QUALIFIER})?"
_CURRENCY_SALARY_PATTERNS = (
    re.compile(rf"(?<![\w.,]){_AMOUNT_RANGE}(?:\s+{_QUALIFIER})?\s*{_CURRENCY}{_SUFFIX}", re.I),
    re.compile(rf"\b{_CURRENCY}\s*{_AMOUNT_RANGE}{_SUFFIX}", re.I),
)
_BARE_SALARY = re.compile(rf"{_AMOUNT_RANGE}{_SUFFIX}", re.I)
_PAY_CONTEXT = re.compile(
    rf"\b(?:wynagrodzenie|stawka|zarobki)\s*:?\s*({_AMOUNT_RANGE}{_SUFFIX})(?![\w,.])",
    re.I,
)
_NON_PLN = re.compile(r"\b(?:usd|eur|gbp|uah|czk|sek|nok|chf|dkk)\b|[$€£]", re.I)
_HOURLY = re.compile(r"(?:/\s*(?:h|godz|godzina)\b|\bgodzin(?:ę|e|y|ach)?\b|\bhourly\b)", re.I)
_MONTHLY = re.compile(r"(?:/\s*(?:mies\.?|miesiąc|miesiac|mc)\b|\b(?:miesięcznie|miesiecznie|monthly)\b)", re.I)
_NON_SALARY_CONTEXT = re.compile(
    r"\b(?:wiek|lat\w*|rok\w*|rocznik\w*|zmian\w*|doświadczen\w*|doswiadczen\w*)\b",
    re.I,
)


def normalize_text(value: str) -> str:
    normalized = unicodedata.normalize("NFKC", value).casefold()
    normalized = "".join(
        " " if unicodedata.category(character).startswith("P") else character
        for character in normalized
    )
    return " ".join(normalized.split())


def _plain_text(value: str) -> str:
    soup = BeautifulSoup(value, "html.parser")
    for element in soup(["script", "style", "noscript", "template"]):
        element.decompose()
    return " ".join(soup.get_text(" ", strip=True).split())


def _amount(token: str) -> float:
    number = re.sub(r"\s", "", token)
    number = re.sub(r"\.(?=\d{3}(?:\D|$))", "", number)
    if "," in number:
        number = number.replace(".", "").replace(",", ".")
    elif number.count(".") > 1:
        number = number.replace(".", "")
    return float(number)


def _salary_details(match: re.Match[str], label: str) -> SalaryDetails | None:
    low, high = match.group("low", "high")
    low_scale, high_scale = match.group("low_scale", "high_scale")
    amounts = [_amount(low) * (1000 if low_scale or (high_scale and _amount(low) < 100) else 1)]
    if high:
        amounts.append(_amount(high) * (1000 if high_scale or (low_scale and _amount(high) < 100) else 1))
    if any(amount < 10 or amount > 100_000 for amount in amounts):
        return None
    if len(amounts) == 2 and amounts[0] > amounts[1]:
        amounts.reverse()

    if _HOURLY.search(label):
        period: Literal["hour", "month"] = "hour"
    elif _MONTHLY.search(label):
        period = "month"
    else:
        # In Polish listings, small ranges are usually hourly; larger ones monthly.
        period = "hour" if max(amounts) <= 250 else "month"

    return SalaryDetails(
        minimum=None if (match.group("bound") or "").lower() == "do" and not high else amounts[0],
        maximum=amounts[1] if high else amounts[0] if (match.group("bound") or "").lower() == "do" else None,
        period=period,
        display_label=label.strip(),
    )


def _parse_currency_salary(text: str) -> SalaryDetails | None:
    candidates = sorted(
        (match for pattern in _CURRENCY_SALARY_PATTERNS for match in pattern.finditer(text)),
        key=lambda match: (match.start(), -match.end()),
    )
    for match in candidates:
        salary = _salary_details(match, match.group())
        if salary is not None:
            return salary
    for match in _PAY_CONTEXT.finditer(text):
        if match.group("low_scale") or match.group("high_scale"):
            salary = _salary_details(match, match.group(1))
            if salary is not None:
                return salary
    return None


def _parse_salary(raw_salary: str | None) -> SalaryDetails | None:
    if not raw_salary or not raw_salary.strip() or _NON_PLN.search(raw_salary):
        return None

    currency_salary = _parse_currency_salary(raw_salary)
    if currency_salary is not None:
        return currency_salary

    if _NON_SALARY_CONTEXT.search(raw_salary) and not (_HOURLY.search(raw_salary) or _MONTHLY.search(raw_salary)):
        return None

    match = _BARE_SALARY.fullmatch(raw_salary.strip())
    if not match:
        return None
    if any(1900 <= _amount(token) <= 2100 for token in match.group("low", "high") if token) and not (
        _HOURLY.search(raw_salary) or _MONTHLY.search(raw_salary)
    ):
        return None
    return _salary_details(match, raw_salary)


_REGION = re.compile(
    r"(?:woj\.?\s+)?(?:dolnośląskie|kujawsko[-–]pomorskie|lubelskie|lubuskie|łódzkie|"
    r"małopolskie|mazowieckie|opolskie|podkarpackie|podlaskie|pomorskie|śląskie|"
    r"świętokrzyskie|warmińsko[-–]mazurskie|wielkopolskie|zachodniopomorskie|polska)",
    re.I,
)
_MAJOR_CITY = re.compile(r"kraków|warszawa|wrocław|poznań|gdańsk|łódź|katowice|lublin", re.I)
_DISTRICT = re.compile(
    r"(?:dzielnica\s+)?(?:stare miasto|śródmieście|mokotów|wola|ochota|ursynów|praga"
    r"(?:-północ|-południe)?|nowa huta|podgórze|krzyki|fabryczna|psie pole)",
    re.I,
)


def normalize_city(city: str) -> str:
    parts = [part.strip() for part in city.split(",")]
    if len(parts) > 1 and all(part and _REGION.fullmatch(part) for part in parts[1:]):
        return parts[0]
    if len(parts) == 2 and _MAJOR_CITY.fullmatch(parts[0]) and _DISTRICT.fullmatch(parts[1]):
        return parts[0]
    if len(parts) == 2 and _DISTRICT.fullmatch(parts[0]) and _MAJOR_CITY.fullmatch(parts[1]):
        return parts[1]
    if re.fullmatch(r"(?:praca\s+)?(?:zdaln[aeo]|remote)", city, re.I):
        return "Praca zdalna"
    return city


def listing_identity(title: str, company: str, city: str) -> str:
    title = re.sub(r"\s*[\[(]?\b(?:k\s*/\s*m|m\s*/\s*k)\b[\])]?\s*$", "", title, flags=re.I)
    title = re.sub(r"(?<=\w)\s*/\s*(?:ka|a)\b", "", title, flags=re.I)
    title = re.sub(
        r"\b(kelner|kierowc|pracownik|magazynier|kasjer|recepcjonist)(?:ka|a)\b",
        lambda match: match[1] + ("a" if match[1].casefold() in {"kierowc", "recepcjonist"} else ""),
        title,
        flags=re.I,
    )
    return "\x1f".join(normalize_text(value) for value in (title, company, normalize_city(city)))


def _matches(text: str, rules: tuple[str, ...]) -> bool:
    return any(re.search(rule, text, re.IGNORECASE) is not None for rule in rules)


def clean_job(job: RawJob) -> CleanJob:
    title = _plain_text(job.title)
    company = _plain_text(job.company)
    city = _plain_text(job.city)
    description = _plain_text(html.unescape(job.description)) if re.search(
        r"&lt;/?[a-z]", job.description, re.I
    ) else _plain_text(job.description)
    classification_text = normalize_text(" ".join((title, description)))

    identity = "\x1f".join(normalize_text(value) for value in (title, company, city))
    job_hash = hashlib.sha256(identity.encode("utf-8")).hexdigest()[:16]
    summary = description[:260].rsplit(" ", 1)[0] if len(description) > 260 else description
    if summary and len(summary) < len(description):
        summary += "…"

    industries = [
        industry for industry, rules in INDUSTRY_RULES.items() if _matches(classification_text, rules)
    ]
    salary = (
        _parse_salary(_plain_text(job.salary_raw) if job.salary_raw else None)
        or _parse_currency_salary(title)
        or _parse_currency_salary(description)
    )
    tags = [tag for tag, rules in TAG_RULES.items() if _matches(classification_text, rules)]
    if salary is None:
        tags.append("brak_widelek")

    return CleanJob(
        hash=job_hash,
        title=title,
        company=company,
        city=normalize_city(city),
        url=job.url.strip(),
        description=description,
        summary=summary,
        source=job.source,
        industries=industries,
        tags=tags,
        salary=salary,
        provider_id=job.provider_id,
        source_updated_at=job.source_updated_at,
        employment_type=job.employment_type,
    )
