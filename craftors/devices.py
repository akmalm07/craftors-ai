"""Reference device envelopes for fitted accessories such as phone cases.

Coordinates are device-local millimeters, right-handed and Z-up: X is the device width, +Y points to the
top edge (camera end), Z=0 is the flat back plane, and the display faces +Z. Viewed from the front, the
left side is -X.

Only overall body width, height (Y length), depth and weight come from the cited manufacturer pages.
Corner radii, camera plateau footprints, button positions and port openings are ENGINEERING
APPROXIMATIONS chosen with generous margins for a first fitted draft. Verify them against the
manufacturer's accessory design guidelines or a physical device before production tooling.
"""
import re

APPROXIMATION = ("Body width, height, depth and weight come from the cited Apple specifications. Corner radius, "
                 "camera plateau, button and port locations are approximations with added margins. Verify them "
                 "against Apple's Accessory Design Guidelines or a physical device before production.")


def _pro(width, length, depth, weight, source, name, device_id, announced):
    """Pro-style body with a full-width camera plateau and Camera Control."""
    top = length / 2
    return {
        "id": device_id, "name": name, "manufacturer": "Apple", "announced": announced,
        "width": width, "length": length, "depth": depth, "weight_g": weight,
        "corner_radius": 10.5, "edge_radius": 1.2, "source_url": source,
        "camera": {"center": (0.0, top - 3.0 - 21.0), "size": (width - 5.0, 42.0), "corner_radius": 6.0,
                   "protrusion": 3.6},
        "features": [
            {"id": "action_button", "side": "left", "center": top - 33.0, "length": 9.0, "height": 3.6,
             "protrusion": 0.6, "kind": "button"},
            {"id": "volume_buttons", "side": "left", "center": top - 55.0, "length": 31.0, "height": 3.6,
             "protrusion": 0.6, "kind": "button"},
            {"id": "side_button", "side": "right", "center": top - 50.0, "length": 18.0, "height": 3.6,
             "protrusion": 0.6, "kind": "button"},
            {"id": "camera_control", "side": "right", "center": -top + 50.0, "length": 19.0, "height": 4.0,
             "protrusion": 0.1, "kind": "control"},
            {"id": "usb_c_port", "side": "bottom", "center": 0.0, "length": 9.2, "height": 3.4,
             "protrusion": 0.0, "kind": "port"},
            {"id": "speaker_grille", "side": "bottom", "center": 17.0, "length": 14.0, "height": 2.4,
             "protrusion": 0.0, "kind": "acoustic"},
            {"id": "microphone_grille", "side": "bottom", "center": -17.0, "length": 14.0, "height": 2.4,
             "protrusion": 0.0, "kind": "acoustic"},
        ],
        "provenance": APPROXIMATION,
    }


def _standard(width, length, depth, weight, source, name, device_id, announced):
    """Standard body with a vertical dual-camera island in the upper corner."""
    top = length / 2
    profile = _pro(width, length, depth, weight, source, name, device_id, announced)
    # Viewed from the back the camera is upper-left, which is +X in front-view coordinates.
    profile.update(corner_radius=10.0, edge_radius=1.0,
                   camera={"center": (width / 2 - 4.0 - 12.5, top - 4.0 - 20.0), "size": (25.0, 40.0),
                           "corner_radius": 10.0, "protrusion": 2.6})
    return profile


DEVICES = {profile["id"]: profile for profile in [
    _standard(71.5, 149.6, 7.95, 177, "https://support.apple.com/en-us/125089", "iPhone 17", "iphone-17", "2025-09-09"),
    _pro(71.9, 150.0, 8.75, 206, "https://support.apple.com/en-us/125090", "iPhone 17 Pro", "iphone-17-pro", "2025-09-09"),
    _pro(78.0, 163.4, 8.75, 233, "https://support.apple.com/en-us/125091", "iPhone 17 Pro Max", "iphone-17-pro-max",
         "2025-09-09"),
    _pro(71.9, 150.0, 8.75, 211, "https://www.apple.com/iphone-18-pro/specs/", "iPhone 18 Pro", "iphone-18-pro",
         "2026-09-09"),
    _pro(78.0, 163.4, 8.75, 249, "https://www.apple.com/iphone-18-pro/specs/", "iPhone 18 Pro Max", "iphone-18-pro-max",
         "2026-09-09"),
]}
# Requested names whose exact model has no published specification in the reviewed registry.
UNPUBLISHED = {
    "iphone-18": ("iphone-18-pro", "Apple has not published a base iPhone 18 in the reviewed registry "
                  "(checked 2026-11-28). This draft uses the announced iPhone 18 Pro body (150.0 × 71.9 × 8.75 mm). "
                  "Confirm the model or supply the published dimensions."),
}


def device(device_id):
    if device_id not in DEVICES:
        raise ValueError(f"Device '{device_id}' is not in the reference registry. Choose one of: {', '.join(DEVICES)}.")
    return DEVICES[device_id]


def resolve(text):
    """Return (device_id, note) for the device named in free text, or (None, None)."""
    if not text:
        return None, None
    query = text.casefold().replace("‑", "-")
    match = re.search(r"\biphone\s*-?\s*(1[6-9])(?:\s*-?\s*(pro\s*-?\s*max|pro|plus|air|e))?\b", query)
    if not match:
        return None, None
    generation, variant = match[1], re.sub(r"[\s-]+", "-", match[2] or "").strip("-")
    key = f"iphone-{generation}" + (f"-{variant}" if variant else "")
    if key in DEVICES:
        return key, None
    if key in UNPUBLISHED:
        return UNPUBLISHED[key]
    return None, f"No reviewed reference envelope exists for {match[0].strip()}. Supported devices: {', '.join(DEVICES)}."


def summary(device_id):
    """Concise, provider-safe device description used as planning context."""
    profile = device(device_id)
    return {key: profile[key] for key in ("id", "name", "width", "length", "depth", "weight_g", "corner_radius",
                                           "camera", "source_url", "provenance")} | {
        "features": [{key: row[key] for key in ("id", "side", "kind")} for row in profile["features"]]}
