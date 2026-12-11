import math


def parse_finite_number(value, label="Valore", minimum=None, maximum=None):
    """Parse localized numbers and reject NaN, infinity and out-of-range values."""
    try:
        normalized = str(value if value is not None else "0").strip().replace(",", ".")
        if not normalized:
            normalized = "0"
        number = float(normalized)
    except (ValueError, TypeError, AttributeError):
        raise ValueError(f"{label}: inserisci un valore numerico valido.")
    if not math.isfinite(number):
        raise ValueError(f"{label}: il valore deve essere un numero finito.")
    if minimum is not None and number < minimum:
        raise ValueError(f"{label}: il valore minimo consentito è {minimum:g}.")
    if maximum is not None and number > maximum:
        raise ValueError(f"{label}: il valore massimo consentito è {maximum:g}.")
    return round(number, 2)
