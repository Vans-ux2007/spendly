#!/usr/bin/env python3
"""PreToolUse hook: stop Claude from deleting (or wiping) spendly.db.

Registered in .claude/settings.json. Reads the tool call as JSON on stdin.

Matching the text "rm spendly.db" is easy to get around, so this parses the
shell command and works out which paths it would touch. It follows quotes,
globs, braces, variables, `cd`, subshells, wrappers (sudo, xargs, ...),
`bash -c`, heredocs and script files.

    deny   the command would remove, move or overwrite spendly.db
    ask    it deletes something that can't be worked out from the text
    (none) anything else: normal permission rules apply
"""

import itertools
import json
import os
import re
import sys

DB_NAME = "spendly.db"
ROOTS = {os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))}
if os.environ.get("CLAUDE_PROJECT_DIR"):
    ROOTS.add(os.path.abspath(os.environ["CLAUDE_PROJECT_DIR"]))
DB_PATHS = {os.path.join(r, DB_NAME) for r in ROOTS}
DB_PATHS |= {os.path.realpath(p) for p in DB_PATHS}

SURE, MAYBE = 2, 1

# Private characters used inside parsed words.
UNKNOWN = "\ue000"  # text only known at run time, e.g. $(...)
QUOTED = {"*": "\ue001", "?": "\ue002", "[": "\ue003", "{": "\ue004", "~": "\ue005"}
UNQUOTE = {ord(v): k for k, v in QUOTED.items()}

REMOVERS = {
    "rm",
    "unlink",
    "shred",
    "srm",
    "wipe",
    "truncate",
    "trash",
    "trash-put",
    "gvfs-trash",
    "rip",
    "del",
    "erase",
}
COPIERS = {"cp", "mv", "install", "ln", "rsync", "gcp", "gmv", "ditto"}
SHELLS = {"sh", "bash", "zsh", "dash", "ksh", "fish", "ash", "at", "batch"}
INTERPRETERS = re.compile(
    r"^(python[\d.]*|pypy3?|ipython3?|node|nodejs|deno|bun|perl|ruby|php|lua|"
    r"tclsh|Rscript|osascript|[gmn]?awk|sqlite3|vim?|nvim|ex|ed|emacs|uv|pwsh)$"
)
WRAPPERS = {
    "sudo",
    "doas",
    "env",
    "command",
    "builtin",
    "exec",
    "nohup",
    "nice",
    "ionice",
    "time",
    "timeout",
    "stdbuf",
    "setsid",
    "xargs",
    "parallel",
    "watch",
    "strace",
    "flock",
    "busybox",
    "toybox",
    "su",
    "script",
    "unshare",
    "chroot",
    "caffeinate",
}
KEYWORDS = {
    "then",
    "do",
    "else",
    "elif",
    "if",
    "while",
    "until",
    "!",
    "{",
    "}",
    "fi",
    "done",
    "esac",
    "coproc",
    "function",
}

# Ways program code deletes or overwrites files, or shells out to do so.
HARD_DELETE = re.compile(
    r"\.remove\(|(?<![\w.])remove\(|unlink|rmtree|rmSync|rmdirSync|fs\.rm|"
    r"removedirs|FileUtils|File\.delete|Remove-Item|\brm\s",
    re.I,
)
SOFT_DELETE = re.compile(
    r"os\.(rename|replace|system|exec\w*|popen|truncate)|\.rename\(|renameSync|"
    r"shutil\.(move|copy)|copyfile|truncate|subprocess|child_process|\bsystem\(|"
    r"\.(shell|system)\b|\.open\s+--new|write_text|write_bytes|writeFile|"
    r"open\([^)]*['\"][wx]b?\+?b?['\"]|\bmv\s",
    re.I,
)
DB_IN_CODE = re.compile(r"spendly|\.db\b|DB_PATH", re.I)
DB_IN_FILE = re.compile(r"spendly\.db|DB_PATH", re.I)


