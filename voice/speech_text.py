"""Verbalize measurements for speech without changing the visible transcript."""

import re

_ONES = ("zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine",
         "ten", "eleven", "twelve", "thirteen", "fourteen", "fifteen", "sixteen",
         "seventeen", "eighteen", "nineteen")
_TENS = ("", "", "twenty", "thirty", "forty", "fifty", "sixty", "seventy", "eighty", "ninety")
_SCALES = ("", "thousand", "million", "billion", "trillion")
_UNITS = {
    "°c": ("degree Celsius", "degrees Celsius"),
    "℃": ("degree Celsius", "degrees Celsius"),
    "°f": ("degree Fahrenheit", "degrees Fahrenheit"),
    "℉": ("degree Fahrenheit", "degrees Fahrenheit"),
    "%": ("percent", "percent"),
    "km/h": ("kilometer per hour", "kilometers per hour"),
    "kph": ("kilometer per hour", "kilometers per hour"),
    "kmph": ("kilometer per hour", "kilometers per hour"),
    "mph": ("mile per hour", "miles per hour"),
    "m/s": ("meter per second", "meters per second"),
    "km": ("kilometer", "kilometers"),
    "mm": ("millimeter", "millimeters"),
    "cm": ("centimeter", "centimeters"),
    "kg": ("kilogram", "kilograms"),
}
_NUMBER = r"[+\-−]?(?:[0-9]{1,3}(?:,[0-9]{3})+|[0-9]+)(?:\.[0-9]+)?"
_QUANTITY = re.compile(
    rf"(?<![\w.,/+\-−])(?:(?P<amount>{_NUMBER})[ \t]*(?P<unit>°[ \t]*[CF]|[℃℉%]|"
    r"km[ \t]*/[ \t]*h|m[ \t]*/[ \t]*s|kmph|kph|mph|km|mm|cm|kg)"
    r"|(?P<decimal>[+\-−]?[0-9]+\.[0-9]+))(?![\w+\-−]|[./,][0-9])",
    re.IGNORECASE,
)


def _cardinal(digits: str) -> str:
    digits = digits.lstrip("0") or "0"
    if len(digits) > 3 * len(_SCALES):
        return " ".join(_ONES[int(digit)] for digit in digits)

    parts = []
    for scale, end in enumerate(range(len(digits), 0, -3)):
        group = int(digits[max(0, end - 3):end])
        if not group:
            continue
        hundreds, rest = divmod(group, 100)
        words = [_ONES[hundreds], "hundred"] if hundreds else []
        if rest >= 20:
            tens, ones = divmod(rest, 10)
            words.append(f"{_TENS[tens]}-{_ONES[ones]}" if ones else _TENS[tens])
        elif rest:
            words.append(_ONES[rest])
        if scale:
            words.append(_SCALES[scale])
        parts.append(" ".join(words))
    return " ".join(reversed(parts)) or "zero"


def _speak_quantity(match: re.Match) -> str:
    number = (match["amount"] or match["decimal"]).replace(",", "")
    sign = {"+": "plus ", "-": "minus ", "−": "minus "}.get(number[0], "")
    whole, _, fraction = number.lstrip("+-−").partition(".")
    spoken = sign + _cardinal(whole)
    if fraction:
        spoken += " point " + " ".join(_ONES[int(digit)] for digit in fraction)
    if match["unit"]:
        unit = "".join(match["unit"].lower().split())
        singular = whole.lstrip("0") == "1" and not fraction.strip("0")
        spoken += " " + _UNITS[unit][not singular]
    return spoken


def verbalize_quantities(text: str) -> str:
    return _QUANTITY.sub(_speak_quantity, text)
