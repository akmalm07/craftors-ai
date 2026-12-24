# MVP acceptance: idea to manufacturable prototype

Dates: 2026-12-10 to 2026-12-11. Branch `feature/mvp-acceptance`.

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
| The AI improvised geometry and parts for functions it could not build | `create_system_product` tool: a bounded `SystemRequest` of function blocks (`item_input`, `display`, `temperature_sensor`, `soil_moisture_sensor`, `water_pump`, `servo_dispenser`, `button`) |
| The benchmark's domain was built into the engine (a `coin_input` block with a US coin table) | Replaced by a generic `item_input` block: one counted item per slot with `width_mm`, `thickness_mm`, optional `length_mm`, a `value` and a `source_url`. Sizes and values are never built in: the request states them or the AI researches and cites them. Local mode, which has no research, asks instead of guessing. The same block sizes a token or card counter. |
| The AI could ask for public facts, and a guard then built a partial product | One build retry tells the AI to build with what its research found. A guard never replaces the AI's question with a product missing a requested function. |
| A repair round could replace the whole product to satisfy one test | A repair may change a synthesized product but never drop it |
| Firmware builds were cached for the whole job | Builds are keyed to the design, so a repaired design is rebuilt |
| Nothing compared the result with the user's words | `SYS_REQUEST_MATCH` fails when a requested function, the slot count or a requested total value is missing, and the failure drives a repair |
| No single source of truth | `craftors/system.py` `synthesize()` derives requirements, parts, the pin map, nets, I2C addresses, the power budget, layout, firmware config, BOM and assembly from that request. CAD, wiring, firmware and documents are all generated from it. |
| The AI could drop requested functions | `request_from_prompt()` detects the functions a prompt names. The guard adds any block the AI left out, and the local planner uses it directly. Purely mechanical requests return nothing. |
| Pipeline discarded a tool's engineering data | `apply` keeps the engineering of synthesizing tools, and AI plan subsystems no longer add a phantom PCB/software target |
| Parts had no provenance | `craftors/parts.py` records the manufacturer, part number, supplier URL, the facts verified from that page, and what is assumed |
| Wiring was not physically realizable | One jumper per header pin. Supplies and shared I2C lines go through a bus strip, checked by `SYS_PIN_FANOUT`. Since 2026-12-23, new products use a routed carrier board instead (see `HARDWARE_ENGINE.md`). |
| Power was not budgeted | `SYS_POWER_BUDGET` checks USB 500 mA and the 3V3 regulator at 300 mA. When the peak exceeds a USB port, it switches to a sourced 5 V 2.5 A supply. |
| No functional geometry checks | OCCT checks: `CAD_ITEM_PASSAGE` (swept item envelope against every solid), `CAD_BEAM_PATH`, `CAD_ITEM_SLOT`, `CAD_BIN_CAPACITY`, `CAD_DISPLAY_WINDOW`, `CAD_PORT_ACCESS` |
| No firmware | `craftors/firmware_gen.py`: ESP32 Arduino/PlatformIO project with `config.h` generated from the pin map. `FW_PIN_AGREEMENT` parses it back against the spec, `FW_SOURCE_CHECK` compiles it against host stubs, `FW_LOGIC_TESTS` compiles and runs host unit tests (debounce, counting, value formatting, watering, schedules, alerts), and `FW_TARGET_BUILD` runs `pio run` for the real ESP32 target and ships `firmware/firmware.bin`. The platform (espressif32 9.0.0) and library versions are pinned. |
| Requirements stayed "unverified" | `SYS_REQUIREMENT_TRACE` maps each requirement to parts, pins and an acceptance criterion. Recorded paraphrases are matched to the built blocks. |
| Verified results were mixed with assumptions | `validation/feasibility.md` lists FAIL, PASS, UNKNOWN, assumptions and PHYSICAL_TEST_REQUIRED separately |
| Chat answer described parts that were not built | For synthesized products, the answer is written from the specification (`system.describe`) |

## Acceptance criteria and results

`tests/test_mvp_acceptance.py` runs each prompt through the real API with the deterministic local planner. It downloads
`prototype.zip` and measures the artifacts. The money box is the exception: its coin sizes and values have to be
researched, which local mode cannot do. One test checks that local mode asks for them instead of guessing. Another
builds the operation a research step returns (US coin sizes cited to a published table) and checks the result. The
live AI run below has to do that research itself. Every electromechanical product must meet all of these:

