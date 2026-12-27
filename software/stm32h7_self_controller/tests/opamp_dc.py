"""H2 DC bench test. No arguments only prints the plan. Outputs hold after SET."""
import argparse
import struct
import sys

from debug_panda_loopback import STMClient, proto

MV = (800, 400, 100, -100)


def codes(zero=False):
    return tuple(round(32768 + m * 32768 / 10000) for m in ((0,) * 4 if zero else MV))


def show(values):
    x, y, z, s = ((code - 32768) * (10.0 / 32768) for code in values)
    print("DAC X Y Z SAMPLE:", " ".join(f"{v:+.5f}" for v in (x, y, z, s)), "V")
    for part, pin, volts in zip(range(7, 12), ("U12.1", "U12.4", "U12.2", "U13.1", "U12.3"),
                                 (-y-z, -x-z, y-z, -s, x-z)):
        print(f"U{part}.1  {pin}  {volts:+.5f} V (nominal, relative to AGND)")


def set_usb(port, values):
    dev = STMClient(port, 0)
    try:
        seq = dev.send(proto.CMD_PING)
        _, pong = dev.recv_until(lambda f: f[:2] == (proto.EVT_PONG, seq))
        if not pong or pong[2][:3] != bytes((1, 1, 2)):
            raise RuntimeError("Expected H2 v1.1 PONG")
        # Reinitialize DACs because external power may have arrived after MCU boot.
        dev.cmd_ack(0x03, timeout=2.0)
        dev.cmd_ack(0x11, struct.pack("<4H", *values))
        dev.cmd_ack(proto.CMD_SET_STREAM, struct.pack("<BH", 1, 25))
        _, packet = dev.recv_until(lambda f: f[0] == proto.EVT_TELEMETRY)
        dev.cmd_ack(proto.CMD_SET_STREAM, struct.pack("<BH", 0, 25))
        if not packet or proto.TELEMETRY.unpack(packet[2])[1:5] != values:
            raise RuntimeError("DAC command state not confirmed. Check the board before continuing.")
        print("Firmware DAC codes confirmed. Measure actual voltages with a meter.")
    finally:
        dev.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("plan", "set", "zero"), nargs="?", default="plan")
    parser.add_argument("--port", default="auto")
    args = parser.parse_args()
    values = codes(args.action == "zero")
    show(values)
    if args.action != "plan":
        try:
            set_usb(args.port, values)
        except (OSError, RuntimeError, ValueError, struct.error) as e:
            sys.exit(str(e))