def plain(word):
    """Undo the quoting marks, giving the literal text."""
    return word.translate(UNQUOTE)


def base(word):
    return os.path.basename(plain(word))


def expand_braces(word):
    """a{b,c} -> ab, ac (nested braces too)."""
    m = re.search(r"\{([^{}]*)\}", word)
    if not m or ("," not in m[1] and ".." not in m[1]):
        return [word]
    options = m[1].split(",") if "," in m[1] else [UNKNOWN]
    return [
        w
        for o in options[:50]
        for w in expand_braces(word[: m.start()] + o + word[m.end() :])
    ][:200]


def to_regex(pattern):
    """Turn a shell glob (with our private marks) into a compiled regex."""
    out, i = "", 0
    while i < len(pattern):
        c = pattern[i]
        if c == UNKNOWN or pattern.startswith("**", i):
            out += ".*"
            i += c != UNKNOWN
        elif c == "*":
            out += "[^/]*"
        elif c == "?":
            out += "[^/]"
        elif c == "[" and (end := pattern.find("]", i + 2)) > 0:
            body = plain(pattern[i + 1 : end])
            # [[:alpha:]] style classes: accept any character
            if "[:" in body:
                out += "[^/]"
                end = pattern.find("]", end + 1) if pattern[end - 1] == ":" else end
                end = end if end > 0 else len(pattern)
            else:
                negate = body[0] in "!^"
                body = body[negate:].replace("\\", "\\\\").replace("[", "\\[")
                out += "[" + "^" * negate + body + "]"
            i = end
        else:
            out += re.escape(plain(c))
        i += 1
    try:
        return re.compile(out, re.I)
    except re.error:
        return re.compile(".*")


HEREDOC = re.compile(r"(?<!<)<<-?(?!<)[ \t]*(['\"\\\\]?)([\w.-]+)['\"]?")


def closing_paren(s, i):
    """Index of the ')' matching a '(' just before position i."""
    depth, quote = 1, ""
    while i < len(s):
        c = s[i]
        if c == "\\" and quote != "'":
            i += 1
        elif quote:
            quote = "" if c == quote else quote
        elif c in "'\"":
            quote = c
        elif m := HEREDOC.match(s, i):
            body = s.find("\n", m.end()) + 1
            end = re.compile(r"^[ \t]*%s[ \t]*$" % re.escape(m[2]), re.M)
            stop = end.search(s, body) if body else None
            if stop:  # text in a heredoc body isn't shell syntax
                i = stop.end()
                continue
        elif c in "()":
            depth += 1 if c == "(" else -1
            if not depth:
                return i
        i += 1
    raise ValueError("unbalanced parentheses")


class Segment:
    """One simple command: its words, redirects and heredoc text."""

    def __init__(self):
        self.words, self.redirects, self.stdin = [], [], ""


