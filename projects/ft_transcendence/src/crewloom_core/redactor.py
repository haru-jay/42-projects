"""Generate model-safe copies. Reports contain rule counts and no original values."""
from collections import Counter
import json
import math
import re

from crewloom_core.contracts.shared_schemas import ErrorCode


MASK = "[REDACTED]"
RULE_VERSION = "phase-d-2"
SECRET_FIELD = re.compile(
    r"(?:^|[_.-])(?:api[_-]?key|access[_-]?(?:key(?:[_-]?id)?|token)|refresh[_-]?token|"
    r"auth[_-]?token|client[_-]?secret|password|passwd|pwd|private[_-]?key|secret(?:[_-]?key)?|"
    r"token|authorization|cookie)\Z", re.I,
)
ASSIGNMENT = re.compile(
    r"""(?<![\w.-])(?P<quote>["']?)(?P<key>[a-zA-Z_][a-zA-Z0-9_.-]*+)(?P=quote)[ \t]*+[:=][ \t]*+"""
)
QUOTED = re.compile(r'''"(?:\\[\s\S]|[^"\\]++)*+"|'(?:\\[\s\S]|''|[^'\\]++)*+' ''', re.VERBOSE)
AUTH = re.compile(r"""(?i)\b(bearer|basic)[ \t]+[^\s,<>"']++""")
USERINFO = re.compile(r"""(?i)(?<![\w.+-])((?:[a-z][a-z0-9+.-]{0,31}:)?//)(?:[^\s/@?#<>"']*+@)++""")
KNOWN = re.compile(
    r"(?<!\w)(?:gh[pousr]_[a-zA-Z0-9_]{8,}|github_pat_[\w]{12,}|glpat-[\w-]{12,}|"
    r"sk-[a-zA-Z0-9_-]{12,}|(?:AKIA|ASIA)[A-Z0-9]{16}|xox[baprs]-[\w-]{8,})(?!\w)"
    r"|(?<![\w-])eyJ[\w-]++\.[\w-]++\.[\w-]++"
)
OPAQUE = re.compile(r"(?<![a-zA-Z0-9_+/-])[a-zA-Z0-9_+/-]{32,}+={0,2}+")
IDENTITY = re.compile(r"(?:[a-fA-F0-9]{40}|[a-fA-F0-9]{64}|[a-fA-F0-9]{8}(?:-[a-fA-F0-9]{4}){3}-[a-fA-F0-9]{12})\Z")
UNSAFE = re.compile(r"[\x00\ud800-\udfff]|-----BEGIN [A-Z0-9 ]*PRIVATE KEY(?: BLOCK)?-----|^PuTTY-User-Key-File-\d+:", re.I | re.M)
ESCAPED_CHAR = re.compile(r"\\(?:x[0-9a-fA-F]{2}|u[0-9a-fA-F]{4}|U[0-9a-fA-F]{8})")
QUOTED_KEY_END = re.compile(r'''["'][ \t]*:''')
ESCAPED_KEY = re.compile(r'\\"([\w.-]++)\\"[ \t]*:')
JSON_START = re.compile(r'^\s*+(?:\{\s*+["}]|\[\s*+(?:[\[\]{"\d-]|true|false|null))')


def _review():
    from crewloom_core.api.access import DomainError

    return DomainError(403, ErrorCode.SECRET_REVIEW_REQUIRED, "Content requires secret review")


def _line_end(text, start):
    end = text.find("\n", start)
    return len(text) if end == -1 else end


def _secret_end(text, match):
    """Consume a quoted/env scalar or YAML value including its indented continuation."""
    start = match.end()
    end = _line_end(text, start)
    if text[start:start + 1] in ('"', "'"):
        quoted = QUOTED.match(text, start)
        if not quoted:
            raise _review()
        end = _line_end(text, quoted.end())
    first_value = text[start:end].rstrip()
    if first_value != MASK:
        if first_value.endswith("\\") or text[start:start + 1] in ("&", "*", "!", "{", "["):
            raise _review()
    line_start = text.rfind("\n", 0, match.start()) + 1
    indent = len(re.match(r"[ \t]*", text[line_start:match.start()])[0])
    next_line = end + 1
    while next_line < len(text):
        next_end = _line_end(text, next_line)
        line = text[next_line:next_end]
        stripped = line.lstrip(" \t")
        if stripped.strip() and len(line) - len(stripped) <= indent:
            # YAML also permits an indentless sequence under a mapping key.
            if not text[start:end].strip() and stripped.startswith("-"):
                raise _review()
            break
        end = next_end
        next_line = end + 1
    return end


def _assignments(text, counts):
    pieces = []
    last = cursor = 0
    while match := ASSIGNMENT.search(text, cursor):
        cursor = match.end()
        if SECRET_FIELD.search(match["key"]):
            cursor = _secret_end(text, match)
            if text[match.end():cursor] == MASK:
                continue
            pieces.extend((text[last:match.end()], MASK))
            counts["secret_field"] += 1
            last = cursor
    if not pieces:
        return text
    pieces.append(text[last:])
    return "".join(pieces)


def _unique_object(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise _review()
    return obj


def _scan_text(value, counts, depth):
    if depth > 64 or UNSAFE.search(value):
        raise _review()
    if JSON_START.match(value):
        # Bound the extra object graph produced by the JSON decoder.
        if len(value) > 4 * 1024 * 1024:
            raise _review()
        try:
            document = json.loads(value, object_pairs_hook=_unique_object)
        except json.JSONDecodeError:
            pass  # Markdown, YAML and source files may also start with brackets.
        except (RecursionError, ValueError):
            raise _review() from None
        else:
            before = counts.total()
            safe = _walk(document, counts, depth + 1)
            return json.dumps(safe, ensure_ascii=False) if counts.total() != before else value
    if "\\" in value:
        if ESCAPED_CHAR.search(value) and QUOTED_KEY_END.search(value):
            raise _review()
        if any(SECRET_FIELD.search(m[1]) for m in ESCAPED_KEY.finditer(value)):
            raise _review()

    def mask(match, category, prefix="", suffix=""):
        result = prefix + MASK + suffix
        if result != match[0]:
            counts[category] += 1
        return result

    value = _assignments(value, counts)
    value = USERINFO.sub(lambda m: mask(m, "url_credentials", m[1], "@"), value)
    value = AUTH.sub(lambda m: mask(m, "authorization", m[1] + " "), value)
    value = KNOWN.sub(lambda m: mask(m, "credential"), value)

    def opaque(match):
        token = match[0]
        if IDENTITY.fullmatch(token):
            return token
        frequencies = Counter(token)
        entropy = -sum((n / len(token)) * math.log2(n / len(token)) for n in frequencies.values())
        return mask(match, "high_entropy") if entropy >= 4.4 else token

    return OPAQUE.sub(opaque, value)


def _walk(value, counts, depth):
    if depth > 64:
        raise _review()
    if isinstance(value, dict):
        result = {}
        for key, item in value.items():
            safe_key = _scan_text(key, counts, depth + 1)
            if safe_key in result:
                raise _review()
            safe = _walk(item, counts, depth + 1)
            if SECRET_FIELD.search(key) and item != MASK:
                counts["secret_field"] += 1
                safe = MASK
            result[safe_key] = safe
        return result
    if isinstance(value, list):
        return [_walk(item, counts, depth + 1) for item in value]
    return _scan_text(value, counts, depth) if isinstance(value, str) else value


def scan_text(value: str):
    counts = Counter()
    return _scan_text(value, counts, 0), counts


def redact_text(value: str) -> str:
    return scan_text(value)[0]


def redact_json(value):
    return _walk(value, Counter(), 0)
