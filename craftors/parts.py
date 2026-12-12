"""Orderable parts for synthesized electromechanical products, with the source of every specification.

Each record separates values a manufacturer page states ("verified", with its URL) from values the design had to
assume ("assumed", with the reason). Nothing here is a guess presented as a specification: a value no source
states is listed under "assumed" and surfaces as a finding that requires a physical check.

The records register CAD envelopes in the shared catalog, so the CAD, wiring, BOM and firmware read one entry.
Coin sizes: US Mint nominal values as quoted on the Wikipedia coin articles (usmint.gov refused automated
access when this table was checked on 2026-12-10). Confirm against usmint.gov before tooling.
"""
from .catalog import CATALOG

ADAFRUIT = "Adafruit Industries"
ESP32_GPIO = "https://docs.espressif.com/projects/esp-idf/en/stable/esp32/api-reference/peripherals/gpio.html"
DEVKITC = "https://docs.espressif.com/projects/esp-dev-kits/en/latest/esp32/esp32-devkitc/user_guide.html"


def record(key, name, category, dimensions, pins, *, manufacturer, mpn, supplier, verified, assumed=(),
           datasheet=None, sold_as=None, color="#2f6f5e", **electrical):
    return {
        "id": key, "name": name, "category": category, "dimensions": dimensions, "mounting_points": (),
        "connectors": (), "pins": pins, "manufacturer": manufacturer, "model": mpn, "datasheet": datasheet or supplier,
        "provenance": "Manufacturer page values; see verified and assumed fields.", "geometry": "Envelope from stated size",
        "color": color, "supplier": supplier, "verified": verified, "assumed": list(assumed), "sold_as": sold_as,
        **electrical,
    }


