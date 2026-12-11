# Frontend design tokens

L-34 establishes a small, accessible token set for the Listening shell. Use Tailwind names instead of one-off values.

| Token | Value | Use |
| --- | --- | --- |
| `brand` | `#0F766E` | Primary actions and links; white text has AA contrast |
| `brand-strong` | `#115E59` | Hover state and high-emphasis links |
| `ink` | `#172033` | Primary text |
| `muted` | `#526070` | Secondary text |
| `surface` | `#FFFFFF` | Cards and navigation |
| `line` | `#64748B` | Borders |
| `focus` | `#9A3412` | Visible keyboard focus ring |

Spacing uses the default Tailwind scale plus `18` (4.5rem) and `22` (5.5rem). `text-display` is 2.25rem/1.15 at weight 700. Motion is intentionally not introduced in the shell; later UI must respect `prefers-reduced-motion` (§12).

The `focus` ring and `line` input borders meet the 3:1 WCAG non-text contrast requirement against the surface.
