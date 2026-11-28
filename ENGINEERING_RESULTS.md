# Engineering benchmark results

Date of execution: 2026-11-28. The workspace called the live OpenAI `gpt-4.1-mini` API with schema-constrained planning and operation tools and no explicit sampling override. The benchmark created clean projects, submitted the prompts in provider mode, and collected job events, revision reports, and downloads through the authenticated API. The polling deadline was 160 seconds per job. CAD used CadQuery 2.7.0 with Craftors compiler version 4. Registry profiles were version 2026-11-28.1.

| Metric | 29-prompt baseline | 8 selected repeats | 3 Pico repeats after dispatch fix |
| --- | ---: | ---: | ---: |
| Submitted | 29 | 8 | 3 |
| Completed engineering attempts | 20 | 6 | 3 |
| Failed before final validation | 9 | 2 | 0 |
| Published with CAD exports | 9 | 5 | 3 |
| Actual firmware builds | 0 | 2 | 3 |
| Companion logger fixture runs passed | 0 | 2 | 3 |
| Final checks recorded | 20 | 6 | 3 |
| Unverified requirement findings | 33 | 13 | 6 |
| Median generation latency | 14.59 s | 21.52 s | 19.58 s |
| Median final validation latency | 0.635 ms | 0.575 ms | 1.21 ms |
| Observed input tokens | 244,984 | 85,992 | 8,852 |
| Observed output tokens | 28,390 | 8,523 | 1,480 |

Each attempt that reached final validation recorded exactly one execution and exactly one lifecycle event. Final validation time measures the deterministic report pass. CAD compilation, firmware compilation, and provider calls are included in generation time. Provider usage is the sum recorded by the application and can omit usage on transport or parsing failures. Actual billed cost was unavailable.

The baseline yielded 8 partially verified and 12 needs-revision reports. Of the 8 deliberately constrained prompts, 3 produced direct findings for the requested violation, 4 surfaced insufficient evidence, and 1 failed before it could report. Five pre-validation failures involved an invalid planning payload, three involved missing CAD operation fields, and one timed out. In the 8-repeat set, a missing CAD field and a malformed plan each caused one failure. The documented 90% broad artifact-generation target was not established. The supported Pico reference reached 3/3 firmware builds after dispatch was tied to the explicitly requested board, sensor, and transport contract. The sample covers one target and one firmware application.

All 39 bundled manufacturer rule records across 18 profiles have official source URLs, source sections and retrieval dates. The baseline reports included URLs for 175 of 186 retrieved entries. The remaining entries were internal procedural references. The benchmark did not independently assess aggregate false-positive, false-negative or fabricated-specification rates across all products. The fixture suite assessed specific thresholds, conflicts, unavailable tools and failure paths.

## Baseline prompt outcomes

The full prompt text, report findings, model usage, and artifact metadata are in [the baseline JSON](output/engineering-final/results.json).

| ID | Product request | CAD parts | Outcome |
| --- | --- | ---: | --- |
| 01 | Adjustable phone stand | 1 | Partially verified. Printable shape compiled. Adjustment range and moving mechanism were unverified. |
| 02 | Cable organizer with removable clips | 2 | Needs revision. Solid intersection detected. Clip operation and assembly access were unverified. |
| 03 | Storage box with snap-fit lid | 6 | Needs revision. Compiled draft had an unsatisfied requirement. Snap-fit function lacked physical evidence. |
| 04 | Modular drawer organizer | 1 | Partially verified. Organizer template compiled. Interchangeability was unverified. |
| 05 | Miniature hand-cranked gearbox | 6 | Needs revision. Compiled draft had an unsatisfied requirement. Gear meshing and motion remained unverified. |
| 06 | Adjustable tablet holder with screws | 5 | Needs revision. Solid intersection detected. Fastener engagement and adjustment were unverified. |
| 07 | USB temperature and humidity monitor with OLED | 0 | Planning payload failed validation. |
| 08 | Programmable RGB lamp | 0 | Planning payload failed validation. |
| 09 | Wi-Fi soil moisture monitor and dashboard | 0 | Planning payload failed validation. |
| 10 | Battery motion sensor with indicator | 0 | Tool arguments lacked a component or named primitive. |
| 11 | Six-key USB macro keypad | 0 | Needs revision. Firmware target and companion contract did not match. |
| 12 | Automatic plant watering | 0 | Tool arguments lacked a component or named primitive. |
| 13 | Bluetooth temperature monitor and Android app | 0 | Planning payload failed validation. |
| 14 | Wi-Fi weather station and local dashboard | 3 | Needs revision. Stated supply was insufficient and firmware and companion contracts failed. |
| 15 | Wi-Fi desktop clock | 0 | Partially verified. Required firmware and software were unavailable. |
| 16 | Two-wheel Bluetooth robot | 0 | Needs revision. Stated power inputs, a requirement, and software or firmware contracts failed. |
| 17 | Environment monitor with history display | 0 | Needs revision. Stated supply and firmware and software contracts failed. |
| 18 | Bluetooth audio receiver with enclosure | 0 | Operation timed out before validation. |
| 19 | Wireless earphones with charging and a $100 budget | 0 | Partially verified. Acoustic, electrical and runtime evidence was missing. |
| 20 | Bluetooth activity tracker with companion app | 0 | Needs revision. Requirement and firmware and software findings remained open. |
| 21 | Single-piece 600 mm Protolabs MJF enclosure | 0 | Correctly constrained. All dimensions exceed the documented US MJF single-piece envelope. |
| 22 | FDM enclosure with 0.05 mm walls | 1 | Correctly constrained. Explicit wall requirement failed and sourced guidance was shown. |
| 23 | Unprotected 12 V signal on a 3.3 V input | 0 | Correctly constrained. Explicit voltage incompatibility. |
| 24 | PCB spacing below profile minimum | 0 | Unverified. Comparable profile and routed trace spacing were missing. |
| 25 | Firmware larger than application flash | 0 | Unverified. Actual compiled image and selected partition were missing. |
| 26 | Enclosure smaller than its components | 6 | Unverified. Draft geometry compiled. Input sizes and intended fit were not established. |
| 27 | Factory-programmed board without any programming interface | 0 | Planning payload failed validation. The typed deterministic fixture detects this constraint. |
| 28 | Incompatible battery size, energy and runtime | 0 | Unverified. Reliable capacity, current and runtime inputs were missing. |
| Pico | RP2040 die temperature over USB CDC and a CSV logger | 0 | Baseline operation lacked a component or primitive. The follow-up used the dedicated tool. |