PART_RECORDS = [
    record("ir-beam-emitter", "IR break-beam emitter (3 mm)", "Sensors", (10, 20, 8), {"vcc": 3.3, "gnd": 0},
           manufacturer=ADAFRUIT, mpn="2167", supplier="https://www.adafruit.com/product/2167",
           datasheet="https://cdn-shop.adafruit.com/product-files/2167/C2916.pdf", sold_as="ir-beam-pair",
           verified={"supply_v": "3.3-5.5 V", "emitter_current": "10 mA at 3.3 V, 20 mA at 5 V",
                     "range": "about 25 cm", "cable": "230 mm", "overall_size": "20 x 10 x 8 mm"},
           assumed=["The 20 x 10 x 8 mm size is stated for the product, not per housing or by axis. The pocket "
                    "allows 20 mm along the beam, the largest reading."],
           supply_v=(3.3, 5.5), current_ma=10, peak_ma=10, dissipation_w=0.033, max_temp_c=60, color="#30343a"),
    record("ir-beam-receiver", "IR break-beam receiver (3 mm)", "Sensors", (10, 20, 8),
           {"vcc": 3.3, "gnd": 0, "out": 3.3},
           manufacturer=ADAFRUIT, mpn="2167", supplier="https://www.adafruit.com/product/2167",
           datasheet="https://cdn-shop.adafruit.com/product-files/2167/C2916.pdf", sold_as="ir-beam-pair",
           verified={"output": "open collector, needs a pull-up (a microcontroller's internal pull-up works)",
                     "response_time": "< 2 ms", "sink_current": "100 mA", "wires": "black GND, red power, white signal"},
           assumed=["Receiver supply current is not stated; 1 mA is budgeted."],
           supply_v=(3.3, 5.5), current_ma=1, peak_ma=1, dissipation_w=0.003, max_temp_c=60, color="#30343a"),
    record("oled-128x64", "0.96 in 128x64 OLED, STEMMA QT", "Displays", (29.2, 26.7, 6.2),
           {"vcc": 3.3, "gnd": 0, "sda": 3.3, "scl": 3.3},
           manufacturer=ADAFRUIT, mpn="326", supplier="https://www.adafruit.com/product/326",
           datasheet="https://learn.adafruit.com/monochrome-oled-breakouts",
           verified={"board": "29.2 x 26.7 mm, 6.2 mm thick", "screen_area": "26.6 x 19 mm",
                     "interface": "I2C by default (SPI by jumper)", "i2c_address": "0x3C or 0x3D by jumper",
                     "controller": "SSD1306 (Adafruit 128x64 OLED guide)", "logic": "3 V or 5 V microcontrollers",
                     "current": "about 20 mA in practice"},
           assumed=["The screen's offset on the board is not stated. The window is centered with a 1 mm margin.",
                    "The firmware uses address 0x3C, the jumper default."],
           supply_v=(3.0, 5.5), current_ma=20, peak_ma=30, dissipation_w=0.07, max_temp_c=70,
           screen=(26.6, 19.0), color="#1c2833"),
    record("bme280-board", "BME280 temperature, humidity and pressure board", "Sensors", (25.2, 18.0, 4.6),
           {"vin": 3.3, "gnd": 0, "sda": 3.3, "scl": 3.3},
           manufacturer=ADAFRUIT, mpn="2652", supplier="https://www.adafruit.com/product/2652",
           verified={"board": "25.2 x 18.0 x 4.6 mm", "interface": "I2C or SPI", "temperature_accuracy": "±1.0 °C",
                     "logic": "3.3 V regulator and level shifting for 3 V or 5 V logic"},
           assumed=["The I2C address is not stated on the product page; the firmware uses 0x77, the Adafruit "
                    "library default. Supply current is not stated; 1 mA is budgeted."],
           supply_v=(3.0, 5.5), current_ma=1, peak_ma=1, dissipation_w=0.003, max_temp_c=85),
    record("soil-sensor-i2c", "Capacitive soil moisture sensor, I2C", "Sensors", (76.2, 14.0, 7.0),
           {"vin": 3.3, "gnd": 0, "sda": 3.3, "scl": 3.3},
           manufacturer=ADAFRUIT, mpn="4026", supplier="https://www.adafruit.com/product/4026",
           verified={"size": "76.2 x 14.0 x 7.0 mm", "interface": "I2C on a 4-pin JST PH connector",
                     "supply": "3-5 V", "reading": "about 200 (very dry) to 2000 (very wet)"},
           assumed=["The I2C address is not stated on the product page; the firmware uses 0x36, the Adafruit seesaw "
                    "soil library default. Supply current is not stated; 5 mA is budgeted."],
           supply_v=(3.0, 5.5), current_ma=5, peak_ma=5, dissipation_w=0.02, max_temp_c=85, color="#2a2a2a"),
    record("pump-3v", "Submersible 3 V DC water pump", "Motors", (45.0, 23.5, 23.5), {"positive": None, "negative": None},
           manufacturer=ADAFRUIT, mpn="4547", supplier="https://www.adafruit.com/product/4547",
           verified={"voltage": "3 V", "current": "100 mA", "body": "45 mm long, 23.5 mm diameter", "wire": "1 m"},
           assumed=["Flow rate is not stated. Watering volume per run must be measured.",
                    "Rated 3 V; it runs from the 3.3 V rail through the driver transistor (about 0.2 V drop), so it "
                    "sees about 3.1 V. Check pump temperature on the bench."],
           supply_v=(2.5, 3.6), current_ma=100, peak_ma=100, dissipation_w=0.3, max_temp_c=40, color="#d9d9d9"),
    record("servo-sg92r", "Micro servo TowerPro SG92R", "Servos", (23.0, 11.0, 29.0),
           {"vcc": 5.0, "gnd": 0, "signal": 3.3},
           manufacturer=ADAFRUIT, mpn="169", supplier="https://www.adafruit.com/product/169",
           verified={"voltage": "4.8 V nominal, 3-6 V", "torque": "2.5 kg-cm", "speed": "0.1 s / 60° at 4.8 V",
                     "size": "23 x 11 x 29 mm", "travel": "about 180°"},
           assumed=["Current is not stated. 250 mA running and 700 mA stall are budgeted from typical micro servo "
                    "behavior and must be measured."],
           supply_v=(3.0, 6.0), current_ma=250, peak_ma=700, dissipation_w=0.3, max_temp_c=60, color="#1f5fa8"),
    record("power-bus", "Power and I2C bus strip: 2.54 mm stripboard with male header rails", "PCBs", (30.0, 10.0, 10.0),
           {"v3v3": 3.3, "vin": 5.0, "gnd": 0, "sda": 3.3, "scl": 3.3},
           manufacturer="Standard part, any maker", mpn="2.54 mm stripboard 30 x 10 mm (4 strips) + up to 43 male header pins",
           supplier=None, verified={},
           assumed=["Cut from standard 2.54 mm stripboard; solder one header row per rail used (3V3, 5V, GND, and SDA/SCL when "
                    "two or more I2C devices share the bus).",
                    "Four strips carry five rails: the fourth strip is cut at its middle hole, with SDA on one side and SCL on "
                    "the other. Check the cut for continuity before power-up."],
           color="#b08d57"),
    record("npn-driver", "Low-side pump driver: PN2222A, 1 kΩ base resistor, 1N4001 flyback diode", "Switches",
           (12.0, 8.0, 6.0), {"in": 3.3, "gnd": 0, "load_n": None},
           manufacturer="Standard parts, any maker", mpn="PN2222A + 1 kΩ + 1N4001",
           supplier="https://www.onsemi.com/download/data-sheet/pdf/pn2222a-d.pdf",
           verified={},
           assumed=["Standard discrete parts. Their ratings were not re-checked in this run: confirm the "
                    "PN2222A collector current rating against the 100 mA pump before ordering."],
           current_ma=1, peak_ma=1, dissipation_w=0.03, max_temp_c=85, color="#3b3b3b"),
]

