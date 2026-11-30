"""Label normalisation and local-name generation."""
import re
import unicodedata

_ELISION = re.compile(r"\b(?:l|d|n|s|c|j|m|t|qu)['’]", re.IGNORECASE)


def _ascii(text: str) -> str:
    """No accents; camelCase words separated."""
    text = unicodedata.normalize("NFKD", text.replace("œ", "oe").replace("Œ", "OE"))
    text = "".join(c for c in text if not unicodedata.combining(c))
    return re.sub(r"(?<=[a-z])(?=[A-Z])", " ", text)


def fold(text: str) -> str:
    """Comparison key: no accents, case, punctuation or French elisions."""
    return re.sub(r"[^a-z0-9]+", " ", _ascii(_ELISION.sub(" ", text)).casefold()).strip()


_JOIN = re.compile(r"\s+(?:et|and|ou|or|&)\s+|\s*/\s*", re.IGNORECASE)


def split_label(label: str) -> tuple[str, list[str]]:
    """`Document et rapport` -> (`Document`, [`rapport`]): one concept per label, the rest as aliases."""
    parts = [p.strip() for p in _JOIN.split(label) if p and p.strip()]
    return (parts[0], parts[1:]) if len(parts) > 1 else (label.strip(), [])


def local_name(label: str) -> str:
    """`Contrat d'adhésion` -> `CONTRAT_D_ADHESION` (a valid XML/Cypher name)."""
    name = re.sub(r"[^A-Za-z0-9]+", "_", _ascii(label)).strip("_").upper()
    return f"N_{name}" if not name or name[0].isdigit() else name


def slugify(title: str) -> str:
    """`Santé collective` -> `sante_collective`: a valid project name, or "" if nothing is left."""
    return re.sub(r"[^a-z0-9-]+", "_", _ascii(title).lower()).strip("_-")[:64].rstrip("_-")
