/**
 * Runs a hook or a component's own logic in node, with no DOM. `react` is a one-instance hooks
 * runtime: effects run after each render, state updates wait for flush() as React batches them,
 * and child elements stay plain objects ({ type, props }) that are never rendered.
 *
 * The entry's `./` siblings are bundled, unless `modules` names one; every other import is external
 * and comes from `modules` by its specifier, else from a stub whose every export is a no-op function.
 */
import { createRequire } from 'node:module'

const { build } = createRequire(import.meta.url)('esbuild')
const changed = (a, b) => !a || !b || a.length !== b.length || a.some((x, i) => !Object.is(x, b[i]))
// Each export a no-op function named after it, the same one on every read.
const stub = () => { const made = {}; return new Proxy({}, { get: (_, k) => k === '__esModule' ? true
  : made[k] ??= Object.defineProperty(() => undefined, 'name', { value: k }) }) }

let current  // the mounted instance the hooks read
let ids = 0
const slot = init => { const k = current.at++; if (!(k in current.slots)) current.slots[k] = init(); return current.slots[k] }
const react = {
  useState(init) {
    const s = slot(() => ({ value: typeof init === 'function' ? init() : init }))
    const inst = current
    s.set ??= v => inst.queue.push(() => { s.value = typeof v === 'function' ? v(s.value) : v })
    return [s.value, s.set]
  },
  useRef: value => slot(() => ({ current: value })),
  useId: () => slot(() => ({ id: `:r${ids++}:` })).id,
  useMemo(fn, deps) { const s = slot(() => ({})); if (changed(s.deps, deps)) { s.deps = deps; s.value = fn() } return s.value },
  useCallback: (fn, deps) => react.useMemo(() => fn, deps),
  forwardRef: render => props => render(props, null),
  memo: component => component,
  useEffect(fn, deps) {
    const s = slot(() => ({}))
    if (changed(s.deps, deps)) { s.deps = deps; current.effects.push(() => { s.cleanup?.(); s.cleanup = fn() }) }
  },
  useLayoutEffect: (fn, deps) => react.useEffect(fn, deps),
  // A context is its default value: providers are elements, never rendered.
  createContext: value => ({ Provider: 'Provider', value }),
  useContext: ctx => ctx.value,
}
const element = (type, props, key) => ({ type, props: props ?? {}, key })
const jsxRuntime = { jsx: element, jsxs: element, Fragment: 'Fragment' }

/** The module at `entry` (absolute path), its outside imports taken from `modules`. */
export async function load(entry, modules = {}) {
  const { outputFiles } = await build({
    entryPoints: [entry], bundle: true, write: false, format: 'cjs', platform: 'node', jsx: 'automatic', logLevel: 'silent',
    // A lazy `import()` is a require too, so it also comes from `modules`.
    supported: { 'dynamic-import': false },
    plugins: [{ name: 'outside', setup(b) { b.onResolve({ filter: /.*/ }, a => a.kind === 'entry-point' || (a.path.startsWith('./') && !(a.path in modules)) ? undefined : { path: a.path, external: true }) } }],
  })
  const require = spec => spec === 'react' ? react : spec === 'react/jsx-runtime' ? jsxRuntime : modules[spec] ?? stub()
  const module = { exports: {} }
  new Function('require', 'module', 'exports', outputFiles[0].text)(require, module, module.exports)
  return module.exports
}

/** Renders `component(props)` and keeps it mounted; `tree` is what it returned last. */
export function mount(component, props = {}) {
  const inst = { slots: [], at: 0, queue: [], effects: [], tree: null }
  const render = () => {
    current = inst; inst.at = 0
    inst.tree = component(props)
    const run = inst.effects; inst.effects = []
    run.forEach(effect => effect())
  }
  const flush = () => {
    for (let i = 0; inst.queue.length; i++) {
      if (i > 50) throw new Error('state keeps changing on every render')
      const run = inst.queue; inst.queue = []
      run.forEach(update => update())
      render()
    }
    return inst.tree
  }
  render(); flush()
  return {
    get tree() { return inst.tree },
    flush,
    /** Renders again as a parent's render would: `props`, mutated by the test, are read anew. */
    render() { render(); return flush() },
    /** Lets pending promises land, flushing the state they set. */
    async settle() { for (let i = 0; i < 8; i++) { await new Promise(r => setImmediate(r)); flush() } return inst.tree },
    unmount() { inst.slots.forEach(s => s?.cleanup?.()) },
  }
}

/** Every element in a tree, its props' elements included. */
export function* walk(node) {
  if (Array.isArray(node)) { for (const n of node) yield* walk(n); return }
  if (!node || typeof node !== 'object' || !('props' in node)) return
  yield node
  for (const value of Object.values(node.props)) yield* walk(value)
}

/** The text a node shows. */
export const text = node => Array.isArray(node) ? node.map(text).join('')
  : node == null || typeof node === 'boolean' || typeof node === 'function' ? ''
    : typeof node === 'object' ? text(node.props?.children) : String(node)

/** An element's component name: 'Button', 'Fold', 'option'. */
export const kind = node => typeof node.type === 'function' ? node.type.name : node.type

/** Every element named `type`; with `pattern`, only those whose text matches it. */
export const all = (tree, type, pattern = /[^]*/) => [...walk(tree)].filter(n => kind(n) === type && pattern.test(text(n)))

/** The first element named `type` whose text matches `pattern`. */
export const byText = (tree, type, pattern) => all(tree, type, pattern)[0]
