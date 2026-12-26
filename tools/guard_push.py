"""Claude Code PreToolUse hook: no unreviewed pushes, no pushes to main, no merges (spec 007, FR-722 to FR-725).

Registered in .claude/settings.json for the Bash and PowerShell tools (through tools/guard_push.sh). Reads:
    {"tool_name": "Bash", "tool_input": {"command": "..."}, "cwd": "..."}

- `gh pr merge`, a `gh api` merge call, or a `git push` whose destination is `main`: always blocked (exit 2).
  A person merges (Article VIII).
- Any other `git push`: blocked until the Code Review Agent reviewed HEAD, that is until
  .deliver/reviewed/<HEAD sha>.json holds "allow_push": true (written by tools/mark_reviewed.py).
- `git push --dry-run` or `--help`, other commands, other tools, and input that is not hook JSON: allowed (exit 0).
- FR-727 strict mode: a command that mentions push (or gh and merge) must use plain syntax, which the lexer reads
  exactly; otherwise it is blocked even with a marker. A push whose text names main anywhere counts as main.

The command is tokenized with quoting respected, so quoted text and heredoc bodies (commit messages) are data.
Commands inside `$(...)`, backticks, `bash -c '...'`, `pwsh -Command ...` and `eval` are checked too, and wrappers
such as `env`, `command` and `sudo` are skipped. Standard library only. Developer tooling, not the product.
"""

from __future__ import annotations

import json
import posixpath
import re
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path

ALLOW, BLOCK = 0, 2
MAIN = "main"
SHELL_TOOLS = ("Bash", "PowerShell")
MAX_DEPTH = 5

_ASSIGNMENT = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*=")
# Git global options before the subcommand (FR-722). Any other option makes the command suspect (fail closed).
_GIT_OPTS_WITH_VALUE = {"-c", "-C", "--git-dir", "--work-tree", "--namespace", "--config-env", "--attr-source",
                        "--shallow-file"}
_GIT_GLOBAL_FLAGS = {"-p", "--paginate", "-P", "--no-pager", "--bare", "--no-replace-objects", "--no-lazy-fetch",
                     "--no-optional-locks", "--no-advice", "--literal-pathspecs", "--no-literal-pathspecs", "--glob-pathspecs",
                     "--noglob-pathspecs", "--icase-pathspecs", "--exec-path", "--html-path", "--man-path",
                     "--info-path", "--version", "-v", "--help", "-h"}
_GIT_GLOBAL_ATTACHED = _GIT_OPTS_WITH_VALUE | {"--exec-path", "--list-cmds"}  # `--name=value` forms
_PS_CURLY_QUOTES = str.maketrans({"\u2018": "'", "\u2019": "'", "\u201a": "'", "\u201b": "'",
                                  "\u201c": '"', "\u201d": '"', "\u201e": '"'})
_PS_HERE_STRING = re.compile(r"@(['\"])[ \t]*\r?\n")  # @' or @" then a line break
_PS_VERBATIM_ARG = re.compile(r'(?:[^\s"]+|"[^"]*")+')
_ANSI_C_ESCAPES = {"n": "\n", "t": "\t", "r": "\r", "a": "\a", "b": "\b", "f": "\f", "v": "\v",
                   "e": "\x1b", "E": "\x1b", "\\": "\\", "'": "'", '"': '"', "?": "?"}
_PUSH_OPTS_WITH_VALUE = {"--repo", "--receive-pack", "--exec", "-o", "--push-option", "--recurse-submodules"}
# Every other `git push` option the guard knows; `--no-<flag>` is accepted too. Anything else, including an
# abbreviation git would accept and `--all`/`--mirror`/`--branches`, counts as main (FR-723, fail closed).
_PUSH_FLAGS = {"--delete", "--tags", "--follow-tags", "--signed", "--atomic", "--porcelain", "--prune", "--force",
               "--force-with-lease", "--force-if-includes", "--verify", "--set-upstream", "--thin", "--quiet",
               "--verbose", "--progress", "--ipv4", "--ipv6"}
_PUSH_SHORT_FLAGS = set("46qvfudn")
_REFSPEC_PATTERN_CHARS = "*?[{"
_GH_OPTS_WITH_VALUE = {"-r", "--repo", "--hostname"}
_WRAPPERS = {"command", "exec", "nohup", "time", "sudo", "xargs", "builtin", "nice", "stdbuf", "timeout"}
_WRAPPER_OPTS_WITH_VALUE = {"-u", "-C", "-S", "-n", "-k", "-s", "-g"}
_KEYWORDS = {"{", "}", "!", "if", "then", "do", "else", "elif", "while", "until"}
_POSIX_SHELLS = {"bash", "sh", "zsh", "dash", "ksh"}
_POWERSHELLS = {"pwsh", "powershell"}
_PS_SCRIPT_FLAGS = {"-c", "-command", "-commandwithargs"}
_EVALS = {"eval", "iex", "invoke-expression"}
_POSIX_C_FLAG = re.compile(r"-[a-z]*c[a-z]*")
_FALLBACK_PUSH = re.compile(r"\bgit\b.*\bpush\b", re.IGNORECASE | re.DOTALL)
_FALLBACK_MERGE = re.compile(r"\bgh\b.*\bmerge", re.IGNORECASE | re.DOTALL)
_OPERATORS = ";&|()"
# FR-727 strict mode: a command that mentions push (or gh and merge) may use only plain syntax, which the lexer
# reads exactly. Normalized text drops quotes, backticks, backslashes and `$` so `pu''sh` still reads as push.
_NORMALIZE = str.maketrans("", "", "'\"`\\$\u2018\u2019\u201a\u201b\u201c\u201d\u201e")
_PLAIN = re.compile(r"[A-Za-z0-9 \t\r\n\-_./:=+'\";&|>]*")
_PUSH_WORD = re.compile(r"(?<![\w./-])push(?![\w./-])", re.IGNORECASE | re.ASCII)
_GH_WORD = re.compile(r"(?<![\w./-])gh(?![\w-])", re.IGNORECASE | re.ASCII)
_MAIN_WORD = re.compile(r"(?<![\w-])main(?![\w-])", re.IGNORECASE | re.ASCII)
_FEEDERS = re.compile(r"xargs|GIT_CONFIG|GIT_DIR|GIT_WORK_TREE", re.IGNORECASE)  # feed a push refs, config or repo
_PUSH_PLUMBING = {"send-pack", "http-push"}  # FR-727 (f), plus any remote-* helper
_DASHED_PUSH = re.compile(r"git-(?:http-)?push", re.IGNORECASE)  # git-push in git's libexec folder
_GLOB_CHARS = "*?[{"
_ENCODED_FLAG = "-encodedcommand"  # pwsh -EncodedCommand and its prefixes, such as -e, -enc
# FR-727 (h): in a command that is not plain, these may carry a git word; any other command with one is blocked
_READ_ONLY_COMMANDS = {"echo", "printf", "grep", "egrep", "fgrep", "rg", "ls", "dir", "cat", "type", "head", "tail",
                       "wc", "find", "test", "which", "whereis", "file", "stat", "uniq", "cut",
                       "mkdir", "md", "cd", "select-string", "sls", "get-command", "gcm", "get-childitem", "gci",
                       "get-content", "gc", "get-item", "gi", "test-path", "resolve-path", "write-output",
                       "write-host", "set-location", "sl"}