1. All block kinds are present, there are zero FAIL findings, and every `SYS_REQUIREMENT_TRACE` passes.
2. Shell and base STL files are watertight with volume over 1000 mm³. The STEP header is valid. There are no collisions or floating parts, and the USB port is reachable.
3. Every electronic BOM line has a manufacturer, an MPN, and either a supplier URL or the label "standard part".
4. `SYS_PIN_ASSIGNMENT`, `SYS_PIN_FANOUT` and `SYS_POWER_BUDGET` all pass, with one GPIO per signal.
5. Firmware: `config.h` pins match the pin map. `FW_PIN_AGREEMENT` and `FW_SOURCE_CHECK` pass. `FW_LOGIC_TESTS` passes, or reports that the OS refused to run the binary. When PlatformIO is installed, `FW_TARGET_BUILD` passes and the package holds an ESP32 application image (magic byte 0xE9) that fits the app partition. Without PlatformIO, the check must report UNKNOWN.
6. The assembly instructions have at least 5 steps, and feasibility.md separates verified items from physical tests.

| # | Product | Result | Product-specific evidence |
| --- | --- | --- | --- |
| 1 | Electronic money box | **PASS** | From researched inputs: 5 distinct coins, and every coin passes all 3 checks (passage, beam path, slot). 5 receivers on GPIO25/26/27/32/33. Firmware values {1,5,10,25,100} with `$` and 2 decimals, falling edge (the Adafruit 2167 output is LOW when the beam is broken). Each slot's size cites its source. Local mode asks for the sizes instead of guessing. A separate test sizes a token and a 63×88 mm card with the same block. |
| 2 | Automatic plant watering | **PASS** (electronics, enclosure, firmware) | Adafruit 4026 soil sensor (I2C), Adafruit 4547 pump on a PN2222A low-side driver at GPIO25, display, cable exit. Shell 69×53×66 mm. 256/500 mA. |
| 3 | Adjustable phone stand | **PARTIAL** | The stand builds with zero FAIL findings and a mesh taller than 40 mm. It is **not physically adjustable**: the template has one parametric rest angle (strict xfail). |
| 4 | Temperature monitor | **PASS** | Adafruit 2652 BME280 and OLED share I2C through the bus strip. The alert threshold of 30 °C is parsed from the prompt into `config.h`. 4 vents next to the sensor shelf. 151/500 mA. |
| 5 | Automatic pet feeder | **PARTIAL** | Electronics, firmware and enclosure pass: SG92R servo on GPIO25, manual-feed button on GPIO26 (Omron B3F-4055), 12 h interval from "twice a day". The servo's 700 mA budgeted stall exceeds USB, so it auto-selects the Adafruit 1995 5 V 2.5 A supply (820/2500 mA). **No hopper, gate or food path geometry** (strict xfail). |

Latest run, with PlatformIO 6.2.0 installed: `pytest tests/test_mvp_acceptance.py` gives 8 passed and 2 xfailed (the expected failures listed above), including four real ESP32 builds.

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

### Live AI runs of the benchmark (`scripts/run_prompt.py`, OpenAI gpt-4.1-mini)

With the generic block, the engine knows nothing about coins, so the AI has to research the sizes and values itself.
The first live runs exposed four bugs, all fixed above:
- The AI asked for the sizes instead of building, and the guard turned that question into a display-only box.
- A repair replaced the whole product to satisfy a mass limit the AI had invented.
- A repaired design reused an earlier design's firmware build.
- All values were left at 0, so the display would have shown a count, not a total.

Final four runs after the fixes (`output/runs/money-box-live-11` to `-14`):

| Run | Result | Coins chosen | Sources the AI cited |
| --- | --- | --- | --- |
| 11 | NEEDS_REVISION: 53 PASS, **1 FAIL** | penny to half dollar | 31 U.S.C. § 5112 |
| 12 | PARTIALLY_VERIFIED: 54 PASS, 0 FAIL | dollar, half dollar, quarter, nickel, penny | US Mint coin specifications |
| 13 | PARTIALLY_VERIFIED: 53 PASS, 0 FAIL | penny to half dollar, values in ¢ | US Mint coin specifications |
| 14 | PARTIALLY_VERIFIED: 53 PASS, 0 FAIL (the first attempt left the values out; `SYS_REQUEST_MATCH` failed and the repair fixed it) | penny to half dollar | a coin size chart site |

