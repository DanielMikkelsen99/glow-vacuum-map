"""Constants for Glow Vacuum Map."""

from __future__ import annotations

DOMAIN = "glow_vacuum_map"
VERSION = "0.7.0"
NAME = "Glow Vacuum Map"

CONF_SESSION = "session"
CONF_DID = "did"
CONF_MODEL = "model"
CONF_SERVER = "server"
CONF_OWNER = "owner_id"
CONF_SOURCE = "source"
CONF_BRIDGE_ENTRY = "bridge_entry"
SOURCE_CLOUD = "cloud"
SOURCE_BRIDGE = "dreame_vacuum"
DREAME_DOMAIN = "dreame_vacuum"  # Tasshack/dreame-vacuum
SOURCE_ROBOROCK = "roborock"
ROBOROCK_DOMAIN = "roborock"  # built into Home Assistant
CONF_DUID = "duid"

OPT_VACUUM_ENTITY = "vacuum_entity"
OPT_INTERVAL_ACTIVE = "interval_active"
OPT_INTERVAL_IDLE = "interval_idle"
OPT_SCALE = "image_scale"
OPT_ROTATE = "image_rotate"
OPT_DARK = "image_dark"
OPT_NAMES = "image_names"

DEFAULTS = {
    OPT_INTERVAL_ACTIVE: 5,
    OPT_INTERVAL_IDLE: 300,
    OPT_SCALE: 4,
    OPT_ROTATE: 0,
    OPT_DARK: False,
    OPT_NAMES: True,
}

# HA vacuum states in which the robot moves (poll fast).
ACTIVE_STATES = ("cleaning", "returning")

# MIoT properties of Xiaomi's own vacuums (xiaomi.vacuum.*): (siid, piid)
PROP_MAP_OBJ = (10, 1)
PROP_POSE = (10, 4)
PROP_ROOMS = (2, 16)
# Models whose map object name lives elsewhere (from Xiaomi Cloud Map Extractor).
MAP_PROP_EXCEPTIONS = {
    "xiaomi.vacuum.b108gl": (7, 1),
    **{m: (9, 1) for m in ("xiaomi.vacuum.b108gp", "xiaomi.vacuum.ov32gl", "xiaomi.vacuum.ov43gl", "xiaomi.vacuum.ov51", "xiaomi.vacuum.ov81")},
    **{
        m: (10, 2)
        for m in (
            "xiaomi.vacuum.b106bk", "xiaomi.vacuum.b106tr", "xiaomi.vacuum.b112", "xiaomi.vacuum.b112bk", "xiaomi.vacuum.b112gl",
            "xiaomi.vacuum.b112tr", "xiaomi.vacuum.c101", "xiaomi.vacuum.c101eu", "xiaomi.vacuum.c102", "xiaomi.vacuum.c104",
            "xiaomi.vacuum.e101gl",
        )
    },
}
# Status property when no HA vacuum entity is linked: (siid, piid, idle values)
STATUS_PROP_EXCEPTIONS = {
    "xiaomi.vacuum.d102gl": (2, 2, (1, 2, 3, 5, 9, 11, 12, 14, 15, 18)),
    "xiaomi.vacuum.d109gl": (2, 2, (1, 2, 3, 5, 9, 11, 12, 14, 15, 18)),
    "xiaomi.vacuum.ov43gb": (2, 2, (1, 2, 3, 5, 9, 11, 12, 14, 15, 18, 22, 23)),
    "xiaomi.vacuum.ov51gl": (2, 2, (1, 2, 3, 5, 9, 11, 12, 14, 15, 18, 22, 23)),
    "xiaomi.vacuum.e101gb": (2, 1, (1, 2, 5, 6, 9, 11, 15, 18, 23)),
}
STATUS_PROP_DEFAULT = (2, 1, (0, 1, 2, 4, 8, 10))

SUPPORTED_PREFIXES = ("xiaomi.vacuum.", "dreame.vacuum.", "mova.vacuum.", "trouver.vacuum.", "roborock.vacuum.", "rockrobo.vacuum.")

# States of the position sensor when the robot is in no named room.
PLACES = {
    "en": {"charger": "Charging station", "unknown": "Unknown"},
    "da": {"charger": "Ladestation", "unknown": "Ukendt"},
}


def place_name(language: str | None, key: str) -> str:
    """`key` in Home Assistant's language (English when it is not translated)."""
    return PLACES.get((language or "en").split("-")[0].lower(), PLACES["en"])[key]


FRONTEND_URL = f"/{DOMAIN}/glow-vacuum-map-card.js"
