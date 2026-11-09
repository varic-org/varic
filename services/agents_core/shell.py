import base64
import re

DEPTH = 8
OPERATORS = ('&&', '||', ';;', '|&', '&', ';', '|', '\n', '(', ')')
ASSIGN = re.compile(r'[A-Za-z_][A-Za-z0-9_]*\+?=')
PREFIXES = {'env', 'command', 'builtin', 'exec', 'nohup', 'sudo', 'doas', 'time', 'nice',
            'xargs', 'then', 'do', 'else', 'elif', 'if', 'while', 'until', '!', '{', '}'}  # fmt: skip
SHELL = re.compile(r'(?:.*[\\/])?(?:ba|z|da|k|fi)?sh(?:\.exe)?', re.I)
POWERSHELL = re.compile(r'(?:.*[\\/])?(?:pwsh|powershell)(?:\.exe)?', re.I)
CMD = re.compile(r'(?:.*[\\/])?cmd(?:\.exe)?', re.I)
HEREDOC = re.compile(r'<<-?[ \t]*(?:\'([^\']*)\'|"([^"]*)"|\\?([^\s;&|<>()]+))')


class TooDeep(ValueError):
    pass


def pipelines(cmd, depth=0):
    """[[words of each command] for each pipeline]: those a shell runs from `cmd`, including the
    ones inside substitutions, heredocs fed to a shell, and `sh -c` / `powershell -Command` /
    `cmd /c` / `eval` payloads. Quotes are removed; a backslash stays in the word."""
    top, inner = split(cmd, depth)
    return top + inner


def split(cmd, depth=0):
    """(the pipelines `cmd` runs itself, those nested inside it), as `pipelines`."""
    out, inner, pipe, words, word, heredocs = [], [], [], [], None, []
    i, n = 0, len(cmd)

    def nested(text):
        if depth >= DEPTH:
            raise TooDeep
        inner.extend(pipelines(text, depth + 1))

    def end_command():
        nonlocal words, word
        if word is not None:
            words.append(word)
        if words:
            pipe.append(words)
        words, word = [], None

    while i < n:
        c = cmd[i]
        if c == '\\' and i + 1 < n:  # the next character is literal (a newline: the line goes on)
            if cmd[i + 1] != '\n':
                word = (word or '') + cmd[i : i + 2]
            i += 2
        elif c == "'":
            j = _find(cmd, "'", i + 1)
            word, i = (word or '') + cmd[i + 1 : j], j + 1
        elif cmd.startswith("$'", i):  # ANSI-C quoting: `\n` is a newline
            j = i + 2
            while j < n and cmd[j] != "'":
                j += 2 if cmd[j] == '\\' else 1
            word, i = (word or '') + _ansi(cmd[i + 2 : j]), j + 1
        elif c == '"':
            j, part = i + 1, ''
            while j < n and cmd[j] != '"':
                if cmd[j] == '\\' and j + 1 < n:
                    part, j = part + cmd[j : j + 2], j + 2
                elif cmd.startswith('$(', j) or cmd[j] == '`':
                    k = _sub_end(cmd, j)
                    nested(_sub_body(cmd, j, k))
                    part, j = part + cmd[j : k + 1], k + 1
                else:
                    part, j = part + cmd[j], j + 1
            word, i = (word or '') + part, j + 1
        elif cmd.startswith(('$(', '<(', '>('), i) or c == '`':
            k = _sub_end(cmd, i)
            nested(_sub_body(cmd, i, k))
            word, i = (word or '') + cmd[i : k + 1], k + 1
        elif (m := HEREDOC.match(cmd, i)) and not cmd.startswith('<<<', i):
            heredocs.append((m, bare(words + ([word] if word else []))[:1]))
            i = m.end()
        elif c == '&' and (cmd.startswith('&>', i) or (word or '').endswith(('>', '<'))):
            word, i = (word or '') + c, i + 1  # a redirect (`2>&1`, `&>`), not a separator
        elif op := next((o for o in OPERATORS if cmd.startswith(o, i)), None):
            end_command()
            if op not in ('|', '|&'):
                out.append(list(pipe))
                pipe.clear()
            i += len(op)
            if op == '\n':  # the bodies of this line's heredocs come next
                for m, program in heredocs:
                    i = _heredoc(cmd, i, m, program, nested)
                heredocs.clear()
        elif c in ' \t\r':
            if word is not None:
                words.append(word)
            word, i = None, i + 1
        else:
            word, i = (word or '') + c, i + 1
    end_command()
    out = [p for p in [*out, pipe] if p]
    for text in (payload(words) for p in out for words in p):
        if text is not None:
            nested(text)
    return out, inner


