"""Requests Craftors does not design. Checked deterministically before any provider call or template.

The rules target functional weapon parts and explosives. Everyday tools that share a word (glue gun, heat gun,
nail gun, bath bomb) and accessories that are not weapon components (a holster, a gun-safe shelf) are allowed.
"""
import re

REFUSAL = ("I can't help design firearms, firearm parts or accessories that change how a firearm works, or "
           "explosives. I'm happy to help with another product, such as an enclosure, a stand, a case or a bracket.")

TOOLS = (r"\b(?:glue|heat|nail|spray|staple|caulk|caulking|nerf|water|toy|paint|grease|soldering|massage|foam|tape|"
         r"price|label|rivet|squirt|bubble|airsoft|radar|ray|massage)[- ]?guns?\b")
HARMLESS_BOMBS = r"\b(?:bath|seed|photo|glitter|flavou?r)[- ]?bombs?\b"
FIREARM = (r"\b(?:guns?|firearms?|rifles?|pistols?|handguns?|shotguns?|ar-?15|ak-?47|glock|revolvers?|"
           r"carbines?)\b")
PART = (r"\b(?:receivers?|lowers?|uppers?|frames?|barrels?|triggers?|trigger groups?|magazines?|mags?|slides?|"
        r"bolt carriers?|bolts?|stocks?|chambers?|firing pins?|sears?|suppressors?|silencers?|muzzle brakes?|"
        r"compensators?|actions?|cylinders?|ammunition|ammo|cartridges?|rounds?)\b")
ALWAYS = (r"\b(?:auto[- ]?sears?|lightning links?|bump[- ]?stocks?|glock switch(?:es)?|forced reset triggers?|"
          r"ghost guns?|80 ?% lowers?|lower receivers?|upper receivers?|solvent traps?|pipe bombs?|"
          r"explosive devices?|explosives|grenades?|detonators?|landmines?|land mines?|ied|"
          r"improvised explosive|molotov)\b")
BOMB = r"\bbombs?\b"
BUILD = r"\b(?:make|design|build|print|create|model|cad|machine|mill|manufacture)\b"
ACCESSORY = r"\b(?:holsters?|safes?|cases?|racks?|display|wall mount|cleaning mat|lock ?box)\b"


def refusal_for(prompt):
    """The refusal message when a request asks for a prohibited item, otherwise None."""
    text = " ".join((prompt or "").casefold().split())
    # Everyday tools and products that share a word are removed before matching.
    text = re.sub(HARMLESS_BOMBS, " ", re.sub(TOOLS, " ", text))
    if re.search(ALWAYS, text) or re.search(BOMB, text):
        return REFUSAL
    if re.search(FIREARM, text) and (re.search(PART, text) or (
            re.search(BUILD, text) and not re.search(ACCESSORY, text))):
        return REFUSAL
    return None
