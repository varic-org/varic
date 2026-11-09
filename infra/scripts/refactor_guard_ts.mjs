#!/usr/bin/env node
/**
 * Prove a TypeScript/TSX file split moved code without changing it.
 *
 * The Python half of this pair is `refactor_guard.py`. TypeScript needs its own,
 * because the one thing that must never be used here is a regular expression:
 * splitting `devtoolsService.ts` by pattern-matching `export type ...` produced
 * **69 exported types from an original 66** — three silently duplicated — and
 * dropped an import. Typecheck happened to catch it. That is luck, not method.
 *
 * This uses the TypeScript compiler API — the same parser `tsc` itself runs, and
 * already present in node_modules, so nothing new is added to the dependency tree.
 *
 *   node infra/scripts/refactor_guard_ts.mjs capture --out /tmp/sig.json src/services/devtoolsService.ts
 *   node infra/scripts/refactor_guard_ts.mjs verify  --sig /tmp/sig.json src/services/
 *
 * Comparison is structural: each declaration is keyed by name and hashed from the
 * printer's re-emission of its AST node, so reindenting, reordering and comment
 * changes are invisible while a changed body is not.
 *
 * Verdicts:
 *   MISSING     a declaration that existed before and is now nowhere.
 *   CHANGED     a body that differs — a split must not edit.
 *   DUPLICATED  the same declaration in two files. The 69-from-66 failure.
 *   UNEXPORTED  it survived, but stopped being exported — invisible to a census
 *               that only counts declarations, and a hard error at every import site.
 */

import fs from 'node:fs'
import path from 'node:path'
import crypto from 'node:crypto'
import { createRequire } from 'node:module'

const require = createRequire(import.meta.url)
const ts = require('typescript')

const SKIP = new Set(['node_modules', 'dist', 'build', '.git', '.claude', 'coverage'])
const EXTS = new Set(['.ts', '.tsx'])

function walk(target, out = []) {
  const stat = fs.statSync(target)
  if (stat.isFile()) {
    if (EXTS.has(path.extname(target))) out.push(target)
    return out
  }
  for (const entry of fs.readdirSync(target)) {
    if (SKIP.has(entry)) continue
    walk(path.join(target, entry), out)
  }
  return out
}

const printer = ts.createPrinter({ removeComments: true, omitTrailingSemicolon: false })

function bareFingerprint(node, source) {
  // The same fingerprint with the `export` modifier stripped, so "identical body,
  // export keyword gone" can be reported as UNEXPORTED rather than lumped in with
  // arbitrary edits. It survives, it is byte-identical, and every import site is
  // broken — a declaration census alone cannot see that.
  const text = printer
    .printNode(ts.EmitHint.Unspecified, node, source)
    .replace(/^\s*export\s+/, '')
  return crypto.createHash('sha256').update(text).digest('hex').slice(0, 16)
}

function fingerprint(node, source) {
  // Re-emit through the printer rather than slicing source text: that normalises
  // whitespace and strips comments, so a moved declaration hashes identically no
  // matter how the new file is formatted.
  const text = printer.printNode(ts.EmitHint.Unspecified, node, source)
  return crypto.createHash('sha256').update(text).digest('hex').slice(0, 16)
}

function isExported(node) {
  const mods = ts.canHaveModifiers(node) ? ts.getModifiers(node) : undefined
  return !!mods?.some((m) => m.kind === ts.SyntaxKind.ExportKeyword)
}

/** Every top-level declaration, by name. Variable statements contribute one entry
 *  per declared name — `export const a = 1, b = 2` is two declarations, and a
 *  split that drops one of them must not read as a single intact statement. */
function declarations(source) {
  const found = []
  for (const node of source.statements) {
    const exported = isExported(node)
    if (
      ts.isFunctionDeclaration(node) ||
      ts.isClassDeclaration(node) ||
      ts.isInterfaceDeclaration(node) ||
      ts.isTypeAliasDeclaration(node) ||
      ts.isEnumDeclaration(node)
    ) {
      if (node.name) found.push({ name: node.name.text, node, exported })
    } else if (ts.isVariableStatement(node)) {
      for (const decl of node.declarationList.declarations) {
        if (ts.isIdentifier(decl.name)) {
          found.push({ name: decl.name.text, node: decl, exported })
        }
      }
    }
  }
  return found
}