All four built the full product: 5 coin slots with sensors, a display, firmware with a value total, and a real ESP32
image. The sizes match the published US coin specifications in every run.

Run 11's failure is a 400 g shell mass limit the AI invented ("for ease of use"); the shell weighs about 414 g
and the repair did not resolve it. The AI-written tests are not tied to anything the user asked for.

Not verified: whether each cited page actually states the number taken from it. Nothing checks the AI's citations.
For example, 31 U.S.C. § 5112 gives diameters but, as far as I know, not thicknesses.

Package contents:
  - `engineering-specification.json`, `requirements.json`, `product-specification.json`
  - `mechanical/` with assembly and per-part STEP, STL, 3MF and GLB files, plus printable shell and base
  - `electronics/` with `bom.csv` (manufacturer, MPN, supplier), `pin-map.csv`, `wiring.md` and `wiring-diagram.json`
  - `firmware/` with the PlatformIO project, host tests, `build.log` and `build-report.json`
  - `manufacturing/assembly-instructions.md`
  - `validation/feasibility.md`, `report.json` and `engineering-evidence.json`

## Verified, assumed, and physical tests

- **Verified by computation:**
  - OCCT solid checks: item passage, beam aperture coverage, slot clearance, bin capacity, display window, port access, collisions, watertight meshes
  - The pin map follows the Espressif GPIO rules (no strapping, flash or input-only misuse)
  - I2C addresses are unique
  - Power sums against stated module currents
  - Firmware pins agree with the spec, the sources compile against stubs, the logic tests run (21 checks for the money box), and the real ESP32 image builds and fits flash
- **Sourced facts:** each part's page URL and the facts read from it are listed in `craftors/parts.py` and the BOM. Item sizes are not part of the engine. Each comes with the `source_url` the request or the AI's research gave, and every package lists them as assumptions to check against real items.
- **Assumptions (listed in every package):**
  - The DevKitC outline is nominal, because no official mechanical drawing was found.
  - ESP32 radio-off peak current: 120 mA, budgeted.
  - SG92R running/stall current: 250/700 mA, budgeted; it is not stated by the seller.
  - Pump flow rate.
  - The pump sees about 3.1 V through the driver.
  - The tact switch envelope.
  - Adafruit 1995 was out of stock when checked. Any 5 V ≥ 2 A Micro-USB supply works.
- **Physical tests required:** detection reliability per item and drop speed, display legibility, actual current draw, print fit of pockets and carrier, pump volume per run, servo torque, and the stall path through the DevKitC 5 V pin.

## Remaining failures and blockers

1. **Firmware on hardware:** the ESP32 image builds, but it has not been flashed to a board. Sensor timing, display output and persistence across power cycles are bench tests. In Docker, target builds need the image built with `--build-arg CRAFTORS_PLATFORMIO=1`, which grows the backend image from 3.8 GB to 13.9 GB (measured; its four warm-up builds passed on Linux); without it the check reports UNKNOWN.
2. **Pet feeder mechanism:** no hopper, rotating gate or chute geometry, and no dispense-path check. The servo sits outside the box.
3. **Adjustable phone stand:** no hinge, ratchet or multi-angle rest. "Adjustable" is currently a design-time parameter.
4. **Windows Smart App Control** sometimes blocks freshly compiled host-test binaries. This is reported as UNKNOWN, not PASS. Linux Docker (now with `g++`) runs them.
5. One slot per item. Items are not validated: a smaller item pushed into a larger slot counts at that slot's value. This is noted in the assumptions.
6. **Live AI variance:** 4 of 4 final runs built the full money box, and 3 of 4 finished with no failures. AI-invented tests (such as the mass limit) can still fail a design the user did not constrain.
7. **Citations are unchecked:** item sizes carry the source the AI cited, but nothing fetches the page to confirm the numbers.
8. **Older coin cap feature:** the earlier `fit_lid` cap feature still has its own US coin slot table (`openings.py`, from PR #2). It is separate from the system tool.

## Reproduce

```powershell
.venv\Scripts\python -m pytest tests/test_mvp_acceptance.py -q
```

```powershell
.venv\Scripts\python scripts/run_prompt.py "I want to create a money box with five slots for five different coin denominations, sensors that detect inserted coins, and a display showing the total monetary value." --out output/runs/money-box
```