class Checker:
    def __init__(self, cwd):
        self.cwds = [cwd]  # directories the command may be running in
        self.vars = {}  # shell variable -> possible values
        self.aliases = {}
        self.level = 0
        self.depth = 0
        self.raw = ""

    def flag(self, level):
        self.level = max(self.level, level or 0)

    # ---- path matching ----------------------------------------------------

    def match(self, word, recursive=False, writes=False):
        """Could this argument name the database (or, if recursive, a parent)?"""
        targets = set(DB_PATHS)
        if recursive:
            for path in DB_PATHS:
                while path != "/":
                    path = os.path.dirname(path)
                    targets.add(path)
        best = 0
        for w, cwd in itertools.product(expand_braces(word), self.cwds):
            if not w:
                continue
            if w == "~" or w.startswith("~/"):
                w = os.path.expanduser("~") + w[1:]
            full = w if w[0] in "/" + UNKNOWN else cwd + "/" + w
            full = os.path.normpath(full)
            full = "/" + full.lstrip("/") if full[0] == "/" else full
            options = {full}
            head, tail = os.path.split(full)
            if not set(head) & set("*?[" + UNKNOWN):
                options.add(os.path.join(os.path.realpath(plain(head)), tail))
                if writes:  # writing through a symlink hits the real file
                    options.add(os.path.realpath(plain(full)))
            for option in options:
                if any(to_regex(option).fullmatch(t) for t in targets):
                    known = UNKNOWN not in option or plain(option).endswith(DB_NAME)
                    best = max(best, SURE if known else MAYBE)
        return best

    def match_any(self, words, **kw):
        return max([self.match(w, **kw) for w in words], default=0)

    def overwrite(self, word):
        """Flag only when we are certain: `> $log` is far too common to ask."""
        if self.match(word, writes=True) == SURE:
            self.flag(SURE)

    # ---- shell parsing ----------------------------------------------------

    def shell(self, text):
        """Parse shell source, checking each pipeline as it completes."""
        if self.depth > 8:
            return self.flag(MAYBE)
        self.depth += 1
        try:
            self._shell(text.replace("\\\n", ""))
        finally:
            self.depth -= 1

    def _shell(self, s):
        i = 0
        seg, pipeline, scopes = Segment(), [], []
        alts, quoted, redirect = None, False, None  # the word being built

        def add(options):
            nonlocal alts
            alts = [a + o for a in (alts or [""]) for o in options][:200]

        def end_word():
            nonlocal alts, redirect
            if alts is not None:
                if redirect == "<<<":
                    seg.stdin += "\n".join(map(plain, alts)) + "\n"
                elif redirect:
                    seg.redirects += [(redirect, a) for a in alts]
                else:
                    seg.words += alts
                redirect = None
            alts = None

        def end_command(op):
            nonlocal seg, pipeline
            end_word()
            pipeline.append(seg)
            seg = Segment()
            if op != "|":
                done, pipeline = pipeline, []
                self.pipeline(done, op)

        while i < len(s):
            c = s[i]
            if c == "\\" and i + 1 < len(s):
                nxt = s[i + 1]
                if quoted and nxt not in '$`"\\':
                    add(["\\"])
                    i += 1
                else:
                    add([QUOTED.get(nxt, nxt)])
                    i += 2
            elif c == '"':
                quoted = not quoted
                add([""])
                i += 1
            elif c == "$" and s.startswith("$'", i) and not quoted:
                m = re.compile(r"\$'((?:\\.|[^'\\])*)'", re.S).match(s, i)
                if not m:
                    raise ValueError("unbalanced quote")
                try:
                    text = m[1].encode("latin-1", "replace").decode("unicode_escape")
                except UnicodeDecodeError:
                    text = UNKNOWN
                add(["".join(QUOTED.get(x, x) for x in text)])
                i = m.end()
            elif c == "$" or c == "`":
                options, i = self.expand(s, i)
                if not quoted:  # unquoted values are split on spaces
                    options = [p for o in options for p in (o.split() or [""])]
                add(options)
            elif quoted:
                add([QUOTED.get(c, c)])
                i += 1
            elif c == "'":
                end = s.index("'", i + 1)
                add(["".join(QUOTED.get(x, x) for x in s[i + 1 : end])])
                i = end + 1
            elif c in " \t\r":
                end_word()
                i += 1
            elif c == "#" and alts is None:
                end = s.find("\n", i)
                i = end if end >= 0 else len(s)
            elif c in "<>" and s.startswith("(", i + 1):
                end = closing_paren(s, i + 2)
                self.subshell(s[i + 2 : end])
                add([UNKNOWN])
                i = end + 1
            elif c in "<>" or s.startswith("&>", i):
                if alts and all(a.isdigit() for a in alts):
                    alts = None  # a file descriptor, as in 2>
                end_word()
                op = re.compile(r"&>>|&>|<<<|<<-|<<|<>|<&|<|>>|>\||>&|>").match(s, i)[0]
                i += len(op)
                if op in ("<<", "<<-"):
                    m = re.compile(r"[ \t]*(['\"\\]?)([\w.-]+)['\"]?").match(s, i)
                    if not m:
                        continue
                    i = m.end()
                    start = s.find("\n", i) + 1
                    end = re.compile(r"^[ \t]*%s[ \t]*$" % re.escape(m[2]), re.M)
                    stop = end.search(s, start) if start else None
                    if start:
                        seg.stdin += s[start : stop.start() if stop else len(s)]
                        s = s[:start] + (s[stop.end() :].lstrip("\n") if stop else "")
                else:
                    redirect = op
            elif c == "(" and alts and alts[-1][-1:] in ("!", "@", "+", "?", "*"):
                i = closing_paren(s, i + 1) + 1  # extglob such as !(app.py)
                alts = [a[:-1] + "*" for a in alts]
            elif c == "(":
                end_command("(")
                scopes.append(list(self.cwds))
                i += 1
            elif c == ")":
                end_command(")")
                if scopes:
                    self.cwds = scopes.pop()
                i += 1
            elif c in ";&|\n":
                op = re.compile(r"&&|\|\||\|&|;;|[;&|\n]").match(s, i)[0]
                end_command("|" if op == "|&" else op)
                i += len(op)
            else:
                add([c])
                i += 1
        if quoted:
            raise ValueError("unbalanced quote")
        end_command("\n")

    def subshell(self, text):
        saved = list(self.cwds)
        self.shell(text)
        self.cwds = saved

    def expand(self, s, i):
        """Expand $var, ${var}, $(cmd) or `cmd`. Returns (values, next index)."""
        if s[i] == "`" or s.startswith("$(", i):
            if s[i] == "`":
                end = s.index("`", i + 1)
                inner = s[i + 1 : end]
            else:
                end = closing_paren(s, i + 2)
                inner = s[i + 2 : end]
            if inner.startswith("("):
                return [UNKNOWN], end + 1
            self.subshell(inner)
            if inner.strip() == "pwd":
                return list(self.cwds), end + 1
            m = re.fullmatch(r"\s*(?:echo|printf)\s+([^|;&<>$`\\]*)", inner)
            return [re.sub(r"['\"]", "", m[1]).strip() if m else UNKNOWN], end + 1
        m = re.compile(r"\$(?:\{(\w+)\}|(\w+))").match(s, i)
        if m:
            name = m[1] or m[2]
            if name in self.vars:
                return self.vars[name], m.end()
            if name == "PWD":
                return list(self.cwds), m.end()
            if name in os.environ and name != "OLDPWD":
                return [os.environ[name]], m.end()
            return [UNKNOWN], m.end()
        if s.startswith("${", i):
            return [UNKNOWN], s.index("}", i) + 1
        if s[i + 1 : i + 2] and s[i + 1] in "@*#?!-$":
            return [UNKNOWN], i + 2
        return ["$"], i + 1

    # ---- command checks ---------------------------------------------------

    def pipeline(self, segs, op):
        for n, seg in enumerate(segs):
            for kind, target in seg.redirects:
                if kind in (">", ">|", "&>", ">&"):
                    self.overwrite(target)
            words = self.strip_prefix(seg.words)
            if not words:
                continue
            if base(words[0]) in ("cd", "pushd", "popd"):
                if len(segs) == 1 and op != "&":
                    self.change_dir(words, op)
            else:
                self.command(words, seg, segs[:n])

    def strip_prefix(self, words):
        """Drop keywords and record VAR=value, for-loops and aliases."""
        fresh = {}
        while words:
            m = re.match(r"(\w+)\+?=(.*)", words[0], re.S)
            if m:
                fresh.setdefault(m[1], []).append(m[2])
            elif words[0] not in KEYWORDS:
                break
            words = words[1:]
        self.vars.update(fresh)
        if not words:
            return []
        name = plain(words[0])
        if name in ("for", "select") and len(words) > 1:
            self.vars[plain(words[1])] = words[3:] or [UNKNOWN]
            return []
        if name in ("export", "declare", "local", "typeset", "readonly"):
            self.strip_prefix([w for w in words[1:] if "=" in w])
            return []
        if name in ("read", "mapfile", "readarray"):
            self.vars.update({plain(w): [UNKNOWN] for w in words[1:]})
            return []
        if name == "alias":
            for w in words[1:]:
                key, _, value = plain(w).partition("=")
                self.aliases[key] = value.split()
            return []
        if name in self.aliases:
            return self.aliases[name] + words[1:]
        return words

    def change_dir(self, words, op):
        args = [w for w in words[1:] if not w.startswith("-")]
        if base(words[0]) == "popd" or "-" in words[1:]:
            new = [UNKNOWN]
        elif not args:
            new = [os.path.expanduser("~")]
        else:
            new = []
            for a, cwd in itertools.product(args, self.cwds):
                if a == "~" or a.startswith("~/"):
                    a = os.path.expanduser("~") + a[1:]
                if a and set(a) & set("*?[{"):
                    a = UNKNOWN
                path = a if a[:1] in ("/", UNKNOWN) else cwd + "/" + a
                new.append(os.path.normpath(path))
        # `cd missing; rm *` carries on in the old directory.
        if op != "&&" and not all(os.path.isdir(plain(d)) for d in new):
            new += self.cwds
        self.cwds = list(dict.fromkeys(new))[:20]

    def command(self, words, seg, before):
        name = base(words[0])
        args = words[1:]
        operands, flags = self.split_args(args)
        text = " ".join(map(plain, args))

        if UNKNOWN in words[0]:  # $CMD spendly.db, $(which rm) spendly.db
            self.flag(self.match_any(operands, recursive=True) == SURE and SURE)
        elif name in REMOVERS:
            recursive = name not in ("rm", "unlink", "shred", "truncate") or any(
                re.match(r"-\w*[rR]|--rec", f) for f in flags
            )
            self.flag(self.match_any(operands, recursive=recursive))
        elif name == "gio" and "trash" in args:
            self.flag(self.match_any(operands, recursive=True))
        elif name in COPIERS:
            self.copier(name, operands, flags, args)
        elif name in ("tar", "zip", "7z"):
            if re.search(r"--remove-files|--move|(^|\s)-\w*m\b|-sdel", text):
                self.flag(self.match_any(operands, recursive=True))
        elif name == "dd":
            for w in args:
                if w.startswith("of="):
                    self.overwrite(w[3:])
        elif name in ("tee", "sponge"):
            if not any(f in ("-a", "--append") for f in flags):
                for w in operands:
                    self.overwrite(w)
        elif name == "sed":
            if any(re.match(r"-\w*i|--in-place", f) for f in flags):
                for w in operands:
                    self.overwrite(w)
        elif name in ("find", "gfind"):
            self.find(args)
        elif name in ("fd", "fdfind"):
            m = re.search(r"(?:-[xX]|--exec(?:-batch)?)\s+(\S+)", text)
            if m and os.path.basename(m[1]) in REMOVERS | SHELLS | {"mv"}:
                self.flag(MAYBE)
        elif name == "git":
            self.git(args)
        elif name == "eval":
            self.shell(text)
        elif name in SHELLS:
            self.run_shell(args, seg, before)
        elif name in ("source", ".") and args:
            self.script(args[0], args[1:], as_shell=True)
        elif name in WRAPPERS:
            self.wrapper(name, args, seg, before)
        elif INTERPRETERS.match(name):
            self.interpreter(args, operands, seg, before)
        elif "/" in words[0]:
            self.script(words[0], args)
        else:  # curl -o, wget -O, sort -o ...
            for flag, value in zip(args, args[1:]):
                if flag in ("-o", "-O", "--output", "--output-document"):
                    self.overwrite(value)
            for w in args:
                if re.match(r"--output(-document)?=", w):
                    self.overwrite(w.split("=", 1)[1])

    @staticmethod
    def split_args(args):
        operands, flags, only_operands = [], [], False
        for w in args:
            if w == "--" and not only_operands:
                only_operands = True
            elif w.startswith("-") and len(w) > 1 and not only_operands:
                flags.append(plain(w))
            else:
                operands.append(w)
        return operands, flags

    def copier(self, name, operands, flags, args):
        if not operands:
            return
        target = None
        for n, w in enumerate(args):
            if w == "-t" and name != "rsync" and n + 1 < len(args):
                target = args[n + 1]
            elif w.startswith("--target-directory="):
                target = w.split("=", 1)[1]
        sources = operands if target else operands[:-1]
        dest = target or operands[-1]
        if name in ("mv", "gmv") or "--remove-source-files" in flags:
            self.flag(self.match_any(sources, recursive=True))
        if name == "ln" and not any(re.match(r"-\w*f|--force", f) for f in flags):
            return
        self.overwrite(dest)
        for src in sources:
            self.overwrite(dest + "/" + os.path.basename(src.rstrip("/")))
        if name == "rsync" and any(f.startswith("--del") for f in flags):
            self.flag(self.match(dest, recursive=True))

    def find(self, args):
        """find ... -delete / -exec rm: would the database be selected?"""
        roots = list(
            itertools.takewhile(
                lambda w: not w.startswith("-") and w not in ("(", "!"), args
            )
        )
        rest = [plain(w) for w in args[len(roots) :]]
        recursive = False
        if not {"-delete", "-fprint", "-fprintf", "-fls"} & set(rest):
            execs = [
                n
                for n, w in enumerate(rest)
                if w in ("-exec", "-execdir", "-ok", "-okdir")
            ]
            if not execs:
                return
            action = rest[execs[0] + 1 :]
            danger = REMOVERS | {"mv", "dd", "cp", "tee"}
            if not any(
                os.path.basename(t) in danger
                for w in action
                for t in re.split(r"[\s;&|]+", w)
            ):
                code = " ".join(action)
                if not (HARD_DELETE.search(code) or SOFT_DELETE.search(code)):
                    return
            recursive = any(re.match(r"-\w*[rR]|mv$", w) for w in action) or any(
                " " in w for w in action
            )
        self.flag(self.find_selects(roots or ["."], rest, recursive))

    def find_selects(self, roots, tests, recursive):
        level = self.match_any(roots, recursive=True)
        if not level:
            return 0
        if "-type" in tests and not recursive:
            if "f" not in tests[tests.index("-type") + 1]:
                return 0
        # Names find could select: the file, or (with rm -r) a folder above it.
        names = {DB_NAME}
        if recursive:
            for path in DB_PATHS:
                names |= set(path.split("/")[1:])
        wanted, has_positive = False, False
        for n, w in enumerate(tests[:-1]):
            if w not in ("-name", "-iname", "-path", "-ipath", "-wholename"):
                continue
            pattern = tests[n + 1]
            if "name" in w and w != "-wholename":
                hit = any(to_regex(pattern).fullmatch(x) for x in names)
            else:
                tail = to_regex(pattern.replace("*", UNKNOWN).lstrip("."))
                hit = any(
                    tail.fullmatch(p[k:])
                    for p in DB_PATHS
                    for k in range(len(p))
                    if p[k] == "/"
                )
            if n and tests[n - 1] in ("!", "-not"):
                if hit and not recursive and "-o" not in tests:
                    return 0  # the database is explicitly excluded
            else:
                has_positive = True
                wanted = wanted or hit
        return level if wanted or not has_positive else 0

    def git(self, args):
        saved = list(self.cwds)
        while args and args[0].startswith("-"):
            if args[0] in ("-C", "-c", "--git-dir", "--work-tree") and len(args) > 1:
                if args[0] == "-C":
                    self.change_dir(["cd", args[1]], "&&")
                elif "alias." in args[1]:
                    self.code(plain(args[1]))
                args = args[2:]
            else:
                args = args[1:]
        sub = plain(args[0]) if args else ""
        operands, flags = self.split_args(args[1:])
        short = "".join(f[1:] for f in flags if not f.startswith("--"))
        if sub in ("rm", "mv") and "--cached" not in flags:
            self.flag(self.match_any(operands, recursive=True))
        elif sub == "worktree" and operands[:1] == ["remove"]:
            self.flag(self.match_any(operands[1:], recursive=True))
        elif sub == "stash" and ("--all" in flags or "a" in short):
            self.flag(self.match(".", recursive=True) or SURE)
        elif sub == "clean" and "x" in short.lower():
            # spendly.db is gitignored, so only -x / -X can remove it.
            dry_run = "n" in short or "--dry-run" in flags
            keeps = any(
                to_regex(w.split("=", 1)[-1].lstrip("/")).fullmatch(DB_NAME)
                for p, w in zip(args, args[1:] + [""])
                if p in ("-e", "--exclude")
            ) or any(f in ("--exclude=" + DB_NAME, "-e" + DB_NAME) for f in flags)
            if not dry_run and not keeps:
                paths = [
                    w
                    for p, w in zip(args, args[1:])
                    if w in operands and p not in ("-e", "--exclude")
                ]
                self.flag(self.match_any(paths or ["."], recursive=True))
        self.cwds = saved

    def wrapper(self, name, args, seg, before):
        """sudo/env/xargs/... : find and check the command they run."""
        for w in args:
            if " " in w.strip():  # a whole command in one string
                self.shell(plain(w))
        for n, w in enumerate(args):
            b = base(w)
            if re.match(r"\w+=", w):
                continue
            if (
                b in REMOVERS | COPIERS | SHELLS | WRAPPERS
                or b in ("find", "git", "eval", "dd", "tee", "sed", "gio")
                or INTERPRETERS.match(b)
                or UNKNOWN in w
            ):
                inner = args[n:]
                if name == "parallel":
                    inner = [x for x in inner if not x.startswith(":::")]
                if name in ("xargs", "parallel") and (
                    b in REMOVERS | SHELLS | {"mv"} or INTERPRETERS.match(b)
                ):
                    self.piped_args(b, before, has_list=":::" in args)
                return self.command(inner, seg, before)
        if args and "/" in args[0]:
            self.script(args[0], args[1:])

    def piped_args(self, name, before, has_list):
        """`... | xargs rm`: judge the delete by what feeds the pipe."""
        if has_list:
            return
        words = self.strip_prefix(before[0].words) if before else []
        source = base(words[0]) if words else ""
        operands, _ = self.split_args(words[1:])
        if source in ("find", "gfind"):
            roots = list(
                itertools.takewhile(
                    lambda w: not w.startswith("-") and w not in ("(", "!"), words[1:]
                )
            )
            tests = [plain(w) for w in words[1 + len(roots) :]]
            self.flag(self.find_selects(roots or ["."], tests, False))
        elif source in ("ls", "echo", "printf"):
            parts = [p for w in operands for p in w.split()]
            default = ["."] if source == "ls" else []
            self.flag(self.match_any(parts or default, recursive=True))
        elif name in REMOVERS | {"mv"}:
            self.flag(MAYBE)

    def run_shell(self, args, seg, before):
        for n, w in enumerate(args):
            if re.fullmatch(r"-\w*c\w*", w) and n + 1 < len(args):
                return self.shell(plain(args[n + 1]))
        operands, _ = self.split_args(args)
        if seg.stdin:
            return self.shell(seg.stdin)
        for kind, target in seg.redirects:
            if kind == "<":
                return self.script(target, [], as_shell=True)
        if before:
            words = self.strip_prefix(before[0].words)
            source = base(words[0]) if words else ""
            if len(before) == 1 and source in ("echo", "printf"):
                self.shell(" ".join(map(plain, words[1:])).replace("\\n", "\n"))
                # quoted operators: echo 'rm x' is one word, already handled
            elif len(before) == 1 and source == "cat" and before[0].stdin:
                self.shell(before[0].stdin)
            elif len(before) == 1 and source == "cat" and len(words) > 1:
                self.script(words[1], [], as_shell=True)
            else:
                self.flag(MAYBE)  # e.g. base64 -d | sh
        elif operands:
            self.script(operands[0], operands[1:], as_shell=True)

    def interpreter(self, args, operands, seg, before):
        blob = " ".join(map(plain, args)) + "\n" + seg.stdin
        for prev in before:
            blob += "\n" + " ".join(map(plain, prev.words)) + prev.stdin
        self.code(blob)
        if not {"-c", "-e", "-m", "--eval"} & set(args):
            for w in operands[:2]:
                if re.search(r"\.\w+$", w) and not w.endswith(".db"):
                    self.script(w, args)

    def code(self, blob):
        """Non-shell source given inline."""
        deletes = HARD_DELETE.search(blob)
        if (deletes or SOFT_DELETE.search(blob)) and DB_IN_CODE.search(blob):
            self.flag(SURE)
        elif deletes:
            self.flag(MAYBE)

    def script(self, word, args, as_shell=False):
        """Look inside a script file that is about to run."""
        for cwd in self.cwds:
            path = os.path.join(plain(cwd), os.path.expanduser(plain(word)))
            if not os.path.isfile(path):
                continue
            if os.path.samefile(path, __file__) or os.path.getsize(path) > 1_000_000:
                return
            with open(path, "rb") as f:
                data = f.read()
            if b"\0" in data:
                return  # compiled program
            text = data.decode("utf-8", "replace")
            first = text.split("\n", 1)[0]
            if as_shell or path.endswith(".sh") or re.match(r"#!.*\b\w*sh\b", first):
                saved = dict(self.vars)
                for n, a in enumerate(args, 1):
                    self.vars[str(n)] = [a]
                self.subshell(text)
                self.vars = saved
            else:
                blob = text + "\n" + " ".join(map(plain, args))
                if DB_IN_FILE.search(blob) and (
                    HARD_DELETE.search(blob) or SOFT_DELETE.search(blob)
                ):
                    self.flag(SURE)
            return
        # Not there yet: maybe this same command creates it first.
        if HARD_DELETE.search(self.raw) and DB_IN_CODE.search(self.raw):
            self.flag(SURE)


