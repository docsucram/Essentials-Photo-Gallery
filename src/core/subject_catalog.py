"""Expanded Subject preset catalog (100 built-in concepts) & custom subject persistence.

Pure core/data module with zero Qt UI imports.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from src.utils.paths import get_app_data_dir


@dataclass(frozen=True, slots=True)
class SubjectPreset:
    """One semantic concept category with CLIP text prompts and calibrated score threshold."""

    key: str
    label: str
    category: str
    prompts: tuple[str, ...]
    threshold: float = 0.145
    is_custom: bool = False


# Original 12 default-pinned keys kept concise for out-of-the-box clarity.
DEFAULT_PINNED_SUBJECT_KEYS: tuple[str, ...] = (
    "family",
    "kids",
    "pets",
    "portraits",
    "food",
    "sports",
    "landscape",
    "night",
    "architecture",
    "beach",
    "nature",
    "documents",
)

EXPANDED_SUBJECT_PRESETS: tuple[SubjectPreset, ...] = (
    # --- People & Events ---
    SubjectPreset("family", "Family", "People & Events", ("a family photo together", "relatives gathered together"), 0.135),
    SubjectPreset("kids", "Kids", "People & Events", ("a photo of children playing or smiling", "toddlers and kids"), 0.135),
    SubjectPreset("portraits", "Portraits", "People & Events", ("a close-up portrait photograph of a person", "headshot portrait"), 0.15),
    SubjectPreset("baby", "Babies", "People & Events", ("a baby infant toddler photograph", "newborn baby portrait"), 0.145),
    SubjectPreset("group_photo", "Group Photos", "People & Events", ("a group photo of friends posing together", "crowd group shot"), 0.14),
    SubjectPreset("selfie", "Selfies", "People & Events", ("a close-up selfie photograph holding camera", "selfie portrait"), 0.145),
    SubjectPreset("wedding", "Weddings", "People & Events", ("a wedding bride groom ceremony celebration", "wedding reception"), 0.15),
    SubjectPreset("birthday", "Birthdays & Parties", "People & Events", ("birthday cake candles celebration party", "festive party balloons"), 0.145),
    SubjectPreset("concert", "Concerts & Stage", "People & Events", ("live music concert stage crowd lights", "band performing on stage"), 0.145),
    SubjectPreset("graduation", "Graduations", "People & Events", ("graduation cap and gown ceremony", "students graduating"), 0.15),
    SubjectPreset("couple", "Couples", "People & Events", ("a romantic couple hugging or posing together", "two partners smiling together outdoors", "husband and wife portrait"), 0.145),
    SubjectPreset("friends", "Friends", "People & Events", ("friends laughing and hanging out together", "small group of young adults socializing", "buddies smiling for a candid photo"), 0.14),
    SubjectPreset("costume", "Costumes & Halloween", "People & Events", ("people wearing halloween costumes or fancy dress", "carved pumpkin jack-o-lantern halloween decor", "cosplay or masquerade costume outfit"), 0.15),
    SubjectPreset("festival", "Festivals & Parades", "People & Events", ("street festival parade colorful floats crowd", "outdoor cultural festival celebration banners", "carnival fairground lights and people"), 0.145),
    # --- Nature & Weather ---
    SubjectPreset("landscape", "Landscape", "Nature & Weather", ("scenic landscape mountains hills countryside view", "panoramic nature scenery"), 0.145),
    SubjectPreset("nature", "Nature & Flowers", "Nature & Weather", ("flowers plants trees wildlife nature closeup", "botanical garden"), 0.13),
    SubjectPreset("beach", "Beach & Coast", "Nature & Weather", ("beach ocean coastline sea waves sand", "seaside vacation photo"), 0.13),
    SubjectPreset("night", "Night", "Nature & Weather", ("nighttime photograph city lights stars evening dark sky", "night scene"), 0.145),
    SubjectPreset("sunset", "Sunsets & Sunrises", "Nature & Weather", ("golden sunset sunrise glowing horizon sky", "colorful dusk sky"), 0.145),
    SubjectPreset("mountains", "Mountains", "Nature & Weather", ("mountain peaks alpine ridge hiking vista", "rocky mountain scenery"), 0.145),
    SubjectPreset("forest", "Forests & Woods", "Nature & Weather", ("forest trees woodland trail canopy", "tall pine forest"), 0.14),
    SubjectPreset("snow", "Snow & Winter", "Nature & Weather", ("snowy winter landscape frost ice", "snow covered trees hills"), 0.145),
    SubjectPreset("rain", "Rain & Clouds", "Nature & Weather", ("rainy weather wet streets umbrellas storm clouds", "dramatic clouds"), 0.145),
    SubjectPreset("waterfall", "Waterfalls", "Nature & Weather", ("waterfall cascade rushing river rocks", "waterfalls in forest"), 0.15),
    SubjectPreset("lake", "Lakes & Rivers", "Nature & Weather", ("calm lake reflection river pond water", "scenic lakeside view"), 0.14),
    SubjectPreset("garden", "Gardens & Parks", "Nature & Weather", ("flower garden backyard lawn park path", "blooming garden beds"), 0.14),
    SubjectPreset("stars", "Stars & Milky Way", "Nature & Weather", ("night sky stars milky way astrophotography", "moon and stars"), 0.15),
    SubjectPreset("autumn", "Autumn Foliage", "Nature & Weather", ("autumn fall foliage colorful orange red leaves", "trees with golden yellow autumn leaves", "forest path covered in fallen leaves"), 0.145),
    SubjectPreset("flowers", "Flowers & Blossoms", "Nature & Weather", ("close-up of colorful blooming flowers petals", "cherry blossom spring tree branches", "bouquet of fresh roses tulips flowers"), 0.145),
    SubjectPreset("desert", "Deserts & Dunes", "Nature & Weather", ("sandy desert dunes arid landscape", "cactus desert canyon red rock scenery", "sunlit sand ripples in vast desert"), 0.15),
    SubjectPreset("rainbow", "Rainbows", "Nature & Weather", ("colorful rainbow arc in the sky", "bright rainbow over landscape after rain"), 0.155),
    SubjectPreset("fog", "Fog & Mist", "Nature & Weather", ("foggy misty morning landscape", "trees and hills shrouded in thick fog", "atmospheric haze over valley or water"), 0.15),
    SubjectPreset("island", "Islands & Tropics", "Nature & Weather", ("tropical island palm trees turquoise water", "exotic beach cove coral reef clear sea", "paradise resort lagoon with palm trees"), 0.145),
    # --- Animals & Pets ---
    SubjectPreset("pets", "Pets", "Animals & Pets", ("a pet dog or cat animal photo", "cute dog or cat indoors or outdoors"), 0.13),
    SubjectPreset("dogs", "Dogs", "Animals & Pets", ("a dog puppy photograph", "golden retriever terrier pet dog"), 0.15),
    SubjectPreset("cats", "Cats", "Animals & Pets", ("a cat kitten photograph", "house cat indoors"), 0.15),
    SubjectPreset("birds", "Birds", "Animals & Pets", ("a wild bird perched or flying photograph", "birdwatching wildlife"), 0.15),
    SubjectPreset("wildlife", "Wildlife", "Animals & Pets", ("wild animal deer fox zoo safari wildlife", "nature wildlife animal"), 0.145),
    SubjectPreset("horses", "Horses", "Animals & Pets", ("horse pony equestrian riding pasture", "horses in field"), 0.155),
    SubjectPreset("insects", "Butterflies & Insects", "Animals & Pets", ("macro photo of a butterfly on a flower", "bee ladybug dragonfly insect close-up", "colorful wings of a moth or butterfly"), 0.155),
    SubjectPreset("marine_life", "Fish & Marine Life", "Animals & Pets", ("underwater fish coral reef aquarium", "jellyfish sea turtle dolphin marine life", "colorful tropical fish swimming"), 0.15),
    SubjectPreset("farm_animals", "Farm Animals", "Animals & Pets", ("cows sheep goats pigs in a farm pasture", "chickens roosters ducks on a farm", "livestock grazing in rural field"), 0.15),
    SubjectPreset("zoo", "Zoo & Exotic Animals", "Animals & Pets", ("elephant giraffe lion tiger at a zoo", "exotic wildlife panda koala kangaroo", "monkeys or bears in zoo enclosure"), 0.15),
    # --- Food & Drink ---
    SubjectPreset("food", "Food", "Food & Drink", ("a photograph of plated food, meal or dessert", "restaurant dish"), 0.135),
    SubjectPreset("coffee", "Coffee & Tea", "Food & Drink", ("coffee cup latte art mug cafe espresso", "tea cup saucer"), 0.15),
    SubjectPreset("dessert", "Desserts & Baking", "Food & Drink", ("cake pastry pie ice cream chocolate dessert", "sweet bakery"), 0.145),
    SubjectPreset("restaurant", "Dining & Restaurants", "Food & Drink", ("restaurant table dinner plates wine glasses", "eating out"), 0.14),
    SubjectPreset("cooking", "Cooking & Kitchen", "Food & Drink", ("cooking kitchen stove ingredients preparation", "home cooked meal"), 0.14),
    SubjectPreset("drinks", "Drinks & Cocktails", "Food & Drink", ("glass of wine beer cocktail beverage", "drinks at bar"), 0.145),
    SubjectPreset("breakfast", "Breakfast & Brunch", "Food & Drink", ("breakfast plate eggs bacon toast pancakes", "brunch table waffles fruit coffee", "bowl of cereal oatmeal yogurt berries"), 0.145),
    SubjectPreset("bbq", "BBQ & Grilling", "Food & Drink", ("barbecue grill cooking meat burgers sausages", "smoky outdoor charcoal bbq skewers", "grilled steak ribs on barbecue plate"), 0.15),
    SubjectPreset("pizza", "Pizza & Pasta", "Food & Drink", ("freshly baked pizza slices melted cheese", "plate of spaghetti pasta tomato sauce", "italian pasta or wood-fired pizza"), 0.15),
    SubjectPreset("seafood", "Seafood & Sushi", "Food & Drink", ("sushi rolls sashimi platter chopsticks", "grilled salmon shrimp crab lobster seafood", "fresh fish dish with lemon herbs"), 0.15),
    SubjectPreset("fruit", "Fruit & Markets", "Food & Drink", ("fresh colorful fruit apples berries oranges", "farmers market stalls produce baskets", "sliced tropical fruit bowl"), 0.145),
    # --- Places & Travel ---
    SubjectPreset("architecture", "Architecture", "Places & Travel", ("building architecture cityscape bridge facade", "historic or modern building"), 0.135),
    SubjectPreset("cityscape", "Cityscapes & Skylines", "Places & Travel", ("city skyline downtown buildings urban view", "city streets skyline"), 0.14),
    SubjectPreset("street", "Streets & Alleyways", "Places & Travel", ("urban street sidewalk shops buildings", "cobblestone town street"), 0.14),
    SubjectPreset("bridge", "Bridges", "Places & Travel", ("suspension bridge stone arch bridge over water", "bridge architecture"), 0.15),
    SubjectPreset("church", "Churches & Cathedrals", "Places & Travel", ("church cathedral chapel stained glass spire", "historic abbey"), 0.15),
    SubjectPreset("museum", "Museums & Landmarks", "Places & Travel", ("museum gallery monument historic landmark", "tourist landmark"), 0.145),
    SubjectPreset("airplane", "Airplanes & Aviation", "Places & Travel", ("airplane aircraft wing airport runway flight", "view from plane window"), 0.15),
    SubjectPreset("train", "Trains & Railways", "Places & Travel", ("train locomotive railway station tracks", "passenger train"), 0.15),
    SubjectPreset("boat", "Boats & Sailing", "Places & Travel", ("boat sailboat yacht ship harbor", "harbor boats on water"), 0.145),
    SubjectPreset("car", "Cars & Vehicles", "Places & Travel", ("car automobile parked driving classic car", "vehicle road photo"), 0.145),
    SubjectPreset("bicycle", "Bicycles", "Places & Travel", ("bicycle bike parked or riding trail", "cycling bicycle"), 0.15),
    SubjectPreset("castle", "Castles & Ruins", "Places & Travel", ("historic stone castle fortress towers", "ancient ruins abbey medieval wall", "palace ramparts overlooking countryside"), 0.15),
    SubjectPreset("lighthouse", "Lighthouses", "Places & Travel", ("coastal lighthouse tower by the sea", "striped lighthouse beacon on rocky cliff"), 0.155),
    SubjectPreset("motorcycle", "Motorcycles", "Places & Travel", ("motorcycle motorbike parked on road", "rider on cruiser or sport motorcycle", "motorbike handlebar engine close-up"), 0.155),
    SubjectPreset("classic_car", "Classic Cars & Motorsport", "Places & Travel", ("vintage classic automobile car show", "race car motorsport track pit lane", "retro sports car gleaming bodywork"), 0.15),
    SubjectPreset("harbor", "Harbours & Marinas", "Places & Travel", ("harbour marina docked boats and yachts", "waterfront pier fishing boats calm water", "seaside port buildings and moorings"), 0.145),
    SubjectPreset("hotel", "Hotels & Resorts", "Places & Travel", ("luxury hotel lobby bedroom suite", "resort swimming pool palm trees loungers", "vacation villa balcony sea view"), 0.145),
    # --- Sports & Activities ---
    SubjectPreset("sports", "Sports", "Sports & Activities", ("people playing sports or athletic action", "running cycling soccer"), 0.14),
    SubjectPreset("hiking", "Hiking & Trails", "Sports & Activities", ("hiking trail backpacker mountain path", "people hiking outdoors"), 0.145),
    SubjectPreset("swimming", "Swimming & Pools", "Sports & Activities", ("swimming pool swimmer water splash", "poolside summer swim"), 0.145),
    SubjectPreset("cycling", "Cycling", "Sports & Activities", ("cyclist riding bicycle road bike", "mountain biking"), 0.15),
    SubjectPreset("skiing", "Skiing & Snowboarding", "Sports & Activities", ("skiing snowboarding alpine ski slope", "winter ski trip"), 0.15),
    SubjectPreset("camping", "Camping & Tents", "Sports & Activities", ("tent campfire campsite outdoors woods", "camping under stars"), 0.15),
    SubjectPreset("music", "Musical Instruments", "Sports & Activities", ("guitar piano violin drums musician playing", "musical instrument"), 0.145),
    SubjectPreset("football", "Football & Soccer", "Sports & Activities", ("soccer football match players on green pitch", "football stadium goal kick ball", "youth or amateur soccer game outdoors"), 0.15),
    SubjectPreset("running", "Running & Fitness", "Sports & Activities", ("marathon runner jogging outdoors on road", "gym workout fitness weights exercise", "athletic training track running shoes"), 0.145),
    SubjectPreset("water_sports", "Kayaking & Water Sports", "Sports & Activities", ("kayak canoe paddleboard on lake or sea", "surfing waves jet ski sailing action", "people paddling on calm river water"), 0.15),
    # --- Documents Sub-Categories (unpinned by default; available in Customize Subjects & Nav) ---
    SubjectPreset("doc_receipts_bills", "Receipts & Bills", "Documents", ("paper receipt invoice utility bill price total", "shopping receipt statement"), 0.16),
    SubjectPreset("doc_notes_whiteboards", "Notes & Whiteboards", "Documents", ("handwritten notes whiteboard diagram study sheet", "notebook page lecture board"), 0.155),
    SubjectPreset("doc_ids_cards", "IDs & Cards", "Documents", ("id card passport license membership credit card", "official identity document card"), 0.16),
    SubjectPreset("doc_recipes_menus", "Recipes & Menus", "Documents", ("printed recipe card restaurant menu food list", "cookbook recipe page"), 0.155),
    SubjectPreset("doc_books_pages", "Books & Pages", "Documents", ("open book printed text page article document", "book chapter textbook page"), 0.15),
    SubjectPreset("doc_tickets_passes", "Tickets & Passes", "Documents", ("boarding pass event ticket qr code admission pass", "train flight concert ticket"), 0.16),
    # --- Documents, Screens & Objects ---
    SubjectPreset("documents", "Documents & Notes", "Documents & Objects", ("document page receipt text screenshot", "printed paper or whiteboards"), 0.165),
    SubjectPreset("screenshots", "Screenshots & UI", "Documents & Objects", ("computer phone screen capture interface app window", "digital UI screenshot"), 0.165),
    SubjectPreset("receipts", "Receipts & Invoices", "Documents & Objects", ("paper receipt invoice printed bill prices", "shopping receipt photo"), 0.165),
    SubjectPreset("whiteboard", "Whiteboards & Slides", "Documents & Objects", ("whiteboard presentation slide handwriting diagram", "classroom board notes"), 0.16),
    SubjectPreset("books", "Books & Reading", "Documents & Objects", ("open book pages bookshelf library", "magazine or book cover"), 0.145),
    SubjectPreset("art", "Art & Paintings", "Documents & Objects", ("painting drawing sculpture framed artwork", "canvas artwork sketch"), 0.145),
    SubjectPreset("computer", "Tech & Desk Setups", "Documents & Objects", ("laptop desktop monitor keyboard workspace", "desk gadget electronics"), 0.145),
    SubjectPreset("toys", "Toys & Games", "Documents & Objects", ("children toys board game plush lego", "toys and games"), 0.145),
    SubjectPreset("interiors", "Home Interiors", "Documents & Objects", ("living room bedroom kitchen interior furniture", "indoor room decor"), 0.14),
    SubjectPreset("holidays", "Christmas & Seasonal", "Documents & Objects", ("christmas tree lights ornaments holiday decor", "festive seasonal lights"), 0.145),
    SubjectPreset("fireworks", "Fireworks", "Documents & Objects", ("fireworks bursting dark night sky", "colorful fireworks celebration"), 0.155),
    SubjectPreset("street_art", "Street Art & Signs", "Documents & Objects", ("colorful street art mural graffiti wall", "painted road sign neon shop sign", "urban wall artwork painted facade"), 0.145),
    SubjectPreset("houseplants", "Houseplants", "Documents & Objects", ("potted indoor houseplants on windowsill", "succulents monstera fern plants indoors", "green potted plants on home shelf"), 0.15),
)

_BUILTIN_MAP: dict[str, SubjectPreset] = {p.key: p for p in EXPANDED_SUBJECT_PRESETS}


def _prefs_path() -> Path:
    return get_app_data_dir() / "subjects_prefs.json"


def _read_prefs_dict() -> dict[str, Any]:
    p = _prefs_path()
    if not p.is_file():
        return {}
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _write_prefs_dict(data: dict[str, Any]) -> None:
    p = _prefs_path()
    try:
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(data, indent=2), encoding="utf-8")
    except Exception:
        pass


def load_pinned_subject_keys() -> list[str]:
    """Return ordered list of user-visible subject keys (defaults to DEFAULT_PINNED_SUBJECT_KEYS)."""
    data = _read_prefs_dict()
    pinned = data.get("pinned_keys")
    if isinstance(pinned, list):
        valid_custom = {str(c.get("key", "")) for c in data.get("custom_subjects", []) if isinstance(c, dict)}
        return [str(k) for k in pinned if str(k) in _BUILTIN_MAP or str(k) in valid_custom]
    return list(DEFAULT_PINNED_SUBJECT_KEYS)


def save_pinned_subject_keys(keys: list[str]) -> None:
    """Persist ordered list of user-visible subject keys."""
    data = _read_prefs_dict()
    seen: set[str] = set()
    clean: list[str] = []
    for k in keys:
        ks = str(k).strip()
        if ks and ks not in seen:
            seen.add(ks)
            clean.append(ks)
    data["pinned_keys"] = clean
    _write_prefs_dict(data)


def load_subjects_grouped() -> bool:
    """Return whether Navigation Pane Subjects should be grouped by category."""
    return bool(_read_prefs_dict().get("group_by_category", False))


def save_subjects_grouped(enabled: bool) -> None:
    """Persist Navigation Pane Subjects group-by-category preference."""
    data = _read_prefs_dict()
    data["group_by_category"] = bool(enabled)
    _write_prefs_dict(data)


def load_custom_subjects() -> list[SubjectPreset]:
    """Return user-defined custom SubjectPreset entries."""
    data = _read_prefs_dict()
    raw = data.get("custom_subjects")
    if not isinstance(raw, list):
        return []
    out: list[SubjectPreset] = []
    for entry in raw:
        if not isinstance(entry, dict):
            continue
        key = str(entry.get("key") or "").strip()
        label = str(entry.get("label") or "").strip()
        prompt = str(entry.get("prompt") or label).strip()
        thr = float(entry.get("threshold") or 0.15)
        if key and label and prompt:
            out.append(
                SubjectPreset(
                    key=key,
                    label=label,
                    category="Custom",
                    prompts=(prompt,),
                    threshold=thr,
                    is_custom=True,
                )
            )
    return out


def save_custom_subjects(items: list[dict[str, Any]] | list[SubjectPreset]) -> None:
    """Persist user-defined custom subjects."""
    data = _read_prefs_dict()
    serialized: list[dict[str, Any]] = []
    for it in items:
        if isinstance(it, SubjectPreset):
            serialized.append(
                {
                    "key": it.key,
                    "label": it.label,
                    "prompt": it.prompts[0] if it.prompts else it.label,
                    "threshold": it.threshold,
                }
            )
        elif isinstance(it, dict):
            key = str(it.get("key") or "").strip()
            label = str(it.get("label") or "").strip()
            prompt = str(it.get("prompt") or label).strip()
            if key and label and prompt:
                serialized.append(
                    {
                        "key": key,
                        "label": label,
                        "prompt": prompt,
                        "threshold": float(it.get("threshold") or 0.15),
                    }
                )
    data["custom_subjects"] = serialized
    _write_prefs_dict(data)


def make_custom_subject_key(label: str, existing_keys: set[str]) -> str:
    """Generate a unique slug key for a new custom subject."""
    slug = re.sub(r"[^a-z0-9]+", "_", label.lower()).strip("_") or "topic"
    candidate = f"custom_{slug}"
    idx = 2
    while candidate in existing_keys or candidate in _BUILTIN_MAP:
        candidate = f"custom_{slug}_{idx}"
        idx += 1
    return candidate


def get_all_subject_presets() -> list[SubjectPreset]:
    """Return all 100 built-in concepts followed by any user-defined custom subjects."""
    return list(EXPANDED_SUBJECT_PRESETS) + load_custom_subjects()


def get_visible_subject_presets() -> list[SubjectPreset]:
    """Return ordered list of subjects currently pinned/visible in Nav & Find menus."""
    by_key = {p.key: p for p in get_all_subject_presets()}
    pinned = load_pinned_subject_keys()
    return [by_key[k] for k in pinned if k in by_key]


def get_preset_by_key(key: str) -> SubjectPreset | None:
    """Lookup either a built-in or custom SubjectPreset by key."""
    if key in _BUILTIN_MAP:
        return _BUILTIN_MAP[key]
    for p in load_custom_subjects():
        if p.key == key:
            return p
    return None