_RUN_OPTIONS = ("-exec", "-ok", "--pre", "--compress-program")  # make a read-only command run another one
_ITEM_COMMANDS = {"new-item", "ni", "set-item", "si"}  # blocked only for alias: and function: paths
_GIT_IN_WORD = re.compile(r"(?:\$\(|`)\s*git(?:\.exe)?(?![\w.-])", re.IGNORECASE)  # a[$(git: git starts code
_QUOTED_CODE = "<quoted-code>"  # a command word that holds code the lexer did not read
_PS_ASSIGN = re.compile(r"\$[A-Za-z_][\w:]*=(.+)", re.DOTALL)  # PowerShell $b=git: the command after =
_PROVIDER_PATH = re.compile(r"(?:alias|function):|::", re.IGNORECASE)  # Alias:p, Microsoft.PowerShell.Core\Alias::p
_GIT_INFO_FLAGS = {"--version", "--help", "-h", "-v", "--exec-path", "--html-path", "--man-path", "--info-path"}
_LITERAL_SUB = re.compile(r"[a-z0-9][a-z0-9-]*")
_DASHES = "-\u2013\u2014\u2015"  # PowerShell also reads en, em and horizontal-bar dashes as a parameter dash
_RUN_ONLY_FLAGS = ("--receive-pack", "--exec")  # FR-723: run a command on this machine, even on a dry run
_REPO_OPTIONS = ("-C", "--git-dir", "--work-tree")
_CONFIG_OPTION = re.compile(r"(?<![\w-])(?:-c|--config-env)(?![\w-])")
_NAMED_FD = re.compile(r"\{[A-Za-z_][A-Za-z0-9_]*\}")
# FR-727 (i): data the shell can't run, in three exact forms
# In Bash a test, not a glob in a command name. Not read-only under (h): Bash can define a function named `[`.
_TEST_COMMANDS = {"[", "[["}
# FR-727 (i): text that could make `[` something other than the test builtin within the same command: a function
# definition `name()` or `function name`, an alias, eval, source or `.`, enable (turns a builtin off) or a PATH change
_BRACKET_REDEFINED = re.compile(r"\(\s*\)|(?<![\w-])(?:function|alias|eval|source|enable)(?![\w-])"
                                r"|(?:^|[\s;&|(){}])\.[ \t]|PATH=", re.IGNORECASE)
# FR-727 (i): the `[` exemption needs every simple command on the line (as the lexer decodes them) to be a test, a
# keyword or one of these names, none of which can define a function, alias or builtin, or run a string as code
# Matched as the bare word: a path such as ./tools/echo is any script. No printf: `printf -v` stores code in a variable.
_BRACKET_SAFE = {"date", "sleep", "curl", "echo", "true", "false", "test", "break", "continue", "docker",
                 "cat", "grep", "wc", "head", "tail", "fi", "done", "for", ":"}
_CURLY = "‘’‚‛“”„"  # PowerShell ends a quoted string at any of these
_HEREDOC_PATH = r"(?P<path>[A-Za-z0-9_./:~+-]+|'[^'$`\\\n]*'|\"[^\"$`\\\n]*\")"
_HEREDOC_DELIM = r"<<(?P<strip>-?)[ \t]*(?P<q>['\"])(?P<delim>[A-Za-z0-9_]+)(?P=q)"
_CAT_TO_FILE = (re.compile(rf"[ \t]*cat[ \t]+>>?[ \t]*{_HEREDOC_PATH}[ \t]+{_HEREDOC_DELIM}[ \t]*", re.ASCII),
                re.compile(rf"[ \t]*cat[ \t]+{_HEREDOC_DELIM}[ \t]+>>?[ \t]*{_HEREDOC_PATH}[ \t]*", re.ASCII))
# git, hook, guard and marker state: writing these could change what a later push does. `~` is refused too: it
# reaches the home folder, and Windows 8.3 short names such as GIT~1 reach any of these folders.
_GUARDED_FOLDER = re.compile(r"(?:^|[/'\"])\.(?:git|githooks|deliver|claude)(?:[/'\"]|$)|\.gitconfig|\.config/git"
                             r"|guard_push|~", re.IGNORECASE)
_GH_PR_TEXT = re.compile(r"\s*gh[ \t]+pr[ \t]+(?:create|edit)(?![^ \t])")
_LITERAL_STRING = re.compile(rf"'[^'\n{_CURLY}]*'|\"[^\"\n{_CURLY}]*\"")  # only used when no $ \ ` is present

GitRunner = Callable[[list[str]], str]

NEED_REVIEW = ("Push blocked: HEAD has not been reviewed. Run the code-reviewer agent on the unpushed commits "
               "first: /review-push (or /deliver, which records its review). Spec 007, FR-724.")
