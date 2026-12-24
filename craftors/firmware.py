"""Trusted source templates for the original Raspberry Pi Pico and a USB logger."""
from pathlib import Path
import re
import shutil
import subprocess
import sys

PICO_SOURCE = "https://datasheets.raspberrypi.com/pico/pico-datasheet.pdf"
SDK_SOURCE = "https://www.raspberrypi.com/documentation/microcontrollers/c_sdk.html"
PROTOCOL = "usb-cdc-jsonl-v1"
BOARD = "rp2040-pico"

SOURCE = r"""
#include <stdio.h>
#include "pico/stdlib.h"
#include "hardware/adc.h"

int main(void) {
    stdio_init_all();
    adc_init();
    adc_set_temp_sensor_enabled(true);
    adc_select_input(4);
    while (true) {
        unsigned raw = adc_read();
        float voltage = raw * (3.3f / 4096.0f);
        float degrees = 27.0f - (voltage - 0.706f) / 0.001721f;
        printf("{\"sensor\":\"rp2040-die\",\"raw\":%u,\"temperature_c\":%.2f}\n", raw, degrees);
        sleep_ms(CRAFTORS_SAMPLE_MS);
    }
}
""".lstrip()

CMAKE = """cmake_minimum_required(VERSION 3.13)
include($ENV{PICO_SDK_PATH}/external/pico_sdk_import.cmake)
project(craftors_sensor C CXX ASM)
pico_sdk_init()
add_executable(craftors_sensor src/main.c)
set_target_properties(craftors_sensor PROPERTIES LINKER_LANGUAGE C)
target_compile_definitions(craftors_sensor PRIVATE CRAFTORS_SAMPLE_MS=@PERIOD@)
target_link_libraries(craftors_sensor pico_stdlib hardware_adc)
pico_enable_stdio_usb(craftors_sensor 1)
pico_enable_stdio_uart(craftors_sensor 0)
"""

LOGGER = r"""
import argparse
import csv
from datetime import datetime, timezone
import json
import math
import sys

def decode(line):
    row = json.loads(line)
    raw, temperature = row["raw"], row["temperature_c"]
    if row["sensor"] != "rp2040-die" or type(raw) is not int or not 0 <= raw <= 4095:
        raise ValueError("Invalid RP2040 sample")
    if type(temperature) not in (float, int) or not math.isfinite(temperature):
        raise ValueError("Invalid temperature")
    return raw, temperature

def log(input_stream, output_stream):
    writer = csv.writer(output_stream)
    writer.writerow(("timestamp_utc", "raw_adc", "die_temperature_c"))
    for line in input_stream:
        try:
            raw, temperature = decode(line)
        except (ValueError, KeyError, TypeError):
            print("Skipping an invalid telemetry line", file=sys.stderr)
            continue
        writer.writerow((datetime.now(timezone.utc).isoformat(), raw, temperature))
        output_stream.flush()

if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", help="USB CDC serial port. Defaults to standard input.")
    args = parser.parse_args()
    if args.port:
        import serial
        with serial.Serial(args.port, 115200, timeout=None) as device:
            log(iter(device.readline, b""), sys.stdout)
    else:
        log(sys.stdin, sys.stdout)
""".lstrip()

ASSEMBLY = """# Programming and bench test

- Target the original Raspberry Pi Pico with RP2040.
- The BIN begins at flash offset zero. For SWD, use the ELF and an RP2040-compatible probe.
- Keep the board's Micro USB and SWD pads accessible while building the fixture.
- Before applying power, inspect polarity and check for shorts.
- Power the board by USB, open the USB CDC serial port, and verify that JSON lines arrive at the configured sample interval.
- Validate the ADC range and compare against a known reference before interpreting readings.
- The RP2040 sensor measures die temperature. Setup, calibration and hardware behavior require a bench test.
"""

def run_checked(args, *, cwd, timeout, content=None):
    from os import environ
    env = {key: value for key, value in environ.items()
           if key.upper() in {"PATH", "SYSTEMROOT", "WINDIR", "TMP", "TEMP", "LD_LIBRARY_PATH", "LANG"}}
    env["PICO_SDK_PATH"] = "/opt/pico-sdk"
    return subprocess.run(args, cwd=cwd, env=env, input=content, capture_output=True, text=True, errors="replace", timeout=timeout)


def build_product(spec, output):
    result = {}
    if spec.engineering.system:
        from .firmware_gen import build
        summary, checks = build(spec, output / "firmware")
        result = {"firmware": summary, "firmware_checks": checks}
        if spec.engineering.system.interconnect == "carrier_pcb":
            from .pcb_files import build as build_board
            from .system import synthesize
            result["pcb"], result["pcb_checks"] = build_board(synthesize(spec.engineering.system),
                                                              output / "electronics" / "pcb")
        return result
    fw = spec.engineering.firmware
    if fw:
        parts = {part.id: part for part in spec.graph.components}
        controller = parts.get(fw.controller_id)
        if not controller or controller.catalog_id != BOARD:
            result["firmware"] = {"status": "FAIL", "code": "FW_PIN_MAPPING_MISMATCH",
                                  "message": "Select an original Raspberry Pi Pico component as the firmware controller."}
        elif spec.engineering.protocol != PROTOCOL:
            result["firmware"] = {"status": "FAIL", "code": "SW_PROTOCOL_MISMATCH",
                                  "message": "This firmware publishes usb-cdc-jsonl-v1 telemetry."}
        else:
            result["firmware"] = build_firmware(fw, output / "firmware")
    if spec.engineering.companion:
        if not fw or spec.engineering.protocol != PROTOCOL or result["firmware"]["code"] in {"FW_PIN_MAPPING_MISMATCH", "SW_PROTOCOL_MISMATCH"}:
            result["software"] = {"status": "FAIL", "code": "SW_PROTOCOL_MISMATCH",
                                  "message": "The serial logger needs the Pico temperature firmware and USB JSON Lines protocol."}
        else:
            result["software"] = build_logger(output / "software")
    return result