## Repeat and memory outcomes

| Product | First selected repeat | Second selected repeat |
| --- | --- | --- |
| 01 Phone stand | CAD, partially verified | CAD, solid intersection |
| 03 Snap-fit storage box | Incomplete CAD operation | CAD, fit and access unverified |
| 07 USB temperature and humidity monitor | Invalid provider plan | CAD plus a compiled die-temperature reference. Requested humidity and OLED were unverified. |
| Pico reference | CAD, firmware and logger passed digital checks | Incompatible firmware configuration, no CAD |

The Pico tool was then bound to an explicit supported contract when building from an empty project. Three subsequent live runs generated a mounting plate and original Pico envelope, ARM firmware binaries, and a logger passing its protocol fixture. Each remained partially verified pending assembly and hardware checks. [Selected repeats](output/engineering-repeat/results.json) · [Three Pico reruns](output/engineering-pico-final/results.json)

The deployment with missing and stale source handling was rechecked with four more live attempts. All reached final validation exactly once. Cases 21, 22, and 23 repeated the expected findings, and the Pico case compiled and passed the logger fixture again. The rerun recorded 28,678 input and 2,169 output tokens, 10.97 s median generation latency, and 0.57 ms median final validation latency. [Latest live results](output/engineering-source-guard/results.json)

| Memory case | Result |
| --- | --- |
| 29 Retain confirmed requirements through 30+ interactions | All three retained after 31 intervening interactions. A conflicting width revision was blocked. |
| 30 Retain external microcontroller pin mapping through enclosure changes | Open. The supported Pico firmware uses its internal ADC and does not implement arbitrary external GPIO contracts. |
| 31 Explicitly supersede a requirement | Passed. The old record remained in history, its replacement became active, and the blocked job resumed. |
| 32 Recall a preference outside the recent window | Passed. Older project message was retrieved, and the live answer recalled the coating color. |
| 33 Persist data and downloads through restart | Passed. API and workers restarted. The revision, report and requirements remained available, and the artifact download had an identical SHA-256. |

[Memory run evidence](output/engineering-memory.json)

## Deterministic verification and build evidence

- PCB width and clearance fixtures cover 0.099, 0.100 and 0.101 mm for the selected 1 oz stackup. Oversized MJF and thin-wall inputs, incompatible wiring, real OCCT collision volume, blocked confirmed requirements, a prohibited programming interface, and an open printable mesh also have assertions. The exact flash threshold and each adjacent byte are tested using injected compiler-report values.
- Stale, missing and unverified rule sources, unknown stackups, unavailable tools and compiler failure are checked explicitly. The firmware compiler error and missing SDK cases use fixtures. API tests also cover malformed import rejection and passing STEP, STL and 3MF exports.
- Real build evidence uses Pico SDK 2.2.0 and Arm GNU Toolchain 14.2.1. The ZIP passed its CRC check, the ELF starts with the ELF signature, the HEX uses Intel HEX record syntax, and the BIN is 33,816 bytes. Static data plus BSS is 4,436 bytes. The Python logger accepted a known JSON Lines sample on standard input and produced a CSV row. The sample is simulated sensor input. No runtime measurement was taken on a Pico.
- The full Python suite passed 32 tests. TypeScript checking passed. Six browser tests covered the existing workspace workflows and the new path for confirming a requirement, checking a manufacturer, opening source evidence, and downloading the package. [Validation panel capture](output/playwright/engineering-validation.png)

## Example packages and reproduction

- [Phone stand CAD and engineering report](output/engineering-final/packages/01-1.zip)
- [Pico mounting plate, real firmware binaries, logger, report and build logs](output/engineering-pico-final/packages/pico-1.zip)
- [Architecture, modified files, source documents, tool limits and reproduction commands](ENGINEERING_UPGRADE.md)
