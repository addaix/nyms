# nyms.markdown

Where a Markdown text holds links, and the YAML at its top.

A folder run ([`nyms.tree`](nyms.tree.html.md#module-nyms.tree)) reads a Markdown file as text, which misses two things: a
name in a path or a URL is written as in a file name (`scans/hans-jensen_cpr.png`,
`Hans%20Jensen.pdf`), and a quoted value of the YAML at the top may be escaped.
[`link_targets()`](#nyms.markdown.link_targets) finds the first, for the rule of file names; [`front_matter()`](#nyms.markdown.front_matter)
the second, for the rule of YAML files. No parser and no dependency: a word with a `/` in it
counts too, wherever it stands (a path in a code block), and so does what only looks like a
link, since [`nyms.tree`](nyms.tree.html.md#module-nyms.tree) can undo whatever it does in one.

```pycon
>>> text = "![scan](scans/Hans_Jensen.png 'a title') and <https://example.com/hans-jensen>"
>>> [text[a:b] for a, b, _ in link_targets(text)]
['scans/Hans_Jensen.png', 'https://example.com/hans-jensen']
```

### Module Attributes

| [`MAX_TARGET_CHARS`](#nyms.markdown.MAX_TARGET_CHARS)   | a longer one is text to `_inline()`                                |
|---------------------------------------------------------------------|--------------------------------------------------------------------|
| [`MAX_PARENTHESES`](#nyms.markdown.MAX_PARENTHESES)    | parentheses open at once in a target, as strict readers count them |

### Functions

| [`front_matter`](#nyms.markdown.front_matter)(text)   | The YAML between `---` lines at the top of *text*, or `""`.                                                                                                                                                          |
|-----------------------------------------------------------------------|----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| [`link_targets`](#nyms.markdown.link_targets)(text)   | `(start, end, may hold spaces)` of every link target in *text*, in order and apart: inline links and images, link definitions, wiki links, `src` and `href`, code spans of one word, and URLs and paths in the text. |

### nyms.markdown.MAX_PARENTHESES *= 32*

parentheses open at once in a target, as strict readers count them

### nyms.markdown.MAX_TARGET_CHARS *= 4096*

a longer one is text to `_inline()`

* **Type:**
  the longest inline target looked for

### nyms.markdown.front_matter(text)

The YAML between `---` lines at the top of *text*, or `""`.

```pycon
>>> front_matter("---\ntitle: x\n---\nText"), front_matter("Text")
('title: x\n', '')
```

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)

### nyms.markdown.link_targets(text)

`(start, end, may hold spaces)` of every link target in *text*, in order and apart:
inline links and images, link definitions, wiki links, `src` and `href`, code spans of one
word, and URLs and paths in the text.

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`tuple`](https://docs.python.org/3/builtins/stdtypes.html#tuple)[[`int`](https://docs.python.org/3/builtins/functions.html#int), [`int`](https://docs.python.org/3/builtins/functions.html#int), [`bool`](https://docs.python.org/3/builtins/functions.html#bool)]]
