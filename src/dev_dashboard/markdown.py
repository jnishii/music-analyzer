"""Markdown の簡単な変換(見出し・表・リスト・引用・コード・段落と、行の中のコード・太字・リンク)

docs/ の文書を画面で読むためだけのもの。HTML はすべて文字として扱う(文書の中の HTML は効かない)。
リンクは link(target) が返す値で置き換える: ('doc', 文書のパス, 見出しの ID) ならアプリの中で開くリンク、
('url', URL) なら外へのリンク、None なら文字だけ(docs の外のファイルなど)。
"""
import html
import re

# リンク先は URL・#見出し・英数字のパスだけ(「[−0.45, −0.10](弱く支持)」のような区間の書き方をリンクと読まない)
LINK = re.compile(r'\[([^\]]*)\]\(((?:[a-z]+:|#)[^)\s]*|[\w./\-]*[A-Za-z][\w./\-]*(?:#[^)\s]*)?)\)', re.ASCII)
LIST_ITEM = re.compile(r'^(\s*)([-*]|\d+\.)\s+(.*)$')
HEADING = re.compile(r'^(#{1,6})\s+(.*?)\s*#*\s*$')


def slug(text):
    """見出しの ID(画面の中でその見出しへ移るため)。リンクの書式と記号を除き、空白は -"""
    t = LINK.sub(r'\1', text)
    t = re.sub(r'[`*]', '', t).strip().lower()
    return re.sub(r'\s+', '-', t)


def split_row(line):
    """表の行 | a | b | -> ['a', 'b'](\\| は区切りにしない)"""
    s = line.strip()
    if s.startswith('|'):
        s = s[1:]
    if s.endswith('|') and not s.endswith('\\|'):
        s = s[:-1]
    return [c.strip().replace('\\|', '|') for c in re.split(r'(?<!\\)\|', s)]


def is_table_sep(line):
    return bool(re.fullmatch(r'\s*\|?\s*:?-{3,}:?\s*(\|\s*:?-{3,}:?\s*)*\|?\s*', line))


def inline(text, link=None):
    """行の中の書式。`コード` の中は変換しない"""
    out = []
    for i, part in enumerate(re.split(r'(`[^`]*`)', text)):
        if i % 2:
            out.append('<code>' + html.escape(part[1:-1]) + '</code>')
            continue
        pos, buf = 0, []
        for m in LINK.finditer(part):
            buf.append(_plain(part[pos:m.start()]))
            label, target = _plain(m.group(1)), m.group(2)
            r = link(target) if link else None
            if r and r[0] == 'doc':
                href = '#doc/' + r[1] + ('#' + r[2] if r[2] else '')
                buf.append(f'<a href="{html.escape(href)}" data-doc="{html.escape(r[1])}">{label}</a>')
            elif r and r[0] == 'url':
                buf.append(f'<a href="{html.escape(r[1])}" target="_blank" rel="noopener">{label}</a>')
            else:
                buf.append(f'<span class="deadlink" title="{html.escape(target)}">{label}</span>')
            pos = m.end()
        buf.append(_plain(part[pos:]))
        out.append(''.join(buf))
    return ''.join(out)


def _plain(s):
    s = html.escape(s, quote=False)
    return re.sub(r'\*\*(.+?)\*\*', r'<b>\1</b>', s)


def table_html(header, rows, link=None):
    th = ''.join(f'<th>{inline(c, link)}</th>' for c in header)
    body = ''.join('<tr>' + ''.join(f'<td>{inline(c, link)}</td>' for c in r) + '</tr>' for r in rows)
    return f'<table class="md"><thead><tr>{th}</tr></thead><tbody>{body}</tbody></table>'


def to_html(text, link=None):
    lines = text.split('\n')
    out, i, n = [], 0, len(lines)
    while i < n:
        line = lines[i]
        if not line.strip():
            i += 1
            continue
        if line.lstrip().startswith('```'):
            j = i + 1
            while j < n and not lines[j].lstrip().startswith('```'):
                j += 1
            out.append('<pre><code>' + html.escape('\n'.join(lines[i + 1:j])) + '</code></pre>')
            i = j + 1
            continue
        m = HEADING.match(line)
        if m:
            k = len(m.group(1))
            out.append(f'<h{k} id="{html.escape(slug(m.group(2)))}">{inline(m.group(2), link)}</h{k}>')
            i += 1
            continue
        if re.fullmatch(r'\s*(-{3,}|\*{3,})\s*', line):
            out.append('<hr>')
            i += 1
            continue
        if line.lstrip().startswith('|') and i + 1 < n and is_table_sep(lines[i + 1]):
            header = split_row(line)
            j, rows = i + 2, []
            while j < n and lines[j].lstrip().startswith('|'):
                rows.append(split_row(lines[j]))
                j += 1
            out.append(table_html(header, rows, link))
            i = j
            continue
        if line.lstrip().startswith('>'):
            j, buf = i, []
            while j < n and lines[j].lstrip().startswith('>'):
                buf.append(lines[j].lstrip()[1:].lstrip())
                j += 1
            out.append('<blockquote>' + to_html('\n'.join(buf), link) + '</blockquote>')
            i = j
            continue
        if LIST_ITEM.match(line):
            j = i
            while j < n and lines[j].strip() and (LIST_ITEM.match(lines[j]) or lines[j][:1] in ' \t'):
                j += 1
            out.append(_list_html(lines[i:j], link))
            i = j
            continue
        j, buf = i, []
        while j < n and lines[j].strip() and not (HEADING.match(lines[j]) or LIST_ITEM.match(lines[j])
                                                  or lines[j].lstrip().startswith(('|', '>', '```'))):
            buf.append(lines[j].strip())
            j += 1
        out.append('<p>' + inline(' '.join(buf), link) + '</p>')
        i = max(j, i + 1)
    return '\n'.join(out)


def _list_html(lines, link):
    """入れ子のリスト。字下げが深くなれば子、続きの行は直前の項目に足す"""
    items = []   # [(字下げ, 番号付きか, 本文)]
    for line in lines:
        m = LIST_ITEM.match(line)
        if m:
            items.append([len(m.group(1).expandtabs(4)), m.group(2)[0].isdigit(), m.group(3)])
        elif items:
            items[-1][2] += ' ' + line.strip()
    out, stack = [], []   # stack: [(字下げ, タグ)]
    for ind, ordered, body in items:
        while stack and ind < stack[-1][0]:
            out.append(f'</li></{stack.pop()[1]}>')
        if not stack or ind > stack[-1][0]:
            tag = 'ol' if ordered else 'ul'
            stack.append((ind, tag))
            out.append(f'<{tag}><li>')
        else:
            out.append('</li><li>')
        out.append(inline(body, link))
    while stack:
        out.append(f'</li></{stack.pop()[1]}>')
    return ''.join(out)
