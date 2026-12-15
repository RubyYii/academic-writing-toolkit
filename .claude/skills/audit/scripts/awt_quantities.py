"""Small, explicit checks for edited proportions and measurements. No inferred cohort joins."""
from decimal import Decimal, ROUND_HALF_UP, localcontext
import re

D = r"\d{1,14}(?:\.\d{1,9})?"
COUNT = r"\d{1,14}"
SUBSETS = (
    re.compile(rf"(?<![\d.−+-])(?P<total>{COUNT})\s*(?P<unit>人|例|项|份|个站点|个样本|条记录)"
               rf"(?:之)?中(?:的|有|共有|仅有|仅)?\s*(?P<part>{COUNT})\s*(?P=unit)(?!次|时|工|日|年|月|民币)"),
    re.compile(rf"(?<![\d.−+-])(?P<part>{COUNT})\s+(?:out of|of)\s+(?P<total>{COUNT})"
               r"\s+(?:patients|participants|subjects|records|respondents|samples|sites)\b", re.I),
)
UNITS = {
    "ms": ("time", "0.001"), "毫秒": ("time", "0.001"),
    "s": ("time", "1"), "秒": ("time", "1"), "min": ("time", "60"),
    "分钟": ("time", "60"), "h": ("time", "3600"), "小时": ("time", "3600"),
    "mm": ("length", "0.001"), "cm": ("length", "0.01"), "m": ("length", "1"),
    "mg": ("mass", "0.001"), "g": ("mass", "1"), "kg": ("mass", "1000"),
    "%": ("percentage", "1"), "个百分点": ("points", "1"), "pp": ("points", "1"),
}
MEASURE = re.compile(rf"([+−-]?{D})\s*(" + "|".join(map(re.escape, UNITS)) + ")")
FRACTION = re.compile(rf"({COUNT})\s*/\s*({COUNT})")
PERCENT = re.compile(rf"({D})\s*%")
BOUND = re.compile(r"[0-9A-Za-z.＋−+-]")


def occurs(token, text):
    """Check the locator without matching a positive suffix inside a signed or longer number."""
    for match in re.finditer(re.escape(token), text):
        left, right = match.span()
        if left and BOUND.fullmatch(text[left-1]):
            continue
        if right < len(text) and re.match(r"[0-9A-Za-z]|\.\d", text[right:]):
            continue
        return True
    return False


def fraction(token):
    match = FRACTION.fullmatch(token)
    if match:
        return tuple(map(int, match.groups()))
    for pattern in SUBSETS:
        match = pattern.fullmatch(token)
        if match:
            return int(match["part"]), int(match["total"])
    return None


def quantity(token):
    match = MEASURE.fullmatch(token)
    if match:
        name, multiplier = UNITS[match[2]]
        return name, Decimal(match[1].replace("−", "-")) * Decimal(multiplier)
    return None


def compare(source, final):
    """Only compare explicit single fragments selected by the editor, in the same scope."""
    pair = fraction(source)
    if pair is not None:
        n, total = pair
        if not 0 <= n <= total or total <= 0:
            return "invalid-source-subset"
        other = fraction(final)
        if other:
            return None if other == pair else "subset-changed"
        pc = PERCENT.fullmatch(final)
        if pc:
            recorded = Decimal(pc[1])
            with localcontext() as ctx:
                ctx.prec = 50
                value = (Decimal(n) * 100 / total).quantize(recorded, rounding=ROUND_HALF_UP)
            return None if recorded == value else "percentage-mismatch"
        return "unsupported-comparison"
    a, b = quantity(source), quantity(final)
    if not a or not b:
        return "unsupported-comparison"
    if a[0] != b[0]:
        return "dimension-changed"
    return None if a == b else "measurement-changed"


def subset_issues(text):
    for pattern in SUBSETS:
        for m in pattern.finditer(text):
            if re.search(r"\d,$", text[:m.start()]):
                continue
            if int(m["total"]) == 0 or int(m["part"]) > int(m["total"]):
                yield "impossible-subset", m.group()


def percentage_conflict(claim, final):
    """A prompt only, restricted to single exact, non-comparative percentage assertions."""
    skip = r"超过|低于|高于|不少|不足|以上|以下|不[为足等到]|约|近|至少|至多|上限|下限|或|[<>≤≥≈～~±–—]|[a-zA-Z]"
    if re.search(skip, claim) or not re.search(r"(?:比例|率|占比)(?:恰好|恰|正好)?(?:是|为|等于)", claim):
        return False
    # The proposed sentence may legitimately report several subgroups or a range.
    def percentages(s):
        return [Decimal(v) for v in re.findall(rf"(?<![\d.−+-])({D})\s*%", s)]
    a, b = percentages(claim), percentages(final)
    return len(a) == len(b) == 1 and a[0] != b[0]
