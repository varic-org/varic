---
name: chakra
detect_glob: "**/package.json"
detect_substring: "@chakra-ui/react"
applies_to: ""
---
This repo uses the **@varic/ui** Chakra-v3 design system. Compose these with your base role:

- Import UI from **`@varic/ui`** ONLY. NEVER import `@chakra-ui/react`, `@emotion/react`, `@emotion/styled`, or `next-themes` in app code — ESLint hard-fails (`no-restricted-imports`). Carve-outs: `packages/ui/src/**` and per-app `design-system/**` shims.
- Chakra **v3** API: `createSystem(defaultConfig, config)`, `defineRecipe`, `defineSlotRecipe`, `chakra('<el>', recipe)`. Do NOT use v2: `extendTheme`, `useColorModeValue`/`useColorMode` from `@chakra-ui/react`, `styleConfig`, `colorScheme`.
- Style via **recipes** in `packages/ui/src/theme/recipes/<name>.recipe.ts`, wired with `chakra('<el>', recipe)`; type variants with `RecipeVariantProps<typeof recipe>`.
- Use **semantic tokens** (`accent.solid`, `fg.default`, `border.default`, `bg.hover`) and theme tokens — NOT raw hex. `fontFamily` is centralized (`fontFamily: 'body'`); do not repeat it in app code.
- No inline `style={{}}`. No raw `button`/`input`/`select`/`textarea`/`label`/`a`/`form` (`react/forbid-elements`) — use `<Button>`, `<Input>`, `<Field>`/`<Label>`, `<Link>`; wire submit on a handler, not a raw `<form>`.
- Color mode: `useColorMode` / `useColorModeValue` from **`@varic/ui`** (re-exported), `next-themes` banned.
- Third-party themed widgets must follow color mode via a local design-system wrapper driven by `useColorMode` — never drop a hardcoded `data-color-mode`.
- Reference: `packages/ui/src/components/Button.tsx`, `theme/recipes/button.recipe.ts`, `theme/system.ts`.