NO_MERGE = "Blocked: only a person merges PRs (Article VIII). Ask the developer to merge on GitHub."
NO_MAIN = "Blocked: pushing to main is never allowed from Claude. Push a feature branch and open a PR."
NO_PLAIN = ("Blocked: a command that mentions git push or gh merge must use plain syntax so the guard can read it "
            "exactly: letters, digits, spaces, quotes, - _ . / : = + and ; & | > only; no xargs, git -c or hidden "
            "git push words (spec 007, FR-727). Run git push as its own plain command. For a commit message that "
            "mentions push, write it to a file and use git commit -F <file>. Keep PR titles plain and use "
            "--body-file for the body.")
NO_ALONE = ("Blocked: run git push as the only command on the line, starting with git, from the repo's folder: no "
            "other command, wrapper or variable assignment; start with git, git.exe or an absolute path to git (not "
            "./git or git.bat); no -C, --git-dir, --work-tree or --exec-path. Other parts of the "
            "same command can change the branch, repo, config or aliases the push uses (spec 007, FR-728).")
NO_COMPUTED = ("Blocked: this command builds a git command the guard can't read: an alias or function for git, a "
               "computed git subcommand, a glob in a command name, or encoded text (spec 007, FR-727 g and h). "
               "Write the git command out in plain words.")
NO_MAIN_WORD = ("Blocked: this command pushes and also names main, so the guard treats it as a push to main "
                "(spec 007, FR-727 d). Run git push as its own command, without main in it.")


class _Unparsable(ValueError):
    """The command has unbalanced quotes or substitutions."""


# --------------------------------------------------------------------------------------------- lexer


