// docs/ の md を HTML にし、index.html と合わせて dist/ に出力する。
import { cpSync, mkdirSync, readdirSync, readFileSync, rmSync, writeFileSync, existsSync } from 'node:fs'
import { dirname, join, relative } from 'node:path'
import { fileURLToPath } from 'node:url'
import GithubSlugger from 'github-slugger'
import { Marked } from 'marked'

const here = dirname(fileURLToPath(import.meta.url))
const docs = dirname(here)
const dist = join(here, 'dist')
const sections = ['requirements', 'tax', 'design']
const names = { requirements: '要件', tax: '税制', design: '設計' }

const escape = (s) => s.replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;')
const stripTags = (s) => s.replace(/<[^>]+>/g, '')
const unescape = (s) => s.replace(/&lt;/g, '<').replace(/&gt;/g, '>').replace(/&quot;/g, '"').replace(/&#39;/g, "'").replace(/&amp;/g, '&')

const pages = sections.flatMap((s) =>
  readdirSync(join(docs, s), { recursive: true }).filter((f) => f.endsWith('.md')).map((f) => join(s, f)))
const ids = new Map()
const links = []

function render(page) {
  const slugger = new GithubSlugger()
  const own = new Set()
  let title = page
  const marked = new Marked({
    renderer: {
      heading({ tokens, depth }) {
        const html = this.parser.parseInline(tokens)
        const text = unescape(stripTags(html))
        const id = slugger.slug(text)
        own.add(id)
        if (depth === 1) title = text
        return `<h${depth} id="${escape(id)}">${html}</h${depth}>\n`
      },
      link({ href, tokens }) {
        let to = href
        if (!/^[a-z]+:/i.test(href)) {
          const [path, hash = ''] = href.split('#')
          const target = path ? join(dirname(page), path) : page
          links.push({ page, target, hash: decodeURIComponent(hash) })
          to = path.replace(/\.md$/, '.html') + (hash ? `#${hash}` : '')
        }
        return `<a href="${escape(to)}">${this.parser.parseInline(tokens)}</a>`
      },
      image({ href, text }) {
        links.push({ page, target: join(dirname(page), href), hash: '' })
        return `<a class="shot" href="${escape(href)}"><img src="${escape(href)}" alt="${escape(text)}" loading="lazy"></a>`
      },
      code({ text, lang }) {
        return lang === 'mermaid'
          ? `<div class="scroll"><pre class="mermaid">${escape(text)}</pre></div>\n`
          : `<pre class="code"><code>${escape(text)}</code></pre>\n`
      },
      table(token) {
        const row = (cells, tag) => `<tr>${cells.map((c) => `<${tag}>${this.parser.parseInline(c.tokens)}</${tag}>`).join('')}</tr>`
        return `<div class="scroll"><table><thead>${row(token.header, 'th')}</thead><tbody>${token.rows.map((r) => row(r, 'td')).join('')}</tbody></table></div>\n`
      },
    },
  })
  const body = marked.parse(readFileSync(join(docs, page), 'utf8'))
  ids.set(page, own)
  const root = relative(dirname(page), '.') || '.'
  const section = page.split('/')[0]
  const nav = [`<a href="${root}/index.html">概要</a>`, ...sections.map((s) =>
    `<a href="${root}/${s}/README.html"${s === section ? ' aria-current="true"' : ''}>${names[s]}</a>`)].join('')
  const mermaid = body.includes('class="mermaid"')
    ? `<script src="${root}/mermaid.min.js"></script><script>mermaid.initialize({startOnLoad:true,theme:'neutral'})</script>` : ''
  const out = join(dist, page.replace(/\.md$/, '.html'))
  mkdirSync(dirname(out), { recursive: true })
  writeFileSync(out, `<!doctype html><html lang="ja"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>${escape(title)}</title><link rel="stylesheet" href="${root}/style.css"></head><body><nav>${nav}</nav><main>${body}</main>${mermaid}</body></html>`)
}

rmSync(dist, { recursive: true, force: true })
mkdirSync(dist)
pages.forEach(render)
for (const f of ['index.html', 'style.css']) cpSync(join(here, f), join(dist, f))
cpSync(join(docs, 'design/screens/images'), join(dist, 'design/screens/images'), { recursive: true })
cpSync(join(here, 'node_modules/mermaid/dist/mermaid.min.js'), join(dist, 'mermaid.min.js'))

const broken = links.filter(({ target, hash }) =>
  target.endsWith('.md') ? !ids.has(target) || (hash && !ids.get(target).has(hash)) : !existsSync(join(docs, target)))
for (const m of readFileSync(join(here, 'index.html'), 'utf8').matchAll(/href="([^"#:]+\.html)(?:#([^"]+))?"/g)) {
  if (m[1] === 'index.html') continue
  const target = m[1].replace(/\.html$/, '.md')
  if (!ids.has(target) || (m[2] && !ids.get(target).has(decodeURIComponent(m[2])))) broken.push({ page: 'index.html', target, hash: m[2] })
}
console.log(`${pages.length} pages, ${links.length} links, ${broken.length} broken`)
broken.forEach((b) => console.log(`${b.page} -> ${b.target}${b.hash ? '#' + b.hash : ''}`))
process.exitCode = broken.length ? 1 : 0