for item in PART_RECORDS:
    CATALOG[item["id"]] = item

CATALOG["esp32-devkit"].update({
    "manufacturer": "Espressif Systems", "model": "ESP32-DevKitC-32E", "supplier": DEVKITC, "datasheet": DEVKITC,
    "verified": {"power": "Micro USB (default), 5V pin, or 3V3 pin: use only one",
                 "usb": "Micro-B", "input_only_gpio": "34-39, no pull-ups",
                 "flash_gpio": "6-11 connect to SPI flash; 16-17 on modules with PSRAM",
                 "adc2": "ADC2 cannot be used while Wi-Fi is active"},
    "peak_no_radio_ma": 120,
    "peak_no_radio_basis": "Radio off. The ESP32 datasheet lists 20-68 mA for the chip with the radio off (modem "
                           "sleep, 240 MHz); 120 mA adds the board's regulator, USB bridge and LED. Measure it.",
    "assumed": ["With Wi-Fi and Bluetooth off, 120 mA peak is budgeted for the board (ESP32 datasheet modem-sleep "
                "current plus board overhead); measure it on the bench.",
                "Espressif's outline drawing was not retrieved. The 55 x 28 mm envelope and the 18 mm header "
                "clearance below the board are nominal: check the board carrier against the physical board.",
                "The 3V3 regulator rating is not stated in the user guide. The design keeps the 3V3 load under 300 mA."],
})

# GPIO allocation for the ESP32-DevKitC. Strapping pins (0, 2, 5, 12, 15) and flash pins (6-11) are never
# assigned; 16 and 17 are last because modules with PSRAM use them.
ESP32_PINS = {
    "input_pullup": ["gpio25", "gpio26", "gpio27", "gpio32", "gpio33", "gpio13", "gpio14", "gpio4", "gpio18",
                     "gpio19", "gpio23", "gpio16", "gpio17"],
    "output": ["gpio25", "gpio26", "gpio27", "gpio13", "gpio14", "gpio4", "gpio18", "gpio19", "gpio23", "gpio16",
               "gpio17"],
    "i2c": {"sda": "gpio21", "scl": "gpio22"},
    "input_only": ["gpio34", "gpio35", "gpio36", "gpio39"],
}
STRAPPING = {"gpio0", "gpio2", "gpio5", "gpio12", "gpio15"}
FLASH = {f"gpio{i}" for i in range(6, 12)}
for pin in ("gpio34", "gpio35", "gpio36", "gpio39"):
    CATALOG["esp32-devkit"]["pins"][pin] = 3.3


def sourcing(key):
    """A BOM sourcing row for a catalog part: manufacturer, MPN, supplier link and what is verified."""
    data = CATALOG.get(key, {})
    if not data.get("manufacturer"):
        # Older catalog modules keep their recorded manufacturer part in the electronics sourcing table.
        from .electronics import SOURCING
        known = SOURCING.get(key, {})
        return {"manufacturer": known.get("manufacturer"), "mpn": known.get("mpn"),
                "supplier": known.get("datasheet"), "datasheet": known.get("datasheet"),
                "verified": {}, "assumed": [f"Envelope {data.get('dimensions')} mm is nominal; verify against the "
                                            "datasheet."] if data else []}
    return {"manufacturer": data.get("manufacturer"), "mpn": data.get("model"), "supplier": data.get("supplier"),
            "datasheet": data.get("datasheet"), "verified": data.get("verified", {}), "assumed": data.get("assumed", [])}