class _Lexer:
    """Split a shell command into simple commands (lists of words), the way a shell would see them."""

    def __init__(self, text: str, powershell: bool = False) -> None:
        self.text = text.translate(_PS_CURLY_QUOTES) if powershell else text  # PowerShell reads curly quotes as quotes
        self.powershell = powershell  # PowerShell: backslash is literal, backtick escapes
        self.i = 0
        self.commands: list[list[str]] = []
        self.nested: list[str] = []          # text of $(...) and `...` to check on its own
        self.words: list[str] = []
        self.word: list[str] = []
        self.in_word = False
        self.heredocs: list[tuple[str, bool]] = []
        self.expect_heredoc = False
        self.heredoc_strip_tabs = False
        self.expect_redirect_target = False  # the word after > or < is a file or fd, not an argument

    def run(self) -> tuple[list[list[str]], list[str]]:
        while self.i < len(self.text):
            self._step(self.text[self.i])
        self._end_command()
        return self.commands, self.nested

    def _add(self, chars: str) -> None:
        self.word.append(chars)
        self.in_word = True

    def _end_word(self) -> None:
        if not self.in_word:
            return
        word = "".join(self.word)
        self.word, self.in_word = [], False
        if self.expect_redirect_target:
            self.expect_redirect_target = False
            return
        if self.expect_heredoc:  # the word after << is the delimiter, not a command word
            self.expect_heredoc = False
            self.heredocs.append((word, self.heredoc_strip_tabs))
            return
        if self.powershell and word == "--%":
            self._powershell_verbatim()
            return
        self.words.append(word)

    def _powershell_here_string(self) -> None:
        """`@'...'@` or `@"..."@`: the body, up to a line that starts with the closing quote and @, is data."""
        opener = _PS_HERE_STRING.match(self.text, self.i)
        assert opener is not None
        quote, body_start = opener.group(1), opener.end()
        close = re.compile("^" + re.escape(quote) + "@", re.MULTILINE).search(self.text, body_start)
        if close is None:
            raise _Unparsable("unclosed here-string")
        if quote == '"':  # an expandable here-string still runs its $(...) subexpressions
            j = self.text.find("$(", body_start, close.start())
            while j != -1:
                self._substitution(j + 2)
                self._check_rest(self.i, close.start())
                j = self.text.find("$(", self.i, close.start())
        self._add(self.text[body_start:close.start()].rstrip("\r\n"))
        self.i = close.end()

    def _powershell_verbatim(self) -> None:
        """After `--%` PowerShell passes the rest of the line as is: split it on whitespace, double quotes group."""
        end = len(self.text)
        for stop in ("\n", "|"):
            found = self.text.find(stop, self.i)
            end = found if found != -1 and found < end else end
        self.words.extend(m.group().replace('"', "") for m in _PS_VERBATIM_ARG.finditer(self.text[self.i:end]))
        self.i = end

    def _end_command(self) -> None:
        self._end_word()
        self.expect_redirect_target = False  # a redirect with no target never swallows the next command
        if self.words:
            self.commands.append(self.words)
        self.words = []

    def _step(self, ch: str) -> None:
        text = self.text
        if ch in " \t\r":
            self._end_word()
            self.i += 1
        elif ch == "#" and self.powershell and self.in_word:  # may start a comment at a token boundary
            raise _Unparsable("PowerShell # inside a word")
        elif ch == "@" and self.powershell and _PS_HERE_STRING.match(text, self.i) and self.in_word:
            raise _Unparsable("@' inside a word")  # an ordinary quote in PowerShell; let the raw-text fallback decide
        elif ch == "@" and self.powershell and _PS_HERE_STRING.match(text, self.i):
            self._powershell_here_string()
        elif ch == "#" and not self.in_word:  # a comment runs to the end of the line, in both shells
            end = text.find("\n", self.i)
            self.i = len(text) if end == -1 else end
        elif ch == "<" and self.powershell and text.startswith("<#", self.i) and self.in_word:
            raise _Unparsable("<# inside a word")  # literal in PowerShell; let the raw-text fallback decide
        elif ch == "<" and self.powershell and text.startswith("<#", self.i):  # PowerShell block comment
            end = text.find("#>", self.i + 2)
            if end == -1:
                raise _Unparsable("unclosed <#")
            self._end_word()
            self.i = end + 2
        elif ch == "\n":
            self._end_command()
            self.i += 1
            self._skip_heredoc_bodies()
        elif ch == "'":
            end = text.find("'", self.i + 1)
            if end == -1:
                raise _Unparsable("unclosed single quote")
            self._add(text[self.i + 1:end])
            self.i = end + 1
        elif ch == '"':
            self._double_quoted()
        elif ch == "$" and not self.powershell and text.startswith("$'", self.i):
            self._ansi_c_quoted()
        elif ch == "$" and not self.powershell and text.startswith('$"', self.i):  # $"..." is a double quote
            self.i += 1
            self._double_quoted()
        elif ch == "\\" and self.powershell:
            self._add(ch)
            self.i += 1
        elif ch == "\\" and self.i + 1 < len(text):
            if text[self.i + 1] != "\n":  # backslash-newline is a line continuation
                self._add(text[self.i + 1])
            self.i += 2
        elif ch == "`" and self.powershell:
            self._powershell_escape()
        elif ch == "$" and text.startswith("$(", self.i):
            self._add(self._substitution(self.i + 2))
        elif ch == "`":
            self._add(self._backticks(self.i + 1))
        elif ch == "<" and text.startswith("<<", self.i) and not text.startswith("<<<", self.i):
            self._end_word()
            self.i += 2
            self.heredoc_strip_tabs = text.startswith("-", self.i)
            if self.heredoc_strip_tabs:
                self.i += 1
            self.expect_heredoc = True
        elif ch in "<>" and not self.powershell and text.startswith("(", self.i + 1):  # <(...) and >(...)
            self._add(ch + self._substitution(self.i + 2))
        elif ch in "<>":
            self._redirection()
        elif ch == "&" and not self.powershell and text.startswith("&>", self.i):  # Bash &> and &>>
            self.i += 1
            self._redirection(allow_fd=False)  # &> takes no fd: `2&>x` keeps `2` as an argument
        elif ch in _OPERATORS:
            self._end_command()
            self.i += 1
        else:
            self._add(ch)
            self.i += 1

    def _redirection(self, allow_fd: bool = True) -> None:
        """Drop a redirection (`2>&1`, `> log`, `>> log`, `<<< text`, PowerShell `*>&1`): never command words."""
        if allow_fd and self.in_word and self._is_fd("".join(self.word)):
            self.word, self.in_word = [], False  # `2` in `2>`: an fd, not an argument
        else:
            self._end_word()
        text = self.text
        while self.i < len(text) and text[self.i] in "<>":
            self.i += 1
        if self.i < len(text) and text[self.i] in "&|":  # >&1, >|
            self.i += 1
        self.expect_redirect_target = True

    def _is_fd(self, word: str) -> bool:
        if self.powershell:
            return word.isdigit() or word == "*"
        return word.isdigit() or bool(_NAMED_FD.fullmatch(word))  # Bash {fd}>file

    def _ansi_c_quoted(self) -> None:
        """Bash `$'...'`: a single-quoted word with backslash escapes decoded."""
        text, j, out = self.text, self.i + 2, []
        while True:
            if j >= len(text):
                raise _Unparsable("unclosed $'")
            ch = text[j]
            if ch == "'":
                break
            if ch == "\\" and j + 1 < len(text):
                decoded, j = _ansi_c_escape(text, j + 1)
                out.append(decoded)
            else:
                out.append(ch)
                j += 1
        self._add("".join(out))
        self.i = j + 1

    def _double_quoted(self) -> None:
        text, j, out = self.text, self.i + 1, []
        rest_from: list[int] = []  # where each substitution ended
        while True:
            if j >= len(text):
                raise _Unparsable("unclosed double quote")
            ch = text[j]
            if ch == '"':
                for start in rest_from:
                    self._check_rest(start, j)
                break
            if ch == "\\" and not self.powershell and j + 1 < len(text) and text[j + 1] in '$`"\\\n':
                if text[j + 1] != "\n":
                    out.append(text[j + 1])
                j += 2
            elif ch == "`" and self.powershell and j + 1 < len(text):
                if text[j + 1] not in "\r\n":
                    out.append(text[j + 1])
                j += 2
            elif text.startswith("$(", j):
                self.i = j
                out.append(self._substitution(j + 2))
                j = self.i
                rest_from.append(j)
            elif ch == "`":
                self.i = j
                out.append(self._backticks(j + 1))
                j = self.i
                rest_from.append(j)
            else:
                out.append(ch)
                j += 1
        self._add("".join(out))
        self.i = j + 1

    def _check_rest(self, start: int, end: int) -> None:
        """Check the quoted text after a substitution as code too.

        `_substitution` ends at the first balanced `)`, but the shell can ignore that `)` (a `case`
        pattern, an escaped `)`, a comment or a quote), so the real substitution may run on past it.
        """
        if self.text[start:end].strip():
            self.nested.append(self.text[start:end])

    def _powershell_escape(self) -> None:
        """PowerShell backtick: escapes the next character; before a newline it continues the line."""
        nxt = self.text[self.i + 1:self.i + 2]
        if nxt == "\r" and self.text[self.i + 2:self.i + 3] == "\n":
            self.i += 3
        elif nxt == "\n":
            self.i += 2
        else:
            self._add(nxt)
            self.i += 2

    def _substitution(self, start: int) -> str:
        depth, j = 1, start
        while j < len(self.text) and depth:
            if self.text[j] == "(":
                depth += 1
            elif self.text[j] == ")":
                depth -= 1
            j += 1
        if depth:
            raise _Unparsable("unclosed $(")
        self.nested.append(self.text[start:j - 1])
        self.i = j
        return "$(...)"

    def _backticks(self, start: int) -> str:
        end = self.text.find("`", start)
        if end == -1:
            raise _Unparsable("unclosed backtick")
        self.nested.append(self.text[start:end])
        self.i = end + 1
        return "`...`"

    def _skip_heredoc_bodies(self) -> None:
        """Drop the body lines of pending heredocs: they are data (for example a commit message)."""
        while self.heredocs:
            delimiter, strip_tabs = self.heredocs.pop(0)
            while self.i < len(self.text):
                end = self.text.find("\n", self.i)
                end = len(self.text) if end == -1 else end
                line = self.text[self.i:end].rstrip("\r")
                self.i = end + 1
                if (line.lstrip("\t") if strip_tabs else line) == delimiter:
                    break


