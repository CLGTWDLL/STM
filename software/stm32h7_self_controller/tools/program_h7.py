"""Program the H723 application at 0x08000000 or compare it without a reset."""
import argparse
from datetime import datetime
from pathlib import Path
import re
import struct
import subprocess
import sys

FLASH = 1024 * 1024
SECTOR = 128 * 1024


def run(*args):
    p = subprocess.run(["STM32_Programmer_CLI.exe", *args], stdout=subprocess.PIPE,
                       stderr=subprocess.STDOUT, timeout=120)
    output = p.stdout.decode("ascii", errors="ignore").replace("\r\n", "\n")
    print(output, flush=True)
    if p.returncode or "Error:" in output:
        raise RuntimeError("CubeProgrammer failed")
    return output


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("verify", "flash"))
    parser.add_argument("image", type=Path)
    parser.add_argument("--sn")
    args = parser.parse_args()
    data = args.image.read_bytes()
    if not 8 <= len(data) <= FLASH:
        raise ValueError("Unexpected firmware size")
    sp, pc = struct.unpack_from("<II", data)
    if sp != 0x24050000 or not pc & 1 or not 0x08000000 <= pc < 0x08000000 + len(data):
        raise ValueError("Invalid H723 application vector table")
    probes = re.findall(r"ST-LINK SN\s*:\s*(\w+)", run("-l", "stlink"), re.I)
    if args.sn:
        probes = [sn for sn in probes if sn.upper() == args.sn.upper()]
    if len(probes) != 1:
        raise RuntimeError("Select exactly one attached probe with -SerialNumber")
    connect = ["-c", "port=SWD", "sn=" + probes[0], "freq=4000"]
    read = connect + ["mode=HOTPLUG"]
    info = run(*read, "-r32", "0x08000000", "8")
    if not (re.search(r"Device ID\s*:\s*0x483\b", info, re.I)
            and re.search(r"(?:NVM|Flash) size\s*:\s*(?:1 MBytes|1024 KBytes)", info, re.I)):
        raise RuntimeError("Expected STM32H72x/73x, ID 0x483, 1 MB flash")
    dest = Path("logs") / (datetime.now().strftime("%Y%m%d_%H%M%S_%f") + "_" + args.mode)
    dest.mkdir(parents=True)
    length = (len(data) + SECTOR - 1) // SECTOR * SECTOR
    if args.mode == "flash":
        backup = dest / "before.bin"
        run(*read, "-u", "0x08000000", hex(FLASH), backup)
        old = backup.read_bytes()
        if len(old) != FLASH:
            raise RuntimeError("Backup incomplete, refusing to erase")
        print("Backup:", backup.resolve(), flush=True)
        # Retain any data beyond the new image in the last sector.
        expected = data + old[len(data):length]
        image = dest / "program.bin"
        payload = expected.rstrip(b"\xff")
        image.write_bytes(expected[:(max(len(data), len(payload)) + 31) // 32 * 32])
        log = run(*connect, "mode=NORMAL", "-w", image, "0x08000000", "-v", "-rst")
        if "verified successfully" not in log.lower():
            raise RuntimeError("CubeProgrammer did not confirm verification")
    rb = dest / "readback.bin"
    run(*read, "-u", "0x08000000", hex(length), rb)
    actual = rb.read_bytes()
    if len(actual) != length or actual[:len(data)] != data:
        raise RuntimeError("Application readback mismatch")
    if args.mode == "flash" and actual != expected:
        raise RuntimeError("Sector readback mismatch")
    print(f"Verified {len(data)} firmware bytes via SWD. Readback: {rb.resolve()}")


if __name__ == "__main__":
    try:
        main()
    except (OSError, RuntimeError, ValueError, subprocess.TimeoutExpired) as e:
        sys.exit(str(e))
