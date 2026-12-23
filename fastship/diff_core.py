"Word-level terminal diffs of plain text, shared by file and notebook rendering."

from fastcore.diff import diff_lines
from fastcore.utils import *

__all__ = ['MAXLEN', 'truncate', 'render_line', 'render_source_diff', 'render_file_diff']

MAXLEN = 180 # Most visible characters per displayed line; 0 means unlimited
_dcolors = {'## …':'\x1b[34m', '# ':'\x1b[1;7m', '#':'\x1b[1m', '-':'\x1b[31m', '+':'\x1b[32m', '@':'\x1b[36m'}
_wcolors = {'-':'\x1b[31;9m', '+':'\x1b[32m'}
_wmarks = {'-':('[-','-]'), '+':('{+','+}')}


def truncate(s, maxlen):
    "Cut `s` to `maxlen`, marking the number of omitted characters; 0 means unlimited."
    if not maxlen or len(s)<=maxlen: return s
    return truncstr(s, maxlen, suf=lambda n: f'…[{humanize(n)}]')[:maxlen]


def render_line(
    line, # A display line, including its diff or heading marker
    maxlen=MAXLEN, # Maximum visible length; 0 means unlimited
    color=False # Add ANSI colors?
):
    "Truncate and optionally color a line by its leading display marker."
    line = truncate(line, maxlen)
    c = next((v for k,v in _dcolors.items() if line.startswith(k)), '') if color else ''
    return f'{c}{line}\x1b[0m' if c else line


def _render_spans(spans, maxlen, color):
    if spans[-1][1]=='\n': spans = spans[:-1]  # The missing-newline notice follows the diff.
    def wrappers(k): return 0 if color or k==' ' else sum(map(len, _wmarks[k]))
    def width(group): return sum(len(t) + wrappers(k) for k,t in group)
    total = sum(len(t) for _,t in spans)
    full = width(spans)
    head,start,room = '!',0,full
    if maxlen and full+1 > maxlen:
        # Reserve space for both omission counts and the first change before including any context.
        mark = len(f'…[{total}]')
        if spans[0][0]==' ':
            change = width(itertools.takewhile(lambda o: o[0]!=' ', spans[1:]))
            keep = min(20, maxlen//4, max(0, maxlen-1-2*mark-change))
            start = max(0, len(spans[0][1])-keep)
            if start: head += f'…[{start}]'
        room = maxlen-len(head)
        if full-start > room: room -= mark
        if room<=0: return truncate(f'{head}…[{total-start}]', maxlen)
    parts,end = [head],start
    for k,t in spans:
        t,start = t[start:],0
        if not t: continue
        room -= wrappers(k)
        if room<=0: break
        t = t[:room]
        room -= len(t)
        end += len(t)
        if k==' ': parts.append(t)
        elif color: parts.append(f'{_wcolors[k]}{t}\x1b[0m')
        else: parts.append(_wmarks[k][0]+t+_wmarks[k][1])
    if end<total: parts.append(f'…[{total-end}]')
    return ''.join(parts)


def render_source_diff(
    old_source, # Original source string
    new_source, # New source string
    maxlen=MAXLEN, # Maximum visible length; 0 means unlimited
    color=False, # Add ANSI colors instead of [-removed-]/{+added+} markers?
    context=3, # Unchanged lines shown either side of a change
    final_newline=True # Distinguish a missing final newline (unnecessary for notebook cells)?
):
    "Render source changes, cropping long word-diff lines around the first change."
    rows = diff_lines(old_source, new_source, context=context, final_newline=final_newline)
    if not rows: return ''
    res = [_render_spans(spans, maxlen, color) if kind=='!' else render_line(kind+spans[0][1], maxlen, color)
        for kind,spans in rows]
    if final_newline:
        for name,text in (('old',old_source), ('new',new_source)):
            if text and not text.endswith('\n'): res.append(render_line(fr'\ No newline at end of {name} file', maxlen, color))
    return '\n'.join(res)


def render_file_diff(
    old_file, # Path to original file (or `/dev/null`)
    new_file, # Path to new file (or `/dev/null`)
    maxlen=MAXLEN, # Maximum visible length; 0 means unlimited
    color=False, # Add ANSI colors instead of [-removed-]/{+added+} markers?
    context=3 # Unchanged lines shown either side of a change
):
    "Render diff between two files, skipping identical content and reporting binary files."
    old,new = Path(old_file).read_bytes(),Path(new_file).read_bytes()
    if old==new: return ''
    if b'\0' in old or b'\0' in new: return 'Binary files differ'
    try: return render_source_diff(old.decode('utf-8'), new.decode('utf-8'), maxlen=maxlen, color=color, context=context)
    except UnicodeDecodeError: return 'Binary files differ'