def _ansi_c_escape(text: str, j: int) -> tuple[str, int]:
    """Decode the escape whose letter is at text[j]; return the character and the index after it."""
    letter = text[j]
    if letter in _ANSI_C_ESCAPES:
        return _ANSI_C_ESCAPES[letter], j + 1
    for prefix, digits, base in (("x", 2, 16), ("u", 4, 16), ("U", 8, 16)):
        if letter == prefix:
            m = re.match(rf"[0-9A-Fa-f]{{1,{digits}}}", text[j + 1:])
            if m:
                return chr(min(int(m.group(), base), 0x10FFFF)), j + 1 + len(m.group())
            return "\\" + letter, j + 1
    m = re.match(r"[0-7]{1,3}", text[j:])
    if m:
        return chr(int(m.group(), 8) & 0xFF), j + len(m.group())
    if letter == "c" and j + 1 < len(text):
        return chr(ord(text[j + 1]) & 0x1F), j + 2
    return "\\" + letter, j + 1


def _simple_commands(command: str, depth: int = 0, powershell: bool = False) -> list[list[str]]:
    """Every simple command in `command`, including those inside substitutions and `sh -c` scripts."""
    if depth > MAX_DEPTH:
        return []
    commands, nested = _Lexer(command, powershell).run()
    found: list[list[str]] = []
    for words in commands:
        bare = _unwrap(words)
        if not powershell and any(_holds_quoted_code(w) for w in words) and not (bare and _name(bare[0]) == "git"):
            found.append([_QUOTED_CODE])  # FR-727 (h): Bash may run it (a[$(...)] in printf -v, let, $((x)))
        words = bare
        if words and _name(words[0]).startswith("git-") and len(_name(words[0])) > 4:
            words = ["git", _name(words[0])[4:], *words[1:]]  # git-push is git push (git's libexec folder)
        inner = _inner_script(words, powershell)
        if inner is not None:
            found.extend(_simple_commands(inner[0], depth + 1, inner[1]))
        elif words:
            found.append(words)
    for text in nested:
        found.extend(_simple_commands(text, depth + 1, powershell))
    return found


# --------------------------------------------------------------------------------------------- analysis


def _holds_quoted_code(word: str) -> bool:
    """A Bash array subscript holding a `$(` or backtick the lexer did not read (it came from quotes or escapes).

    Bash runs that code when the subscript is evaluated (printf -v, let, declare, $((x))). Text outside a `[` is
    left alone, so markdown in a gh --body or a grep pattern is not blocked.
    """
    rest = word.replace("$(...)", "").replace("`...`", "")
    start = rest.find("[")
    return start >= 0 and ("$(" in rest[start:] or "`" in rest[start:])


def _name(word: str) -> str:
    base = re.split(r"[\\/]", word)[-1].lower()
    for suffix in (".exe", ".cmd", ".bat"):
        base = base.removesuffix(suffix)
    return base


def _unwrap(words: list[str]) -> list[str]:
    """Drop leading assignments and wrappers such as `env -i FOO=1`, `command`, `sudo -E`."""
    i = 0
    while i < len(words):
        if _ASSIGNMENT.match(words[i]):
            i += 1
            continue
        name = _name(words[i])
        if words[i] in _KEYWORDS:
            i += 1
            continue
        if name == "env" and _env_split_string(words[i:]) is not None:
            break  # `env -S 'script'`: _inner_script reads the script
        if name == "env" or name in _WRAPPERS:
            i += 1
            while i < len(words) and (words[i].startswith("-") or (name == "env" and _ASSIGNMENT.match(words[i]))):
                i += 2 if words[i] in _WRAPPER_OPTS_WITH_VALUE else 1
            if name == "timeout" and i < len(words):  # timeout DURATION command
                i += 1
            continue
        break
    return words[i:]


def _env_split_string(words: list[str]) -> str | None:
    """The script of `env -S s`, `env -Ss` or `env --split-string[=]s` (words[0] is env), else None."""
    skip = False
    for k, word in enumerate(words[1:], start=1):
        if skip:  # the value of -u NAME or -C DIR
            skip = False
            continue
        name, eq, value = word.partition("=")
        if word.startswith("--") and len(name) > 2:  # getopt_long accepts any unambiguous prefix
            if "--split-string".startswith(name):
                return " ".join(([value] if eq else []) + words[k + 1:])
            if not eq and any(option.startswith(name) for option in ("--unset", "--chdir")):
                skip = True  # the value is the next word
            continue
        if word.startswith("-") and not word.startswith("--"):
            letters = word[1:]  # a short cluster such as -vS or -iu NAME: scan its letters like getopt
            for at, letter in enumerate(letters):
                if letter in "uC":
                    skip = at == len(letters) - 1  # the value is the next word, or the rest of this one
                    break
                if letter == "S":
                    rest = letters[at + 1:]
                    return " ".join(([rest] if rest else []) + words[k + 1:])
            continue
        if not (word.startswith("-") or _ASSIGNMENT.match(word)):
            return None
    return None


def _inner_script(words: list[str], powershell: bool) -> tuple[str, bool] | None:
    """(script, is PowerShell) of `bash -lc '...'`, `pwsh -Command ...`, `cmd /c ...`, `eval` or `iex`, else None."""
    if not words:
        return None
    name = _name(words[0])
    if name == "env":
        script = _env_split_string(words)
        return None if script is None else (script, False)
    if name in _EVALS:
        return " ".join(words[1:]), powershell or name != "eval"
    for k, word in enumerate(words[1:], start=1):
        flag = word.lower()
        if (name in _POSIX_SHELLS and _POSIX_C_FLAG.fullmatch(flag)) or (name == "cmd" and flag in ("/c", "/k")):
            return " ".join(words[k + 1:]), False
        if name in _POWERSHELLS and flag in _PS_SCRIPT_FLAGS:
            return " ".join(words[k + 1:]), True
    return None


def _git_subcommand(words: list[str]) -> tuple[str | None, list[str], bool]:
    """(subcommand, its arguments, suspect). Suspect: an unknown global option, or a `$` in the subcommand."""
    i, suspect = 1, False
    while i < len(words) and words[i].startswith("-"):
        option = words[i]
        if option in _GIT_OPTS_WITH_VALUE:
            i += 2
            continue
        if option not in _GIT_GLOBAL_FLAGS and option.split("=", 1)[0] not in _GIT_GLOBAL_ATTACHED:
            suspect = True
        i += 1
    if i >= len(words):
        return None, [], suspect
    sub = words[i].lower()
    return sub, words[i + 1:], suspect or any(c in sub for c in "$" + _GLOB_CHARS)


