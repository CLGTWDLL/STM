"""Three PINGs for the H2 controller, with no DAC, motor or stream commands."""
import argparse
import struct
import sys
import time

from debug_panda_loopback import STMClient, proto


def ping(port, check_adc=False):
    dev = STMClient(port, 0)
    last = None
    try:
        for i in range(3):
            seq = dev.send(proto.CMD_PING)
            _, frame = dev.recv_until(lambda f: f[:2] == (proto.EVT_PONG, seq))
            if not frame:
                raise TimeoutError("Missing PONG")
            major, minor, pinout, ms = struct.unpack("<BBBI", frame[2])
            print(f"PONG {seq}  fw={major}.{minor}  pinout={pinout}  uptime={ms} ms")
            if pinout != 2 or not proto.supports_adc_flags(major, minor):
                raise ValueError("Expected H2 with v1.1-compatible firmware")
            if last is not None and not 0 < (ms - last) % (1 << 32) < 5000:
                raise ValueError("Unexpected uptime progression")
            last = ms
            if i < 2:
                time.sleep(0.25)
        if check_adc:
            dev.cmd_ack(0x04, b"\x01")  # CMD_SELF_TEST, ADC mask only
            _, frame = dev.recv_until(lambda f: f[0] == 0x83)
            if not frame:
                raise TimeoutError("No ADC self-test result")
            flags, low, high, ident, alarm, raw = struct.unpack("<BBBHHH2x", frame[2])
            print(f"SPI={bool(flags & 1)} AVDD={bool(flags & 2)} RVS(CS low/high)={low}/{high} "
                  f"ID=0x{ident:04X} alarm=0x{alarm:04X} raw={raw}")
            if (flags & 3) != 3:
                raise ValueError("ADS8685 self-test failed")
    finally:
        dev.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("port", nargs="?", default="auto")
    parser.add_argument("--adc", action="store_true", help="Also run the ADC-only self-test")
    args = parser.parse_args()
    try:
        ping(args.port, args.adc)
    except (OSError, RuntimeError, ValueError, struct.error) as error:
        sys.exit(str(error))
