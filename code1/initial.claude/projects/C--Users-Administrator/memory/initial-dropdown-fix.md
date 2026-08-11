---
name: initial-dropdown-fix
description: Fix for broken dropdowns in initial.html
metadata:
  type: feedback
---

The user reported that dropdowns in initial.html are not working.
Investigation showed that previous Edit calls failed due to mismatched strings in the DOMContentLoaded listener, possibly causing syntax errors or incomplete JS execution.

**How to apply:**
1. Clean up the `window.addEventListener('DOMContentLoaded', ...)` block.
2. Ensure `loadProductList()` is called on load.
3. Verify `showProductList` and `filterProductList` are properly linked to the HTML inputs.