def _suspect_verdict(words: list[str], sub: str | None) -> str | None:
    """'main', 'push' or None for a git command the guard can't read exactly (FR-722, fail closed)."""
    if any(c in (sub or "") for c in "$" + _GLOB_CHARS) or any("push" in w.lower() for w in words):
        return "main"  # the guard can't read this push's options and destinations, so it counts as main
    return None


def _gh_blocked(words: list[str]) -> bool:
    rest, i = [], 1
    while i < len(words):
        word = words[i]
        if word.lower() in _GH_OPTS_WITH_VALUE:
            i += 2
            continue
        rest.append(word)
        i += 1
    lowered = [w.lower() for w in rest]
    if lowered[:2] == ["pr", "merge"]:
        return True
    return bool(lowered) and lowered[0] == "api" and any("/merge" in w or "mergepullrequest" in w for w in lowered)


def _destination(spec: str, current_branch: str | None) -> str | None:
    spec = spec.lstrip("+")
    if any(c in spec for c in _REFSPEC_PATTERN_CHARS):  # a glob or brace pattern can match main
        return MAIN
    if spec == ":":  # matching refspec: pushes every branch both sides have, main included
        return MAIN
    dst = spec.split(":")[-1] if ":" in spec else spec
    if dst in ("HEAD", "@", ""):
        dst = current_branch or ""
    if "$" in dst:  # a variable could name main; the guard doesn't expand it
        return MAIN
    dst = dst.removeprefix("refs/heads/").removeprefix("heads/")  # git expands heads/main to refs/heads/main
    if dst.split("/")[-1] == MAIN:  # fail closed: any destination ending in main counts as main
        return MAIN
    return dst or None


def _known_push_option(arg: str) -> bool:
    """A `git push` option the guard understands and that can't push main."""
    if arg.startswith("--"):
        name = arg.split("=", 1)[0]
        return name in _PUSH_FLAGS or (name.startswith("--no-") and "--" + name[5:] in _PUSH_FLAGS)
    letters = arg[1:]
    return bool(letters) and all(c in _PUSH_SHORT_FLAGS for c in letters)


def _push_verdict(args: list[str], current_branch: str | None) -> str | None:
    """'main', 'push' or None (dry run or help) for the arguments of `git push`, read in full (FR-723, FR-724)."""
    if args[:1] in (["--help"], ["-h"]):
        return None
    positional: list[str] = []
    dry_run = False
    i = 0
    while i < len(args):
        arg = args[i]
        i += 1
        if arg == "--":
            positional.extend(args[i:])
            break
        if not arg.startswith("-") or arg == "-":
            positional.append(arg)
        elif arg in ("--dry-run", "-n"):
            dry_run = True
        elif arg == "--no-dry-run":
            dry_run = False
        elif arg.split("=", 1)[0] in _RUN_ONLY_FLAGS:
            return "main"  # runs its value as a command, even on a dry run: fail closed
        elif arg.split("=", 1)[0] in _PUSH_OPTS_WITH_VALUE:
            i += 0 if "=" in arg else 1
        elif _known_push_option(arg):
            dry_run = dry_run or (not arg.startswith("--") and "n" in arg)
        else:
            return "main"  # --all, --mirror, --branches, an abbreviation or an unknown option: fail closed
    if dry_run:
        return None
    refspecs = positional[1:]
    destinations = [_destination(s, current_branch) for s in refspecs] or [current_branch]
    return "main" if MAIN in destinations else "push"