def bare(words):
    """The program and its arguments: leading `NAME=value`, `env`, `sudo -E`, `{`, ... dropped."""
    words = list(words)
    while words and (ASSIGN.match(words[0]) or words[0].lower() in PREFIXES):
        words.pop(0)
        while words and words[0].startswith('-'):
            words.pop(0)
    return words


def payload(words):
    """The command a shell, PowerShell, cmd or eval is handed as text, else None."""
    words = bare(words)
    if not words:
        return None
    program, rest = words[0], words[1:]
    if program == 'eval':
        return ' '.join(rest)
    if SHELL.fullmatch(program):
        for k, w in enumerate(rest):
            if not w.startswith('-'):
                return None  # a script file, not text
            if 'c' in w[1:] and not w.startswith('--'):
                return rest[k + 1] if k + 1 < len(rest) else ''
        return None
    if POWERSHELL.fullmatch(program):
        for k, w in enumerate(rest):
            flag = w.lower()
            if flag in ('-c', '/c') or (len(flag) > 2 and '-command'.startswith(flag)):
                return ' '.join(rest[k + 1 :])
            if flag in ('-e', '-ec') or (len(flag) > 2 and '-encodedcommand'.startswith(flag)):
                try:
                    return base64.b64decode(rest[k + 1]).decode('utf-16-le')
                except Exception:
                    return ' '.join(rest[k + 1 :])
        return ' '.join(rest)  # Windows PowerShell runs its arguments as a command
    if CMD.fullmatch(program):
        for k, w in enumerate(rest):
            if w.lower() in ('/c', '/k', '/r'):
                return ' '.join(rest[k + 1 :])
    return None


def _find(cmd, ch, i):
    j = cmd.find(ch, i)
    return len(cmd) if j < 0 else j


def _ansi(text):
    escapes = {'n': '\n', 't': '\t', 'r': '\r', '\\': '\\', "'": "'", '"': '"'}
    return re.sub(r'\\(.)', lambda m: escapes.get(m[1], m[0]), text, flags=re.S)


def _sub_end(cmd, i):
    if cmd[i] == '`':
        j = i + 1
        while j < len(cmd) and cmd[j] != '`':
            j += 2 if cmd[j] == '\\' else 1
        return min(j, len(cmd))
    level, j, tags = 1, i + 2, []
    math = cmd.startswith('$((', i)  # `<<` there is a shift, not a heredoc
    while j < len(cmd):
        c = cmd[j]
        if c == '\\':
            j += 1
        elif c == '\n' and tags:  # heredoc bodies are text: a `'` or `)` in them means nothing
            k = j
            for tag in tags:
                stop, end = _body_end(cmd, k + 1, tag)
                if stop == len(cmd):
                    break
                k = end
            tags.clear()
            if k != j:
                j = k
                continue
        elif not math and (m := HEREDOC.match(cmd, j)) and not cmd.startswith('<<<', j):
            tags.append(_tag(m))
            j = m.end()
            continue
        elif c in '\'"':
            j = _find(cmd, c, j + 1)
        elif c == '(':
            level += 1
        elif c == ')':
            level -= 1
            if not level:
                return j
        j += 1
    return len(cmd)


def _sub_body(cmd, i, k):
    return cmd[i + 1 : k] if cmd[i] == '`' else cmd[i + 2 : k]


def _heredoc(cmd, i, m, program, nested):
    stop, after = _body_end(cmd, i, _tag(m))
    body = cmd[i:stop]
    if program and (SHELL.fullmatch(program[0]) or POWERSHELL.fullmatch(program[0])):
        nested(body)
    elif m[3] is not None:  # an unquoted WORD: `$( )` and backticks in the body run
        for s in re.finditer(r'\$\(|`', body):
            nested(_sub_body(body, s.start(), _sub_end(body, s.start())))
    return after


def _tag(m):
    return next(g for g in m.groups() if g is not None)


def _body_end(cmd, i, tag):
    end = re.compile(rf'^\t*{re.escape(tag)}[ \t]*$', re.M).search(cmd, i)
    return (end.start(), end.end()) if end else (len(cmd), len(cmd))
