UI quality (every screen):
- Existing texts, messages and behaviour stay exactly as they are unless the task changes them: tests check them.
- Follow the app's existing look: reuse its components, CSS classes and spacing; no new UI libraries, no inline style sprawl.
- Every NEW data view handles loading, empty and error states (keep the existing ones as they are).
- Every input has a visible <label> (or aria-label); buttons say what they do; checkboxes are real <input type="checkbox">.
- Keyboard works (no click-only divs); status is shown with text, not colour alone.
- Layout holds from 360px wide to desktop (flex/grid, no fixed widths).
- Tests use what the user sees: getByRole / getByLabelText / getByText, not CSS classes or test ids.
