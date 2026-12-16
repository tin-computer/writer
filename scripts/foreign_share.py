"""Estimate how much of a target is text the author did not write: pasted logs, console
output, env dumps, media pointers and long quotes (usually an agent's words)."""
import re
NOISY = re.compile(r'[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-|\w+\.(?:ts|tsx|js|jsx|mjs|py|go|rs|css):\d+|^\s*\[[\w .:/-]+\]|'
                   r'\d{4}-\d{2}-\d{2}[ T]\d{2}:\d{2}|HTTP/\d|\s@\s\S+\.js|^\s*at \S|^\s*[A-Z][A-Z0-9_]{2,}=|'
                   r'^\s*(?:\w*Error|error|warning|Traceback|INFO|WARN|DEBUG)\b[:\s]|➜|^\S+@\S+ .*[>$#]|'
                   r'media pointer|file-service://|^\s*[{}\[\]]|\{[^}]*\w+: [\'"{\[]|^\s*#\s*Line \d|'
                   r'^\s*\d+:\d+\s+(?:Error|Warning)|^\s*info\s+-|\w+@[\w-]+ ~/|^\s*(?:jq|npm|uv|git|fatal): |'
                   r'No module named|^\s*Command: |\w+ @ \S+:\d+', re.M)
MODEL = re.compile(r'(?i)^\s*(?:gpt-?4v?|chatgpt|claude|o3|gemini)\s+(?:response|says|said|output)\s*:')
QUOTE = re.compile(r'"([^"]{0,6000})"|“([^”]{0,6000})”')


def lines(text):
    # Some pasted dumps arrive as one line with literal \n escapes.
    return re.split(r'\n|\\n', text)


def quotes(text):
    return [next(g for g in m.groups() if g is not None) for m in QUOTE.finditer(text)]


def foreign_share(text):
    words = len(text.split()) or 1
    if MODEL.search(text):
        return 1.0
    noisy = sum(len(line.split()) for line in lines(text) if NOISY.search(line))
    quoted = sum(len(q.split()) for q in quotes(text) if len(q.split()) >= 12)
    return min(1.0, (noisy + quoted) / words)


def foreign_segments(text):
    segs = [line for line in lines(text) if NOISY.search(line)]
    segs += [q for q in quotes(text) if len(q.split()) >= 12]
    return segs


def kept_in(rewrite, segs):
    """Share of the foreign text's distinctive tokens that the paraphrase kept."""
    toks = [t for s in segs for t in re.findall(r'[\w./:-]{4,}', s)]
    if not toks:
        return 1.0
    have = set(re.findall(r'[\w./:-]{4,}', rewrite))
    return sum(t in have for t in toks) / len(toks)
