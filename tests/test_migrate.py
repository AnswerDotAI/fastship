import tomllib, yaml
import pytest
from fastgit import Git
from fastcore.nbio import mk_cell, new_nb, read_nb, write_nb
from fastcore.xtras import frontmatter
from fastship.config import parse_ship_cfg
from fastship.migrate import (_find_proj, convert_quarto_nb, migrate_md_file, migrate_quarto,
    migrate_quarto_source, parse_quarto_config, repl_callout_titles, repl_content_visible, repl_frontmatter_keys)

def test_content_visible_and_callouts():
    fenced = '```markdown\n::: {.content-visible when-format="html"}\nExample\n:::\n```'
    assert repl_content_visible(fenced) == fenced
    nested = '::: {.content-visible when-format="html"}\n::: {.callout-note title="Hi"}\n\nBody\n:::\n:::'
    assert repl_callout_titles(repl_content_visible(nested)) == '{{#html}}\n::: {.callout-note}\n## Hi\n\nBody\n:::\n{{/html}}'
    nested_cv = ':::: {.content-visible when-format="html"}\n::: {.content-visible unless-format="md" .box}\nInner\n:::\n::::'
    assert repl_content_visible(nested_cv) == '{{#html}}\n{{^md}}\n::: {.box}\nInner\n:::\n{{/md}}\n{{/html}}'
    assert repl_content_visible('::: {.content-visible when-format=gfm}\nReadme\n:::\n') == '{{#md}}\nReadme\n{{/md}}\n'
    has_hdr = '::: {.callout-note title="Skip"}\n## Existing\n\nBody\n:::'
    assert repl_callout_titles(has_hdr) == has_hdr

def test_convert_quarto_nb_and_str_paths(tmp_path, capsys):
    post = new_nb([mk_cell('---\ntitle: Post\nsubtitle: Sub\n---', 'raw'), mk_cell('Text.', 'markdown')])
    assert convert_quarto_nb(post, [repl_frontmatter_keys], 'post.ipynb')
    assert post.cells[0].cell_type == 'markdown'
    assert frontmatter(post.cells[0].source)[0] == dict(title='Post', description='Sub')
    assert 'converted raw frontmatter cell' in capsys.readouterr().out

    md = tmp_path/'note.md'
    md.write_text('---\nsubtitle: Dash — test\n---\n\nHi\n', encoding='utf-8')
    migrate_md_file(str(md), [repl_frontmatter_keys])
    assert frontmatter(md.read_text(encoding='utf-8'))[0]['description'] == 'Dash — test'

    nb_p = tmp_path/'p.ipynb'
    write_nb(new_nb([mk_cell('---\nsubtitle: NB\n---', 'raw')]), nb_p)
    migrate_quarto_source(str(nb_p), [repl_frontmatter_keys])
    assert read_nb(nb_p).cells[0].cell_type == 'markdown'

def test_migrate_quarto_site(tmp_path):
    root = tmp_path/'docs'
    root.mkdir()
    Git(root, raise_exc=True).init()
    (root/'.gitignore').write_text('draft.qmd')
    (root/'draft.qmd').write_text('# Draft')
    (root/'_quarto.yml').write_text('project:\n  output-dir: ../_site\nwebsite:\n  title: Demo\n', encoding='utf-8')
    embed = '<center>\n<blockquote>Post</blockquote>\n<script src="feed.js"></script>\n</center>'
    example = '```html\n<iframe src="guide.qmd"></iframe>\n```\n\n```{=html}\n<video src="demo.mp4"></video>\n```'
    (root/'guide.qmd').write_text("""---
subtitle: A guide
aliases: [/old/path, /kept/, /explicit.html]
---

[Notebook](index.ipynb)

::: {.content-visible when-format="html"}
Web note
:::

::: {.callout-note title="Heads up"}
Check links.
:::

```{mermaid}
graph TD
    A-->B
```
""" + f'\n{embed}\n\n{example}\n', encoding='utf-8')
    (root/'exec.qmd').write_text('::: {.callout-note}\n```{python}\n1 + 1\n```\n:::\n', encoding='utf-8')
    code = mk_cell('raise RuntimeError("do not run")')
    code.outputs = [dict(output_type='stream', name='stdout', text='Saved result\n')]
    write_nb(new_nb([mk_cell('See [Guide](guide.qmd) and [API](api.html.md)', 'markdown'), code]), root/'index.ipynb')

    assert migrate_quarto(root) == {root/'guide.qmd': root/'guide.md'}
    assert (root/'exec.qmd').exists()
    guide = (root/'guide.md').read_text(encoding='utf-8')
    assert frontmatter(guide)[0]['description'] == 'A guide'
    assert '{{#html}}\nWeb note\n{{/html}}' in guide and '## Heads up\n\nCheck links.' in guide
    assert frontmatter(guide)[0]['aliases'] == ['/old/path/', '/kept/', '/explicit.html']
    assert '```mermaid\ngraph TD\n    A-->B\n```' in guide
    assert f'```{{=html}}\n{embed}\n```' in guide and example in guide

    migrated = read_nb(root/'index.ipynb')
    assert migrated.cells[0].source == 'See [Guide](guide.md) and [API](api.md)'
    assert migrated.cells[1].source == code.source and migrated.cells[1].outputs == code.outputs

    before = (root/'ship.toml').read_text(encoding='utf-8')
    cfg = tomllib.loads(before)
    assert cfg['title'] == 'Demo' and cfg['output'] == '../_site'
    assert migrate_quarto(root) == {} and (root/'ship.toml').read_text(encoding='utf-8') == before
    assert (root/'guide.md').read_text(encoding='utf-8') == guide

