# MVP acceptance: idea to manufacturable prototype

Date: 2026-12-10. Branch `feature/mvp-acceptance`.

## Goal and benchmark

Turn one natural-language idea into a coherent prototype package where every artifact comes from one engineering
specification. The benchmark prompt:

> I want to create a money box with five slots for five different coin denominations, sensors that detect inserted
> coins, and a display showing the total monetary value.

### Baseline (before this work)

The live pipeline answered "completed" with a plain box and one OLED module. It had no coin slots, sensors,
controller, wiring or firmware. Nothing failed, because nothing checked whether the requested functions existed.

## What changed (systemic, not per product)

| Weakness | Fix |
| --- | --- |
| The AI improvised geometry and parts for functions it could not build | `create_system_product` tool: a bounded `SystemRequest` of function blocks (`coin_input`, `display`, `temperature_sensor`, `soil_moisture_sensor`, `water_pump`, `servo_dispenser`, `button`) |
| No single source of truth | `craftors/system.py` `synthesize()` derives requirements, parts, the pin map, nets, I2C addresses, the power budget, layout, firmware config, BOM and assembly from that request. CAD, wiring, firmware and documents are all generated from it. |
| The AI could drop requested functions | `request_from_prompt()` detects the functions a prompt names. The guard adds any block the AI left out, and the local planner uses it directly. Purely mechanical requests return nothing. |
| Pipeline discarded a tool's engineering data | `apply` keeps the engineering of synthesizing tools, and AI plan subsystems no longer add a phantom PCB/software target |
| Parts had no provenance | `craftors/parts.py` records the manufacturer, part number, supplier URL, the facts verified from that page, and what is assumed |
| Wiring was not physically realizable | One jumper per header pin. Supplies and shared I2C lines go through a bus strip, checked by `SYS_PIN_FANOUT`. |
| Power was not budgeted | `SYS_POWER_BUDGET` checks USB 500 mA and the 3V3 regulator at 300 mA. When the peak exceeds a USB port, it switches to a sourced 5 V 2.5 A supply. |
| No functional geometry checks | OCCT checks: `CAD_COIN_PASSAGE` (swept coin envelope against every solid), `CAD_BEAM_PATH`, `CAD_COIN_SLOT`, `CAD_BIN_CAPACITY`, `CAD_DISPLAY_WINDOW`, `CAD_PORT_ACCESS` |
| No firmware | `craftors/firmware_gen.py`: ESP32 Arduino/PlatformIO project with `config.h` generated from the pin map. `FW_PIN_AGREEMENT` parses it back against the spec, `FW_SOURCE_CHECK` compiles it against host stubs, `FW_LOGIC_TESTS` compiles and runs host unit tests (debounce, counting, money formatting, watering, schedules, alerts), and `FW_TARGET_BUILD` runs `pio run` for the real ESP32 target and ships `firmware/firmware.bin`. The platform (espressif32 9.0.0) and library versions are pinned. |
| Requirements stayed "unverified" | `SYS_REQUIREMENT_TRACE` maps each requirement to parts, pins and an acceptance criterion. Recorded paraphrases are matched to the built blocks. |
| Verified results were mixed with assumptions | `validation/feasibility.md` lists FAIL, PASS, UNKNOWN, assumptions and PHYSICAL_TEST_REQUIRED separately |
| Chat answer described parts that were not built | For synthesized products, the answer is written from the specification (`system.describe`) |

## Acceptance criteria and results

`tests/test_mvp_acceptance.py` runs each prompt through the real API with the deterministic local planner. It downloads
`prototype.zip` and measures the artifacts. Every electromechanical product must meet all of these:

