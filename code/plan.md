# Implementation Plan: Upgrade Log System to RotatingFileHandler

## Goal
Replace manual file appending to `xinxi.txt` with a professional logging system using `RotatingFileHandler` to prevent disk space exhaustion and improve performance.

## Technical Changes

### 1. Setup Logging Infrastructure
In `app.py`, I will:
- Import `logging` and `logging.handlers.RotatingFileHandler`.
- Configure a global `logger` object:
    - **Filename**: `xinxi.txt` (maintained for continuity as requested).
    - **Max Size**: 5MB per file.
    - **Backup Count**: 5 files (total 25MB max).
    - **Format**: `[%(asctime)s] [%(levelname)s] %(message)s`.

### 2. Replace Manual File Writes
I will replace all occurrences of:
```python
with open(os.path.join(BASE_DIR, 'xinxi.txt'), 'a', encoding='utf-8') as f:
    f.write(f"[{datetime.now()}] ...\n")
```
with:
```python
logger.info("...") # or logger.error("...") depending on context
```

### 3. Specific Locations to Update (based on grep)
- Line 755, 765, 780, 786, 803, 808, 822, 826, 835, 858 (Refund logic)
- Line 868 (Critical refund error - specifically targets `C:\xinxi.txt`, will be unified to the app log)
- Line 1038 (Payment coupon update)

## Trade-offs & Considerations
- **File Name**: I will keep the name `xinxi.txt` so existing monitors/users don't lose track of the file, but the extension `.txt` will now be managed by the `RotatingFileHandler`.
- **Log Levels**: 
    - `DEBUG` for key-value checks (e.g., private key options).
    - `INFO` for general flow (e.g., attempting refund).
    - `ERROR` for failures (e.g., Alipay config invalid).
- **Timestamp**: `logging` provides its own timestamp, so `datetime.now()` inside the message string will be removed to avoid duplication.

## Verification Plan
1. Run the app and trigger a payment/refund flow.
2. Verify `xinxi.txt` is created with the correct format.
3. (Optional/Manual) Test rotation by temporarily setting `maxBytes` to a very small value (e.g., 1KB) and generating enough logs to see the `.1`, `.2` files appear.