def build_firmware(spec, folder):
    (folder / "src").mkdir(parents=True, exist_ok=True)
    (folder / "src" / "main.c").write_text(SOURCE, encoding="utf-8")
    (folder / "CMakeLists.txt").write_text(CMAKE.replace("@PERIOD@", str(spec.sample_ms)), encoding="utf-8")
    (folder / "flashing-instructions.md").write_text(ASSEMBLY, encoding="utf-8")
    if not shutil.which("arm-none-eabi-gcc") or not Path("/opt/pico-sdk").is_dir():
        return {"status": "UNKNOWN", "code": "VALIDATOR_UNAVAILABLE", "message": "The Pico SDK toolchain is unavailable.",
                "source_url": SDK_SOURCE}
    logs = []
    try:
        for command in (["cmake", "-S", ".", "-B", "build", "-G", "Ninja", "-DPICO_BOARD=pico",
                         "-DPICO_NO_PICOTOOL=1", "-DPICO_SDK_FETCH_FROM_GIT=0"],
                        ["cmake", "--build", "build", "--parallel", "2"]):
            call = run_checked(command, cwd=folder, timeout=65)
            logs.append(call.stdout + call.stderr)
            if call.returncode:
                return {"status": "FAIL", "code": "FW_COMPILATION_FAILED",
                        "message": "The cross-compiler could not build the Pico firmware.",
                        "source_url": SDK_SOURCE, "artifact": "firmware/build.log"}
        binaries = folder / "binaries"
        binaries.mkdir(exist_ok=True)
        elf = binaries / "craftors_sensor.elf"
        shutil.copyfile(folder / "build" / elf.name, elf)
        for fmt, name in (("binary", "bin"), ("ihex", "hex")):
            run = run_checked(["arm-none-eabi-objcopy", "-O", fmt, str(elf), str(elf.with_suffix("." + name))],
                              cwd=folder, timeout=10)
            if run.returncode:
                return {"status": "FAIL", "code": "FW_COMPILATION_FAILED", "message": f"Could not export {name.upper()}."}
        sizes = run_checked(["arm-none-eabi-size", str(elf)], cwd=folder, timeout=10)
        numbers = re.search(r"^\s*(\d+)\s+(\d+)\s+(\d+)\s+\d+\s+", sizes.stdout, re.M)
        flash = elf.with_suffix(".bin").stat().st_size
        ram = int(numbers[2]) + int(numbers[3]) if numbers else None
        return {"status": "PASS", "code": "FW_COMPILED", "message": "Pico firmware compiled and emitted ELF, BIN and HEX.",
                "toolchain": run_checked(["arm-none-eabi-gcc", "--version"], cwd=folder, timeout=8).stdout.splitlines()[0],
                "sdk": "2.2.0", "flash_bytes": flash, "static_ram_bytes": ram,
                "source_url": PICO_SOURCE, "artifact": "firmware/binaries/craftors_sensor.elf"}
    except (OSError, subprocess.TimeoutExpired) as error:
        return {"status": "FAIL", "code": "FW_COMPILATION_FAILED", "message": type(error).__name__}
    finally:
        (folder / "build.log").write_text("\n".join(logs)[-80000:], encoding="utf-8")
        shutil.rmtree(folder / "build", ignore_errors=True)


def build_logger(folder):
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "logger.py").write_text(LOGGER, encoding="utf-8")
    (folder / "requirements.txt").write_text("pyserial==3.5\n", encoding="utf-8")
    (folder / "build-instructions.md").write_text(
        "# Run the USB logger\n\nInstall the pinned dependency, then run `python logger.py --port DEVICE > samples.csv`. "
        "The logger also accepts UTF-8 JSON Lines on standard input.\n", encoding="utf-8")
    test = run_checked([sys.executable, "-I", "-B", "logger.py"], cwd=folder, timeout=10,
                       content='{"sensor":"rp2040-die","raw":512,"temperature_c":27}\n')
    passed = test.returncode == 0 and "512,27" in test.stdout
    (folder / "build.log").write_text(test.stdout + test.stderr, encoding="utf-8")
    return {"status": "PASS" if passed else "FAIL",
            "code": "SW_CONTRACT_VERIFIED" if passed else "SW_BUILD_FAILED",
            "message": "Logger compiled and handled a USB protocol fixture." if passed else "Logger sample test failed.",
            "artifact": "software/build.log", "protocol": PROTOCOL}

