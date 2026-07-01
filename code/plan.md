# Implementation Plan: Mobile-Friendly Product Dropdowns

## Problem Analysis
The current implementation uses HTML5 `<datalist>`, which has inconsistent and often poor support on mobile browsers (often showing no options or failing to trigger). The user wants a custom UI component that:
1. Replaces `datalist` with a custom dropdown.
2. Triggers a scrollable list on click/focus.
3. Allows quick selection and auto-fills product details.

## Proposed Changes

### 1. `inbound.html` and `outbound.html` (UI Changes)
- **HTML**: 
    - Wrap the `prodCode` input in a `relative` div.
    - Remove `list="productList"` and the `<datalist id="productList">` element.
    - Add a chevron-down icon for visual cue.
    - Add a hidden `div` (e.g., `id="prodCodeList"`) to serve as the dropdown container.
- **CSS**: 
    - Ensure the dropdown has a high `z-index` and `max-height` with `overflow-y-auto` to be scrollable on mobile.
- **JavaScript**:
    - Create a `showProductList(id)` function: displays the dropdown and populates it with `globalProducts`.
    - Create a `filterProductList(id)` function: filters the displayed items as the user types.
    - Create a `selectProduct(id, product)` function: 
        - Sets the input value to `product.ProductCode`.
        - Calls `autoFillProduct()` to populate name, price, and spec.
        - Hides the dropdown.
    - Update the global click listener to hide the `prodCodeList`.

### 2. Comparison between Inbound and Outbound
- Both pages share the same `globalProducts` logic and `autoFillProduct` function.
- `inbound.html` already has a similar implementation for `supplier`, which can be used as a template.
- `outbound.html` currently has a very basic `loadPartnerList` that tries to use `datalist` for customers; I will upgrade this to the custom dropdown style as well for consistency.

## Detailed Technical Steps

### For `inbound.html`:
- Modify the `prodCode` input section (lines 96-102).
- Implement `showProductList`, `filterProductList`, `updateProductListUI`, and `selectProduct`.
- Integrate these into the `onfocus` and `oninput` events.

### For `outbound.html`:
- Modify the `customer` input section (lines 78-93) to use the custom dropdown pattern.
- Modify the `prodCode` input section (lines 96-102) to match the `inbound.html` custom dropdown.
- Fix the `loadPartnerList` function to properly populate the custom customer dropdown.

## Verification Plan
- **Mobile View**: Test on a mobile browser/emulator to ensure the list pops up and is scrollable.
- **Functionality**: Verify that clicking a product fills the code, name, price, and specification.
- **Search**: Verify that typing in the box filters the list in real-time.
- **Closure**: Verify that clicking outside the component closes the list.