def decide(event):
    tool_input = event.get("tool_input") or {}
    checker = Checker(event.get("cwd") or os.getcwd())
    path = tool_input.get("file_path") or tool_input.get("notebook_path")
    if path:
        return checker.match("".join(QUOTED.get(c, c) for c in path), writes=True)
    command = tool_input.get("command")
    if not isinstance(command, str):
        return 0
    checker.raw = command
    try:
        checker.shell(command)
    except Exception:  # unparseable: fall back to a plain text check
        risky = (
            HARD_DELETE.search(command)
            or SOFT_DELETE.search(command)
            or re.search(r"\b(shred|truncate|find|git\s+clean)\b", command)
        )
        if risky:
            checker.flag(SURE if DB_IN_CODE.search(command) else MAYBE)
    return checker.level


def main():
    level = decide(json.load(sys.stdin))
    if not level:
        return
    if level == SURE:
        decision = "deny"
        reason = (
            f"Blocked: this would delete, move or overwrite {DB_NAME}, which is "
            "protected and is not in git, so it can't be recovered. Do not try "
            "another way to do it. If it really has to go, ask the user to do it "
            "themselves. If you were deleting something else, name those files "
            "explicitly so the command can't match the database."
        )
    else:
        decision = "ask"
        reason = (
            "This deletes files, but which ones can't be worked out from the "
            f"command. Check that it won't remove {DB_NAME} before approving."
        )
    print(
        json.dumps(
            {
                "hookSpecificOutput": {
                    "hookEventName": "PreToolUse",
                    "permissionDecision": decision,
                    "permissionDecisionReason": reason,
                }
            }
        )
    )


if __name__ == "__main__":
    main()
