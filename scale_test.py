# Run with the scale connected: python scale_test.py   (optionally: python scale_test.py COM3 9600)
import sys, serial
from serial.tools import list_ports
ports = list(list_ports.comports())
for p in ports: print("Port:", p.device, "-", p.description)
port = sys.argv[1] if len(sys.argv) > 1 else (ports[0].device if ports else None)
baud = int(sys.argv[2]) if len(sys.argv) > 2 else 9600
if not port: sys.exit("No serial ports found. Check the USB cable and driver.")
print(f"\nListening on {port} at {baud} baud. Put something on the scale (Ctrl+C to stop)...")
with serial.Serial(port, baud, timeout=2) as s:
    while True:
        data = s.read(64)
        print(repr(data) if data else "(nothing received)")
