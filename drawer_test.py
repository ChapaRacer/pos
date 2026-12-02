# Finds which command opens your cash drawer. Close the POS app first, then run:
#   python drawer_test.py POS-58
# (use the exact Windows printer name). Close the drawer again after each attempt.
import sys
import escpos.printer as ep
from app import win_raw

name = sys.argv[1] if len(sys.argv) > 1 else "POS-58"
candidates = [
    ("1b700019fa", "ESC p, pin 2, 25/250"),
    ("1b700119fa", "ESC p, pin 5, 25/250"),
    ("1b70006464", "ESC p, pin 2, long pulse"),
    ("1b70016464", "ESC p, pin 5, long pulse"),
    ("1014010001", "DLE DC4, pin 2"),
    ("1014010101", "DLE DC4, pin 5"),
    ("07", "BEL"),
]
for hx, label in candidates:
    p = ep.Dummy(); p._raw(bytes.fromhex(hx))
    try:
        win_raw(name, p.output)
    except Exception as e:
        sys.exit(f"Could not print to '{name}': {e}")
    if input(f"[{label}] sent {hx}. Did the drawer open? (y/n): ").strip().lower() == "y":
        print(f'\nFound it. Put this in config.json:  "drawer_cmd": "{hx}"')
        break
else:
    print("\nNone of them opened it. Check the cable and the lock, and tell me what happened.")