def test_migrate_extra_moves_and_collisions(tmp_path):
    manifest = tmp_path/'pyproject.toml'
    manifest.write_text('[tool.fastship]\ntitle="Keep me"\n', encoding='utf-8')
    old, new = tmp_path/'old.bin', tmp_path/'new.bin'
    old.write_bytes(b'opaque payload')
    new.touch()
    (tmp_path/'guide.qmd').write_text('[Asset](old.bin)', encoding='utf-8')
    with pytest.raises(FileExistsError): migrate_quarto(tmp_path, extra_moves={old: new})
    with pytest.raises(FileExistsError): migrate_quarto(tmp_path, extra_moves={old: tmp_path/'..'/tmp_path.name/'guide.md'})
    assert (tmp_path/'guide.qmd').read_text(encoding='utf-8') == '[Asset](old.bin)'
    new.unlink()
    moves = migrate_quarto(tmp_path, extra_moves={old: new})
    assert moves[old] == new and new.read_bytes() == b'opaque payload'
    assert (tmp_path/'guide.md').read_text(encoding='utf-8') == '[Asset](new.bin)'
    assert not (tmp_path/'ship.toml').exists() and manifest.read_toml()['tool']['fastship']['title'] == 'Keep me'

    col = tmp_path/'col'
    col.mkdir()
    for fn in ('_quarto.yml', 'page.qmd', 'page.md'): (col/fn).touch()
    with pytest.raises(FileExistsError, match='page.md'): migrate_quarto(col)

def test_migrate_invalid_config_fails_before_changes(tmp_path):
    bad = tmp_path/'bad_yaml'
    bad.mkdir()
    (bad/'guide.qmd').write_text('# Guide', encoding='utf-8')
    (bad/'_quarto.yml').write_text('website: [invalid', encoding='utf-8')
    with pytest.raises(yaml.YAMLError): migrate_quarto(bad)
    assert (bad/'guide.qmd').exists() and not (bad/'guide.md').exists()

    for invalid in ('[]', 'false', '0'):
        with pytest.raises(ValueError): parse_ship_cfg(invalid)
        with pytest.raises(ValueError, match='mapping'): parse_quarto_config(invalid)
    nbs = tmp_path/'non_map'
    nbs.mkdir()
    (nbs/'guide.qmd').write_text('# Guide', encoding='utf-8')
    (nbs/'_quarto.yml').write_text('website:\n  title: Demo\n', encoding='utf-8')
    (nbs/'ship.toml').write_text('[]', encoding='utf-8')
    with pytest.raises(ValueError): migrate_quarto(nbs)
    assert (nbs/'guide.qmd').exists() and (nbs/'_quarto.yml').exists()
    (nbs/'ship.toml').unlink()
    (nbs/'_quarto.yml').write_text('[]', encoding='utf-8')
    with pytest.raises(ValueError, match='mapping'): migrate_quarto(nbs)
    assert (nbs/'guide.qmd').exists() and not (nbs/'guide.md').exists()

def _check_nbdev_layout(base, name, rel):
    pkg, src = base/name, base/name/rel
    src.mkdir(parents=True)
    manifest = pkg/'pyproject.toml'
    manifest.write_text(f'[tool.nbdev]\nnbs_path="{rel}"\n[project.entry-points.nbdev]\ncustom="pkg.links:d"\n', encoding='utf-8')
    (src/'_quarto.yml').write_text('website:\n  title: Demo\n', encoding='utf-8')
    guide, existing = src/'guide.qmd', src/'ship.toml'
    guide.write_text('# Guide', encoding='utf-8')
    existing.write_text('title = "keep"', encoding='utf-8')
    with pytest.raises(FileExistsError): migrate_quarto(pkg)
    assert existing.read_text(encoding='utf-8') == 'title = "keep"' and guide.exists() and 'nbdev' in manifest.read_toml()['tool']
    existing.unlink()
    assert migrate_quarto(pkg) == {guide: src/'guide.md'}
    data = manifest.read_toml()
    assert data['tool']['fastship']['ship-path'] == rel and data['tool']['fastship']['title'] == 'Demo'
    assert data['project']['entry-points']['fastship']['custom'] == 'pkg.links:d' and 'nbdev' not in data['tool']
    assert migrate_quarto(pkg) == {} and not existing.exists()

def test_migrate_nbdev_and_flat_root_guard(tmp_path):
    base = tmp_path.resolve()
    (base/'pyproject.toml').write_text('[project]\nname="ws"\n[tool.uv.workspace]\nmembers=["*"]\n', encoding='utf-8')
    blog = base/'blog'
    blog.mkdir()
    assert _find_proj(blog) is None
    for name, rel in (('flat', '.'), ('nested', 'nbs')): _check_nbdev_layout(base, name, rel)

    flat_sub = base/'flat_with_docs'
    (flat_sub/'docs').mkdir(parents=True)
    (flat_sub/'pyproject.toml').write_text('[project]\nname="app"\n', encoding='utf-8')
    (flat_sub/'_quarto.yml').write_text('website:\n  title: Root\n', encoding='utf-8')
    (flat_sub/'root.qmd').write_text('# Root', encoding='utf-8')
    (flat_sub/'docs'/'_quarto.yml').write_text('website:\n  title: Sub\n', encoding='utf-8')
    (flat_sub/'docs'/'sub.qmd').write_text('# Sub', encoding='utf-8')
    assert migrate_quarto(flat_sub) == {flat_sub/'root.qmd': flat_sub/'root.md', flat_sub/'docs'/'sub.qmd': flat_sub/'docs'/'sub.md'}
    assert (flat_sub/'ship.toml').is_file() and tomllib.loads((flat_sub/'ship.toml').read_text(encoding='utf-8'))['title'] == 'Root'
