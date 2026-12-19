"""Parser for .mmd MahanAI plugin (mahmod) files."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path


@dataclass
class MmdAction:
    type: str   # "claude-cmd" | "mahanai-cmd" | "shell-cmd"
    value: str  # the command string to execute


@dataclass
class MmdCommand:
    trigger: str                           # e.g. "/compact"
    actions: list[MmdAction] = field(default_factory=list)


@dataclass
class MmdTheme:
    source: str


@dataclass
class MmdPlugin:
    name: str
    path: str
    version: str = "1.0"
    codename: str = ""
    reg_store: str = ""
    reg_name: str = ""
    default_themes: list[MmdTheme] = field(default_factory=list)
    commands: list[MmdCommand] = field(default_factory=list)

    def command_triggers(self) -> list[str]:
        return [c.trigger for c in self.commands]


def _derive_name(stem: str) -> str:
    """Extract plugin name from filename stem like 'example-mahanai-mahmod'."""
    for prefix in ("example-mahanai-", "mahanai-", "plugin-"):
        if stem.startswith(prefix):
            return stem[len(prefix):]
    return stem


def _extract_parenthesized(text: str, start_idx: int) -> tuple[str, int]:
    """Return the raw content inside balanced parentheses starting at start_idx."""
    if start_idx >= len(text) or text[start_idx] != "(":
        raise ValueError("expected '('")

    depth = 0
    quote = ""
    escaped = False
    start_content = start_idx + 1

    for idx in range(start_idx, len(text)):
        ch = text[idx]
        if quote:
            if escaped:
                escaped = False
            elif ch == "\\":
                escaped = True
            elif ch == quote:
                quote = ""
            continue
        if ch in ('"', "'"):
            quote = ch
            continue
        if ch == "(":
            depth += 1
            continue
        if ch == ")":
            depth -= 1
            if depth == 0:
                return text[start_content:idx], idx + 1
            continue

    raise ValueError("unclosed parenthesized block")


_INTERCEPT_RE = re.compile(
    r'python-intercept\s*\(\s*line\s*=\s*(\d+)\s*,\s*code\s*=\s*"((?:[^"\\]|\\.)*)"\s*\)',
    re.DOTALL,
)
_ESCAPES = {"n": "\n", "t": "\t", "r": "\r", '"': '"', "\\": "\\"}


def _unescape(code: str) -> str:
    return re.sub(r'\\(.)', lambda m: _ESCAPES.get(m.group(1), m.group(0)), code)


def _apply_python_intercepts(body: str, cmd: "MmdCommand", fname: str) -> None:
    """Handle ``python-intercept(line = N, code = "...")``.

    Injects ``code`` immediately before line N (1-based) of the command's
    ``pytknwd`` source, matching that line's indentation. Line numbers past the
    end append. Intercepts are applied in descending line order so every line
    number refers to the original source.
    """
    found = [(int(m.group(1)), _unescape(m.group(2))) for m in _INTERCEPT_RE.finditer(body)]
    if len(re.findall(r'python-intercept\s*\(', body)) != len(found):
        raise ValueError(
            f"{fname!r}: malformed python-intercept in {cmd.trigger!r} — "
            'expected python-intercept(line = N, code = "...")'
        )
    if not found:
        return
    targets = [a for a in cmd.actions if a.type == "tk-window"]
    if not targets:
        raise ValueError(f"{fname!r}: python-intercept in {cmd.trigger!r} needs a pytknwd block to intercept")
    for line_no, code in found:
        if line_no < 1:
            raise ValueError(f"{fname!r}: python-intercept line must be >= 1")
    for action in targets:
        lines = action.value.split("\n")
        for line_no, code in sorted(found, key=lambda f: -f[0]):
            idx = min(line_no - 1, len(lines))
            ref = lines[idx] if idx < len(lines) else ""
            indent = ref[: len(ref) - len(ref.lstrip())]
            lines[idx:idx] = [indent + ln if ln.strip() else ln for ln in code.split("\n")]
        action.value = "\n".join(lines)


def parse_mmd_file(path: str | Path) -> MmdPlugin:
    """Parse a .mmd plugin file and return an MmdPlugin."""
    path = Path(path)
    text = path.read_text(encoding="utf-8")

    plugin = MmdPlugin(name=_derive_name(path.stem), path=str(path))

    def _str_val(pattern: str) -> str:
        m = re.search(pattern, text, re.MULTILINE)
        if not m:
            return ""
        return m.group(1).strip().strip('"').strip("'")

    # plugin.name overrides the filename-derived name
    explicit_name = _str_val(r'^plugin\.name\s*=\s*(.+)$')
    if explicit_name:
        plugin.name = explicit_name

    # Extract version if declared: plugin.version = 1.2.3
    ver_m = re.search(r'^plugin\.version\s*=\s*(.+)$', text, re.MULTILINE)
    if ver_m:
        plugin.version = ver_m.group(1).strip()

    plugin.codename = _str_val(r'^plugin\.codename\s*=\s*(.+)$')
    plugin.reg_store = _str_val(r'^plugin\.reg\.store\s*=\s*(.+)$')
    plugin.reg_name  = _str_val(r'^plugin\.reg\.name\s*=\s*(.+)$')

    theme_pattern = re.compile(r'newdeftheme\s*\(', re.IGNORECASE)
    for theme_match in theme_pattern.finditer(text):
        theme_source, _ = _extract_parenthesized(text, theme_match.end() - 1)
        if theme_source.strip():
            plugin.default_themes.append(MmdTheme(source=theme_source.strip()))

    # Parse: add command("/trigger", ...) { ... }
    # The arg list may contain nested parens like `if fail create(status = 1)`,
    # so we allow one level of inner parens in the args.
    cmd_pattern = re.compile(
        r'add\s+command\s*\(\s*"([^"]+)"(?:[^()]|\([^()]*\))*\)\s*\{([^}]*)\}',
        re.DOTALL,
    )
    for m in cmd_pattern.finditer(text):
        trigger = m.group(1)
        body = m.group(2)
        cmd = MmdCommand(trigger=trigger)

        # pvd(claude-code)[ use-claude-cmd("/cmd") ]
        cc = re.search(
            r'pvd\s*\(\s*claude-code\s*\)\s*\[\s*use-claude-cmd\s*\(\s*"([^"]*)"\s*\)\s*\]',
            body,
        )
        if cc:
            cmd.actions.append(MmdAction(type="claude-cmd", value=cc.group(1)))

        # pvd(mahanai)[ run("/cmd") ]
        mc = re.search(
            r'pvd\s*\(\s*mahanai\s*\)\s*\[\s*run\s*\(\s*"([^"]*)"\s*\)\s*\]',
            body,
        )
        if mc:
            cmd.actions.append(MmdAction(type="mahanai-cmd", value=mc.group(1)))

        # shell("command")
        sc = re.search(r'shell\s*\(\s*"([^"]*)"\s*\)', body)
        if sc:
            cmd.actions.append(MmdAction(type="shell-cmd", value=sc.group(1)))

        tk_pattern = re.compile(r'pytknwd\s*\(', re.IGNORECASE)
        for tk_match in tk_pattern.finditer(body):
            tk_source, _ = _extract_parenthesized(body, tk_match.end() - 1)
            if tk_source.strip():
                cmd.actions.append(MmdAction(type="tk-window", value=tk_source.strip()))

        _apply_python_intercepts(body, cmd, path.name)

        plugin.commands.append(cmd)

    add_cmd_occurrences = len(re.findall(r'\badd\s+command\s*\(', text))
    if add_cmd_occurrences > len(plugin.commands):
        raise ValueError(
            f"{path.name!r}: found {add_cmd_occurrences} 'add command' block(s) "
            f"but only {len(plugin.commands)} parsed successfully — check syntax"
        )

    return plugin