def _reviewed(root: Path, head_sha: str | None) -> bool:
    if not head_sha:
        return False
    try:
        marker = json.loads((root / ".deliver" / "reviewed" / f"{head_sha}.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    return isinstance(marker, dict) and marker.get("allow_push") is True


def _strict_text_verdict(command: str, judged: str) -> tuple[bool, str | None]:
    """FR-727 (a) and (b): (strict mode?, reason to block). `judged` is the command with FR-727 (i) data set aside."""
    norm = command.translate(_NORMALIZE)
    if not (_PUSH_WORD.search(norm) or _DASHED_PUSH.search(norm)
            or (_GH_WORD.search(norm) and "merge" in norm.lower())):
        return False, None
    return True, _strict_reason(judged, judged.translate(_NORMALIZE))


def _heredoc_to_file(command: str) -> bool:
    """FR-727 (i): Bash `cat > FILE <<'DELIM'`, a body, then DELIM as the last line. Bash expands nothing in a body
    under a quoted delimiter, and the file is written, not run, so the body is data whatever it holds."""
    first, newline, body = command.partition("\n")
    if not newline:
        return False
    match = next((m for m in (p.fullmatch(first.rstrip("\r")) for p in _CAT_TO_FILE) if m), None)
    path = match.group("path") if match else ""
    if match is None or _GUARDED_FOLDER.search(path) or _GUARDED_FOLDER.search(posixpath.normpath(path.strip("'\""))):
        return False
    lines = [line.rstrip("\r") for line in body.split("\n")]
    while lines and not lines[-1].strip():
        lines.pop()  # blank lines after the delimiter are empty commands
    if match.group("strip"):
        lines = [line.lstrip("\t") for line in lines]
    delim = match.group("delim")
    return bool(lines) and lines[-1] == delim and delim not in lines[:-1]  # nothing runs after the body


def _gh_pr_data(command: str) -> str:
    """FR-727 (i): `gh pr create`/`gh pr edit` with its literal strings set aside (replaced by ''), when the text
    left is that one command. Otherwise the command unchanged. With no `$`, backslash, backtick or curly quote
    anywhere, every quoted string is literal, so the quotes pair up the same way for the shell and for this pattern
    (a `$` string skipped by the pattern would let it pair a `'` inside it with a later one)."""
    if not _GH_PR_TEXT.match(command) or any(c in command for c in "$\\`" + _CURLY):
        return command
    rest = _LITERAL_STRING.sub("''", command)
    return command if any(c in rest for c in ";&|<>\r\n") else rest


def _strict_reason(command: str, norm: str) -> str | None:
    """FR-727 (a) and (b) for a command in strict mode."""
    if not _PLAIN.fullmatch(command):
        return NO_PLAIN
    if _FEEDERS.search(norm) or _CONFIG_OPTION.search(norm):
        return NO_PLAIN
    return None


def _tokens(word: str) -> list[str]:
    return [part.lower() for part in re.split(r"[\s=]+", word) if part]


def _encoded_command(words: list[str]) -> bool:
    """FR-727 (g): pwsh or powershell with -EncodedCommand (or a prefix such as -e, -enc, or -ec)."""
    if _name(words[0]) not in _POWERSHELLS:
        return False
    for word in words[1:]:
        if word.startswith("/"):
            rest = word[1:]
        elif word[:1] in _DASHES:
            rest = word[2:] if word[1:2] in _DASHES else word[1:]
        else:
            continue
        flag = "-" + rest.lower()
        if len(flag) >= 2 and (_ENCODED_FLAG.startswith(flag) or flag == "-ec"):
            return True
    return False


def _hidden_push_or_merge(words: list[str]) -> bool:
    """FR-727 (c): `git` and `push` (or `gh` and merge) words that this command doesn't run as git or gh."""
    if _name(words[0]) == "git" and not any(c.isspace() for c in words[0]):
        tail = _git_subcommand(words)[1]
    elif _name(words[0]) == "gh" and not any(c.isspace() for c in words[0]):
        if [w.lower() for w in words[1:3]] in (["pr", "create"], ["pr", "edit"]):
            return False  # a PR title or body is text; gh pr create and edit can't merge
        tail = words[1:]
    else:
        tail = words
        if any(part.lower() == "push" for word in words for part in re.split(r"[\s=]+", word)):
            return True  # FR-727 (e): an alias such as `p push ...` defined earlier in the same command
    tokens: set[str] = set()
    for word in tail:
        parts = [_name(part) for part in re.split(r"[\s=]+", word) if part]
        if "pr" in parts and any("merge" in part for part in parts):
            return True
        tokens.update(parts)
    has_merge = any("merge" in token for token in tokens)
    return ("git" in tokens and "push" in tokens) or ("gh" in tokens and has_merge)


def _moves_repo(words: list[str]) -> bool:
    """FR-728: a git -C, --git-dir, --work-tree or --exec-path option points the push at another repo or helpers."""
    i = 1
    while i < len(words) and words[i].startswith("-"):
        option = words[i]
        if option in _REPO_OPTIONS or option.startswith(("--git-dir=", "--work-tree=", "--exec-path=")):
            return True
        i += 2 if option in _GIT_OPTS_WITH_VALUE else 1
    return False


def _computed_git(words: list[str], name: str, plain: bool) -> bool:
    """FR-727 (h): a non-git command that carries a git word the guard can't follow (try {...}, ., Start-Process)."""
    unread = any(c.isspace() for c in words[0])  # a script the guard did not read, such as env -vS's
    if not (unread or not plain):
        return False
    if not unread and name in _ITEM_COMMANDS:
        return any(_PROVIDER_PATH.search(w) for w in words[1:])
    # PowerShell runs a delay-bind block such as -Path { ... }: it ends the read-only exemption. Quoted
    # substitution text is blocked earlier as _QUOTED_CODE; the lexer's own $(...) placeholder is not code here.
    runs_code = any("{" in w for w in words[1:])
    if not unread and name in _READ_ONLY_COMMANDS and not runs_code and not any(
            w.lower().startswith(_RUN_OPTIONS) for w in words[1:]):
        return False  # read-only, unless a script block or option makes it run a command (find -exec, rg --pre)
    return any(_GIT_IN_WORD.search(word) or any(_name(tok.strip("{}()")) == "git" for tok in _tokens(word))
               for word in words)


def _brackets_are_tests(command: str) -> bool:
    """FR-727 (i): `[` and `[[` on this Bash line can only be the test builtins. Every simple command, as the lexer
    decodes it (quotes, `$'...'` and line continuations removed, wrappers such as `builtin` unwrapped, `bash -c` and
    `$(...)` scripts expanded), is a test or a name in _BRACKET_SAFE; a function body such as `{ "$@"; }` is not.
    The raw-text pattern is a second layer."""
    if _BRACKET_REDEFINED.search(command):
        return False
    try:
        commands = _simple_commands(_arithmetic_as_colon(command))
    except _Unparsable:
        return False
    return all(words[0] in _TEST_COMMANDS or words[0].lower() in _BRACKET_SAFE for words in commands)


def _arithmetic_as_colon(text: str) -> str:
    """Rewrite each Bash arithmetic `$(( expr ))` as `$(: expr )` for the safety check: Bash evaluates it as
    arithmetic, not as a command, when the `(` after `$(` closes right before the final `)`. Nested `$(...)` stay
    and are read as commands. An expression with a quote, backtick or backslash is left alone (fails closed)."""
    out, i = [], 0
    while (k := text.find("$((", i)) != -1:
        depth, end = 0, None
        for j in range(k + 2, len(text)):
            depth += {"(": 1, ")": -1}.get(text[j], 0)
            if depth == 0:
                end = j
                break
        body = text[k + 3:end] if end is not None else ""
        if end is not None and text[end + 1:end + 2] == ")" and not any(c in body for c in "'\"`\\"):
            out.append(text[i:k] + "$(: " + body + ")")
            i = end + 2
        else:
            out.append(text[i:k + 3])
            i = k + 3
    out.append(text[i:])
    return "".join(out)


def _bracket_runs_code(words: list[str]) -> bool:
    """FR-727 (i): a Bash `[`/`[[` command that a function named `[` could turn into git or gh. Its words hold a
    git or gh token once quotes and backslashes are removed (`gi''t`), or a word holds whitespace (a script such as
    `sh -lc "..."`). A test of a substitution's output reads as the placeholder `$(...)`, with neither."""
    for word in words[1:]:
        if any(c.isspace() for c in word):
            return True
        if any(_name(t.strip("{}()")) in ("git", "gh") for t in _tokens(word.translate(_NORMALIZE))):
            return True
    return False


def _alone(command: str, powershell: bool) -> bool:
    """FR-728: the command is one simple command, written as git (no wrapper, assignment or other command)."""
    top, nested = _Lexer(command, powershell).run()
    if len(top) != 1 or nested:
        return False
    first = top[0][0]
    if first.lower() in ("git", "git.exe"):
        return True
    absolute = first.startswith("/") or bool(re.match(r"[A-Za-z]:[\\/]", first))
    base = re.split(r"[\\/]", first)[-1].lower()
    return absolute and base in ("git", "git.exe") and not any(c.isspace() for c in first)


def check(command: str, head_sha: str | None, root: Path, current_branch: str | None = None,
          shell: str = "Bash") -> str | None:
    """The reason to block this shell command, or None to allow it."""
    if shell == "Bash" and _heredoc_to_file(command):
        return None  # FR-727 (i): only writes a file from a body Bash does not expand
    judged = _gh_pr_data(command)  # FR-727 (i): a PR title or body in literal quotes is data
    strict, reason = _strict_text_verdict(command, judged)
    if reason:
        return reason
    try:
        commands = _simple_commands(command, powershell=shell == "PowerShell")
    except _Unparsable:  # FR-723: can't tokenize, so judge the raw text
        raw = command.replace("`", "")
        if _FALLBACK_MERGE.search(raw):
            return NO_MERGE
        if _FALLBACK_PUSH.search(raw):  # can't read its destination, so it counts as main (fail closed)
            return NO_MAIN
        return None
    plain = bool(_PLAIN.fullmatch(judged))
    if not strict and any(t == "push" for words in commands for word in words for t in _tokens(word)):
        strict = True  # FR-727: a decoded word such as $'pu\x73h' holds push
        reason = _strict_reason(judged, judged.translate(_NORMALIZE))
        if reason:
            return reason
    needs_review = False
    moved = False
    bracket_ok = shell == "Bash" and _brackets_are_tests(command)
    for words in commands:
        if words == [_QUOTED_CODE]:
            return NO_COMPUTED
        assign = _PS_ASSIGN.fullmatch(words[0]) if shell == "PowerShell" else None
        if assign:
            words = [assign.group(1), *words[1:]]  # `$b=git rev-parse HEAD`: the command is the part after `=`
        if shell == "PowerShell" and len(words) > 2 and words[0].startswith("$") and words[1] == "=":
            words = words[2:]  # `$b = git rev-parse HEAD`: the command is the part after `=`
        name = _name(words[0])
        if name == "gh" and _gh_blocked(words):
            return NO_MERGE
        if _encoded_command(words):
            return NO_COMPUTED  # FR-727 (g): encoded text the guard can't read
        bash_test = bracket_ok and words[0] in _TEST_COMMANDS  # PowerShell `[ Type ]::Method()` runs code
        if bash_test and not plain and _bracket_runs_code(words):
            return NO_COMPUTED  # FR-727 (i): a Bash function named `[` can run `[ gh pr ${x}rge 5`
        if not plain and not bash_test and any(c in words[0] for c in "*?["):
            return NO_COMPUTED  # FR-727 (h): a glob in a command name, such as gi?-push (not the Bash test `[`)
        if strict and _hidden_push_or_merge(words):
            return NO_PLAIN
        if name != "git":
            if _computed_git(words, name, plain):
                return NO_COMPUTED  # FR-727 (h): a launcher, script block or alias runs git the guard can't read
            continue
        sub, args, suspect = _git_subcommand(words)
        info_only = len(words) > 1 and all(w.split("=", 1)[0] in _GIT_INFO_FLAGS for w in words[1:])
        if not plain and sub is None and not info_only:
            return NO_COMPUTED  # FR-727 (h): `git ("pu"+"sh")` in PowerShell: the subcommand is computed
        if not plain and sub is not None and not suspect and not _LITERAL_SUB.fullmatch(sub):
            return NO_COMPUTED  # FR-727 (h): `git @("pu"+"sh")`: the subcommand is not a literal name
        if sub is not None and (sub in _PUSH_PLUMBING or sub.startswith("remote-")):
            return NO_PLAIN  # FR-727 (f): low-level push commands, blocked in any mode
        if strict and sub == "config":
            return NO_PLAIN  # FR-727 (f): config in the same command can change what a push sends
        if suspect:
            verdict = _suspect_verdict(words, sub)
        elif sub == "push":
            verdict = _push_verdict(args, current_branch)
        else:
            continue
        if verdict == "main":
            return NO_MAIN
        if verdict == "push":
            needs_review = True
            moved = moved or _moves_repo(words)
    if needs_review and (moved or not _alone(command, shell == "PowerShell")):
        return NO_ALONE
    if needs_review and _MAIN_WORD.search(command.translate(_NORMALIZE)):
        return NO_MAIN_WORD  # FR-727 (d): a push whose text names main anywhere counts as a push to main
    if needs_review and not _reviewed(root, head_sha):
        return NEED_REVIEW
    return None


# --------------------------------------------------------------------------------------------- hook


def _run_git(root: Path) -> GitRunner:
    def run(args: list[str]) -> str:
        done = subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True, check=False)
        if done.returncode != 0:
            raise RuntimeError(done.stderr.strip())
        return done.stdout
    return run


def _git_value(git: GitRunner, args: list[str]) -> str | None:
    try:
        return git(args).strip() or None
    except Exception:  # noqa: BLE001 - no repo or no git: nothing can match, so a push stays blocked
        return None


def main(stdin_text: str | None = None, root: Path | None = None, git_runner: GitRunner | None = None) -> int:
    text = sys.stdin.read() if stdin_text is None else stdin_text
    try:
        payload = json.loads(text)
    except ValueError:
        return ALLOW  # FR-725: never stop all shell use because of a guard input problem
    if not isinstance(payload, dict) or payload.get("tool_name") not in SHELL_TOOLS:
        return ALLOW
    tool_input = payload.get("tool_input")
    command = tool_input.get("command") if isinstance(tool_input, dict) else None
    if not isinstance(command, str) or not command.strip():
        return ALLOW
    root = root or Path(payload.get("cwd") or ".")
    git = git_runner or _run_git(root)
    head = _git_value(git, ["rev-parse", "HEAD"])
    branch = _git_value(git, ["rev-parse", "--abbrev-ref", "HEAD"])
    reason = check(command, head, root, branch, shell=payload["tool_name"])
    if reason:
        sys.stderr.write(reason + "\n")
        return BLOCK
    return ALLOW


if __name__ == "__main__":
    sys.exit(main())
