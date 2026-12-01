import re
from fastcore.foundation import L, star
from fastcore.xml import A, Div, Img, P, Safe, to_xml


def img(fname, cls=None, height=None, relative=None, link=False, **kwargs):
    src = f'images/{fname}'
    attrs = dict(src=src, **kwargs)
    if cls: attrs['cls'] = cls
    style = [f'height: {height}px'] if height else []
    if relative: style.append(f'position: relative; {relative[0]}: {relative[1]}px')
    if style: attrs['style'] = '; '.join(style)
    el = Img(**attrs)
    return A(el, href=src) if link else el


industries = L(('netflix.svg', dict(height=26, relative=('top', 1))),
    ('transform.svg', dict(height=26, relative=('bottom', 1))),
    ('outerbounds.svg', dict(height=26, relative=('bottom', 1))),
    ('novetta.svg', dict(height=30, relative=('top', 1))),
    ('amd.svg', dict(height=22)),
    ('overstory.png', dict(height=26)),
    ('bom.png', dict(height=46)),
    ('lyft.svg', dict(height=34)))

features = L(('docs', 'Built-in static sites, blogs, RSS feeds, Pagefind search, and Markdown/LLM docs — zero Quarto required'),
    ('testing', 'One test command (`ship-test`) for notebook lessons, literate `.py` docstrings, and pytest, plus GitHub Actions CI'),
    ('packaging', 'Local PyPI releases with `uv`, tag-triggered CI releases for Rust, Zig, and npm, and GitHub Pages deployment'),
    ('vscode', 'Mix plain `.py` modules, notebooks, Markdown, and `.qmd` freely, with two-way sync to your favourite editor'),
    ('jupyter', 'Write prose, code, and tests in notebooks or `.py` docstrings — zero Jupyter server required for docs or tests'),
    ('git', 'Git-friendly notebooks with clean diffs, human-readable merge conflict resolution, and stripped metadata noise'))

testms = L(('chris-lattner.png', 'Chris Lattner', 'Inventor of Swift and LLVM', 'I really do think [nbdev] is a huge step forward for programming environments.'),
    ('fernando-pérez.jpeg', 'Fernando Pérez', 'Creator of Jupyter', '[nbdev] should be celebrated and used a lot more — I have kept a tab with your original nbdev blog post open for months in Chrome because of how often I refer to it and point others to this work.'),
    ('david-berg.jpeg', 'David Berg', 'Software Engineer, Netflix', 'Prior to using nbdev, documentation was the most cumbersome aspect of our software development process… Using nbdev allows us to spend more time creating rich prose around the many code snippets guaranteeing the whole experience is robust.<br><br>nbdev has turned what was once a chore into a natural extension of the notebook-based testing we were already doing.'),
    ('erik-gaasedelen.jpeg', 'Erik Gaasedelen', 'Software Engineer, Lyft', 'I use this in production at my company. It’s an awesome tool… nbdev streamlines everything so I can write docs, tests, and code all in one place… The packaging is also really well thought out.<br><br>From my point of view it is close to a Pareto improvement over traditional Python library development.'),
    ('roxanna-pourzand.jpeg', 'Roxanna Pourzand', 'Product Manager, Transform', 'We’re so excited about using nbdev. Our product is technical so our resulting documentation includes a lot of code-based examples. Before nbdev, we had no way of maintaining our code examples and ensuring that it was up-to-date for both command inputs and outputs. It was all manual. With nbdev, we now have this under control in a sustainable way. Since we’ve deployed these docs, we also had a situation where we were able to identify a bug in one of our interfaces, which we found by seeing the error that was output in the documentation.'),
    ('hugo-bowne-anderson.jpeg', 'Hugo Bowne-Anderson', 'Head of Developer Relations, Outerbounds', 'Nbdev has transformed the way we write documentation. Gone are the days of worrying about broken code examples when our API changes or due to human errors associated with copying & pasting code into markdown files. The authoring experience of nbdev is also powerful, allowing us to write prose and live code in a unified interface, which allows more experimentation with technical content. On top of this,  nbdev allows us to include unit tests in our documentation which mitigates the burden of maintaining the docs over time.'))


def _code_inline(s): return Safe(re.sub(r'`([^`]+)`', r'<code>\1</code>', s))
def feature(im, desc): return Div(img(f'{im}.svg'), P(_code_inline(desc)), cls='feature')

def testm(im, nm, detl, txt):
    return Div(img(im, link=True), P(nm, cls='testimonial-name'),
        P(detl, cls='testimonial-role'), P(Safe(txt), cls='testimonial-quote'), cls='testimonial')

def industry_grid(): return to_xml(Div(*(img(im, **kw) for im, kw in industries), cls='industry-grid'), indent=False)
def feature_grid(): return to_xml(Div(*features.map(star(feature)), cls='feature-grid'), indent=False)
def testimonial_grid(): return to_xml(Div(*testms.map(star(testm)), cls='content-block testimonial-grid'), indent=False)
