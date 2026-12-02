# Tries common baud rates and common "send weight" commands. Close the POS app first.
# Put something on the scale, then run: python scale_scan.py COM3
import sys, serial
port = sys.argv[1] if len(sys.argv) > 1 else "COM3"
cmds = [b"", b"W\r\n", b"P\r\n", b"S\r\n", b"SI\r\n", b"R\r\n", b"\x05", b"?\r\n"]
print("Put a weight on the scale. If nothing shows up, press keys on the scale (e.g. M+) while this runs.\n")
found = False
for baud in (9600, 2400, 4800, 19200, 38400, 57600, 115200):
    try:
        with serial.Serial(port, baud, timeout=0.8) as s:
            for c in cmds:
                s.reset_input_buffer()
                if c: s.write(c)
                data = s.read(64)
                if data:
                    found = True
                    print(f"[{baud} baud] sent {c!r} -> received {data!r}")
        print(f"[{baud} baud] done")
    except Exception as e:
        print("Error:", e); break
print("\nSomething was received - send me these lines." if found else "\nNothing received at any speed or command.")