1. All block kinds are present, there are zero FAIL findings, and every `SYS_REQUIREMENT_TRACE` passes.
2. Shell and base STL files are watertight with volume over 1000 mm³. The STEP header is valid. There are no collisions or floating parts, and the USB port is reachable.
3. Every electronic BOM line has a manufacturer, an MPN, and either a supplier URL or the label "standard part".
4. `SYS_PIN_ASSIGNMENT`, `SYS_PIN_FANOUT` and `SYS_POWER_BUDGET` all pass, with one GPIO per signal.
5. Firmware: `config.h` pins match the pin map. `FW_PIN_AGREEMENT` and `FW_SOURCE_CHECK` pass. `FW_LOGIC_TESTS` passes, or reports that the OS refused to run the binary. When PlatformIO is installed, `FW_TARGET_BUILD` passes and the package holds an ESP32 application image (magic byte 0xE9) that fits the app partition. Without PlatformIO, the check must report UNKNOWN.
6. The assembly instructions have at least 5 steps, and feasibility.md separates verified items from physical tests.

| # | Product | Result | Product-specific evidence |
| --- | --- | --- | --- |
| 1 | Electronic money box | **PASS** | 5 distinct coins (penny, nickel, dime, quarter, dollar). Each coin passes 5/5 checks: passage, beam path and slot. 5 receivers on GPIO25/26/27/32/33. Firmware values {1,5,10,25,100} ¢, falling edge (the Adafruit 2167 output is LOW when the beam is broken). Shell 214×57×83 mm. USB peak 205/500 mA. |
| 2 | Automatic plant watering | **PASS** (electronics, enclosure, firmware) | Adafruit 4026 soil sensor (I2C), Adafruit 4547 pump on a PN2222A low-side driver at GPIO25, display, cable exit. Shell 69×53×66 mm. 256/500 mA. |
| 3 | Adjustable phone stand | **PARTIAL** | The stand builds with zero FAIL findings and a mesh taller than 40 mm. It is **not physically adjustable**: the template has one parametric rest angle (strict xfail). |
| 4 | Temperature monitor | **PASS** | Adafruit 2652 BME280 and OLED share I2C through the bus strip. The alert threshold of 30 °C is parsed from the prompt into `config.h`. 4 vents next to the sensor shelf. 151/500 mA. |
| 5 | Automatic pet feeder | **PARTIAL** | Electronics, firmware and enclosure pass: SG92R servo on GPIO25, manual-feed button on GPIO26 (Omron B3F-4055), 12 h interval from "twice a day". The servo's 700 mA budgeted stall exceeds USB, so it auto-selects the Adafruit 1995 5 V 2.5 A supply (820/2500 mA). **No hopper, gate or food path geometry** (strict xfail). |

Latest run, with PlatformIO 6.2.0 installed: `pytest tests/test_mvp_acceptance.py` gives 6 passed and 2 xfailed (the expected failures listed above) in 2 min 24 s, including four real ESP32 builds.

### ESP32 target builds (PlatformIO 6.2.0, espressif32 9.0.0, Arduino-ESP32 core 4.0.0)

| Firmware | RAM | Flash (app partition 1,310,720 B) | Build time, warm cache |
| --- | --- | --- | --- |
| Money box (5 beams + OLED) | 51,308 B (15.7%) | 984,873 B (75.1%) | 76 s (first build after the cold toolchain build) |
| Temperature monitor (BME280 + OLED) | 50,748 B (15.5%) | 985,901 B (75.2%) | 37 s |
| Plant watering (seesaw + pump + OLED) | 50,684 B (15.5%) | 984,057 B (75.1%) | 45 s |
| Pet feeder (servo + button) | 50,888 B (15.5%) | 979,795 B (74.8%) | 19 s |

The first build on a machine downloads the toolchain and compiles the Arduino core (320 s here). Later builds reuse a
shared PlatformIO build cache. Most of the flash is the Arduino-ESP32 core and the Wi-Fi stack, which is linked even
though the firmware switches the radio off.

### Live AI run of the benchmark (`scripts/run_prompt.py`, OpenAI gpt-4.1-mini)

