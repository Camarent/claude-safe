# CSS guidelines

Read on demand for any stylesheet work. `base.md` rules apply; a project's own CLAUDE.md wins.

## Library first
- For non-trivial styling, prefer a small, maintained library or utility layer over hand-written plain CSS: a reset or normalize (`modern-normalize`), a utility or component layer the project already uses (Tailwind, Open Props, Pico, a design-system package), or a small tool for the job (a PostCSS or Lightning CSS plugin, a CSS-in-JS library the framework recommends). Check size, licence and last release first.
- Read the library's docs for the add-ons it recommends (typography, forms, icons, animation plugins) and use them before you write that part yourself (base.md).
- Use plain CSS for small, local rules, and for what the platform now does well: custom properties, `grid`, `flex`, `clamp()`, container queries, `:has()`, `@layer`, logical properties.
- Do not pull a large framework for a few rules. One styling approach per project: follow the one already there.

## Structure
- Design tokens (colours, spacing, type scale, radii) are custom properties in one place. A colour or size literal repeated across files will drift.
- Low specificity: classes, no IDs, no `!important` (except to override third-party CSS, with a comment). Name by role, not by look.
- Mobile first with `min-width` queries. Use relative units (`rem`, `%`, `ch`); respect `prefers-reduced-motion` and `prefers-color-scheme`.
- Keep focus styles visible. No `outline: none` without a replacement. Contrast meets WCAG AA.

## Check in review
A hand-written widget style where the project's library already has one, a duplicated colour literal, `!important`, an ID selector, a fixed pixel layout that breaks on a phone, missing focus style.