function parse(file) {
  const text = fs.readFileSync(file, 'utf8')
  return ts.createSourceFile(file, text, ts.ScriptTarget.Latest, true,
    file.endsWith('.tsx') ? ts.ScriptKind.TSX : ts.ScriptKind.TS)
}

function collect(paths) {
  const files = paths.flatMap((p) => walk(p))
  const index = new Map()
  for (const file of files) {
    const source = parse(file)
    for (const { name, node, exported } of declarations(source)) {
      if (!index.has(name)) index.set(name, { files: [], hashes: [], bare: [], exported: [] })
      const slot = index.get(name)
      slot.files.push(file)
      slot.hashes.push(fingerprint(node, source))
      slot.bare.push(bareFingerprint(node, source))
      slot.exported.push(exported)
    }
  }
  return { files, index }
}

function capture(paths, out) {
  const { files, index } = collect(paths)
  if (!files.length) {
    console.error('nothing to capture — no .ts/.tsx files matched')
    return 2
  }
  const defs = {}
  for (const [name, slot] of index) {
    defs[name] = {
      hash: slot.hashes[0],
      bare: slot.bare[0],
      exported: slot.exported[0],
      files: slot.files,
    }
  }
  fs.writeFileSync(out, JSON.stringify({ files, defs }, null, 1))
  console.log(`captured ${Object.keys(defs).length} declarations from ${files.length} file(s) -> ${out}`)
  return 0
}

function verify(sigPath, paths) {
  const sig = JSON.parse(fs.readFileSync(sigPath, 'utf8'))
  const { index } = collect(paths)

  const missing = []
  const changed = []
  const duplicated = {}
  const unexported = []

  for (const [name, old] of Object.entries(sig.defs)) {
    const hits = index.get(name)
    if (!hits) {
      missing.push(name)
      continue
    }
    const exact = hits.files.filter((_, i) => hits.hashes[i] === old.hash)
    if (!exact.length) {
      // Same code, export keyword gone: report what actually happened.
      const sameBody = hits.bare.some((b, i) => b === old.bare && !hits.exported[i])
      if (old.exported && sameBody) unexported.push(name)
      else changed.push(name)
      continue
    }
    if (exact.length > 1) duplicated[name] = exact
    if (old.exported && !hits.exported.some((e, i) => e && hits.hashes[i] === old.hash)) {
      unexported.push(name)
    }
  }

  console.log(`declarations: ${Object.keys(sig.defs).length} captured, ${index.size} found now`)
  let ok = true
  const report = (label, items) => {
    if (!items.length) return
    ok = false
    console.log(`\n✗ ${label}: ${items.length}`)
    for (const n of items.slice(0, 40).sort()) console.log(`    ${n}`)
    if (items.length > 40) console.log(`    ... and ${items.length - 40} more`)
  }
  report('MISSING (declaration no longer exists anywhere)', missing)
  report('CHANGED (body differs — a split must not edit)', changed)
  report('UNEXPORTED (survived, but no longer exported)', unexported)
  const dupNames = Object.keys(duplicated)
  if (dupNames.length) {
    ok = false
    console.log(`\n✗ DUPLICATED (the same declaration in two files): ${dupNames.length}`)
    for (const n of dupNames.sort()) console.log(`    ${n}: ${duplicated[n].join(', ')}`)
  }
  if (ok) console.log('\n✓ every declaration survived, no body changed, nothing duplicated')
  return ok ? 0 : 1
}

function main(argv) {
  const cmd = argv[0]
  const rest = argv.slice(1)
  const flag = (name) => {
    const i = rest.indexOf(name)
    return i === -1 ? null : rest[i + 1]
  }
  const positional = []
  for (let i = 0; i < rest.length; i++) {
    if (rest[i].startsWith('--')) i++
    else positional.push(rest[i])
  }
  if (cmd === 'capture') {
    const out = flag('--out')
    if (!out || !positional.length) {
      console.error('usage: capture --out sig.json PATH...')
      return 2
    }
    return capture(positional, out)
  }
  if (cmd === 'verify') {
    const sig = flag('--sig')
    if (!sig || !positional.length) {
      console.error('usage: verify --sig sig.json PATH...')
      return 2
    }
    return verify(sig, positional)
  }
  console.error('usage: refactor_guard_ts.mjs capture|verify ...')
  return 2
}

process.exit(main(process.argv.slice(2)))