Output: `output/runs/money-box-live-2/` (job, revision, extracted prototype package).

- The AI chose `create_system_product` with 5 coins and a display.
- Status PARTIALLY_VERIFIED: **50 PASS, 0 FAIL**, 13 PHYSICAL_TEST_REQUIRED, 5 UNKNOWN.
- After that run, the misleading UNKNOWNs (phantom PCB and software targets, the bus strip flagged as an unsourced envelope) were fixed, and the target build now runs and passes (above).
- What remains UNKNOWN is the generic assembly-access review.
- Package contents:
  - `engineering-specification.json`, `requirements.json`, `product-specification.json`
  - `mechanical/` with assembly and per-part STEP, STL, 3MF and GLB files, plus printable shell and base
  - `electronics/` with `bom.csv` (manufacturer, MPN, supplier), `pin-map.csv`, `wiring.md` and `wiring-diagram.json`
  - `firmware/` with the PlatformIO project, host tests, `build.log` and `build-report.json`
  - `manufacturing/assembly-instructions.md`
  - `validation/feasibility.md`, `report.json` and `engineering-evidence.json`

## Verified, assumed, and physical tests

- **Verified by computation:**
  - OCCT solid checks: coin passage, beam aperture coverage (penny margin 6.4 mm), slot clearance, bin capacity (about 134 coins), display window, port access, collisions, watertight meshes
  - The pin map follows the Espressif GPIO rules (no strapping, flash or input-only misuse)
  - I2C addresses are unique
  - Power sums against stated module currents
  - Firmware pins agree with the spec, the sources compile against stubs, the logic tests run (18 checks for the money box), and the real ESP32 image builds and fits flash
- **Sourced facts:** each part's page URL and the facts read from it are listed in `craftors/parts.py` and the BOM. Coin sizes come from published US Mint specifications (via Wikipedia, because usmint.gov returned 403).
- **Assumptions (listed in every package):**
  - The DevKitC outline is nominal, because no official mechanical drawing was found.
  - ESP32 radio-off peak current: 120 mA, budgeted.
  - SG92R running/stall current: 250/700 mA, budgeted; it is not stated by the seller.
  - Pump flow rate.
  - The pump sees about 3.1 V through the driver.
  - The tact switch envelope.
  - Adafruit 1995 was out of stock when checked. Any 5 V ≥ 2 A Micro-USB supply works.
- **Physical tests required:** coin detection reliability per coin and speed, display legibility, actual current draw, print fit of pockets and carrier, pump volume per run, servo torque, and the stall path through the DevKitC 5 V pin.

## Remaining failures and blockers

1. **Firmware on hardware:** the ESP32 image builds, but it has not been flashed to a board. Sensor timing, display output and persistence across power cycles are bench tests. In Docker, target builds need the image built with `--build-arg CRAFTORS_PLATFORMIO=1`, which grows the backend image from 3.8 GB to 13.9 GB (measured; its four warm-up builds passed on Linux); without it the check reports UNKNOWN.
2. **Pet feeder mechanism:** no hopper, rotating gate or chute geometry, and no dispense-path check. The servo sits outside the box.
3. **Adjustable phone stand:** no hinge, ratchet or multi-angle rest. "Adjustable" is currently a design-time parameter.
4. **Windows Smart App Control** sometimes blocks freshly compiled host-test binaries. This is reported as UNKNOWN, not PASS. Linux Docker (now with `g++`) runs them.
5. Coin acceptance is one slot per denomination. There is no coin validation (a wrong coin pushed into a large slot counts as that slot's value). This is noted in the assumptions.

## Reproduce

```powershell
.venv\Scripts\python -m pytest tests/test_mvp_acceptance.py -q
```

```powershell
.venv\Scripts\python scripts/run_prompt.py "I want to create a money box with five slots for five different coin denominations, sensors that detect inserted coins, and a display showing the total monetary value." --out output/runs/money-box
```
