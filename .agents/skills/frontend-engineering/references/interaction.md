# UI and interaction

## Design within the product

Inspect the approved design and existing component library. Reuse colors, type scale, spacing, layout, focus states, icon conventions and reusable interactive patterns. Create a component or token only when it has a defined purpose. Avoid replacing a functioning design system with a new dependency or adding decorative filler, redundant headings, arbitrary badges and unexplained actions. Use meaningful content and preserve hierarchy around the primary task.

## Responsive layout

Begin with realistic content and the narrowest intended viewport. Ensure expected long titles, messages, lists, localization and empty states fit without unintended horizontal overflow. Use responsive constraints and flexible layout; avoid fixed heights that clip content. Keep controls reachable when keyboard or on-screen keyboard is present. Test at narrow and wide widths rather than assuming one breakpoint is enough. Use intentional scrolling for dense tables or panels and keep necessary labels/controls visible.

## Accessible interactions

- Use semantic headings, landmarks, labels, links and native controls before custom widgets. Supply meaningful accessible names for icon-only actions. Keep visible keyboard focus and logical tab order; manage focus correctly in dialogs and route changes.
- Do not rely on color alone for status, selection or errors. Maintain appropriate text and control contrast. Provide alternative text for informative images; omit it for decorative ones. Respect reduced-motion preferences and avoid unnecessary motion.
- Expose meaningful progress and errors through visible status and accessible feedback. Offer recovery where possible, with specific next actions. Prevent accidental repeat actions and preserve typed input after recoverable errors. Use real controls for each action, not clickable visual placeholders.
- Make forms understandable with explicit labels, relevant constraints and errors close to the field. Preserve keyboard and touch behavior. Confirm materially destructive actions and communicate irreversible effects.

## State inventory

For each major route or widget, identify the normal data view, loading, empty, validation, denied/expired access, transient network error and irreversible/terminal failure cases that actually apply. Design each to communicate what happened and what the user can do next without inventing data. For background work, make pending vs confirmed observable. For real-time views, show connection and recovery state and ensure the UI is driven by the actual protocol.
