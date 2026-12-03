"""Station themes: one palette + font set + decoration style applied to the guide channel, the on-air slates
(Up Next / Programming will resume), the admin page, the TV page and the phone remote."""
import hashlib
import json
import math
import random
import re

from PIL import Image, ImageDraw, ImageFilter

from . import fontlib

DEFAULT_THEME = "classic"

# Colour keys (all "#rrggbb"):
#   bg/head1/head2 ..... guide background and header gradient       panel/panel2/line/input ... admin + TV panels
#   text/muted ......... main and secondary text                       accent/accent2/on_accent .. highlights
#   now ................ the red "now" line                            chan/chan_text/num ........ guide channel column
#   cells .............. programme cell colours (cycled)               filler ..................... station breaks
#   cell_border/cell_text/timebar/timebar_text/spot_bg/spot_border/track
THEMES = {
    "classic": {
        "name": "Bumperline Classic", "desc": "The original navy and gold look.",
        "fonts": {"ui": "system", "display": "inter", "guide": "inter", "guide_display": "inter", "clock": "system"},
        "c": {"bg": "#081238", "head1": "#18266e", "head2": "#0a1442", "panel": "#121a33", "panel2": "#18234a",
              "line": "#263465", "input": "#0a0f22", "page": "#0b1020", "text": "#ffffff", "muted": "#bfdbfe",
              "accent": "#ffd23f", "accent2": "#3b82f6", "on_accent": "#1a1400", "now": "#ef4444",
              "chan": "#10286e", "chan_text": "#ffffff", "num": "#ffd23f", "cells": ["#1d4ed8", "#2540af"],
              "filler": "#182c78", "cell_border": "#93c5fd", "cell_text": "#ffffff", "timebar": "#1e3a8a",
              "timebar_text": "#ffffff", "spot_bg": "#060c28", "spot_border": "#4664c8", "track": "#283264"},
        "cell": "flat", "radius": 0, "deco": "stripes",
    },
    "retro_cable": {
        "name": "Retro Cable", "desc": "Late-'80s cable guide: royal blue grid, bevelled boxes, yellow numbers, scanlines.",
        "fonts": {"ui": "rubik", "display": "bebas", "guide": "rubik", "guide_display": "bebas", "clock": "bebas"},
        "c": {"bg": "#00004a", "head1": "#1d1da8", "head2": "#000058", "panel": "#0b0b6a", "panel2": "#15158a",
              "line": "#3b3bc4", "input": "#00003a", "page": "#00003a", "text": "#ffffff", "muted": "#cfd2ff",
              "accent": "#ffff55", "accent2": "#ff5555", "on_accent": "#00004a", "now": "#ff3030",
              "chan": "#14148c", "chan_text": "#ffffff", "num": "#ffff55", "cells": ["#2a2ad0", "#2222b4"],
              "filler": "#46209a", "cell_border": "#9a9aff", "cell_text": "#ffffff", "timebar": "#b31717",
              "timebar_text": "#ffffff", "spot_bg": "#000038", "spot_border": "#ffff55", "track": "#22228a"},
        "cell": "bevel", "radius": 0, "deco": "vhs", "body": "scanlines", "upper": True,
    },
    "groovy70s": {
        "name": "Groovy '70s", "desc": "Burnt orange, mustard and chocolate with rainbow stripes and soft round corners.",
        "fonts": {"ui": "fredoka", "display": "shrikhand", "guide": "righteous", "guide_display": "shrikhand",
                  "clock": "righteous"},
        "c": {"bg": "#2b1a10", "head1": "#5c3419", "head2": "#2b1a10", "panel": "#3a2416", "panel2": "#4a2e1a",
              "line": "#7a4a26", "input": "#24150c", "page": "#22140b", "text": "#fff3dc", "muted": "#f3cfa0",
              "accent": "#f2b134", "accent2": "#e0622a", "on_accent": "#2b1a10", "now": "#ff5a2a",
              "chan": "#4a2a16", "chan_text": "#fff3dc", "num": "#f2b134", "cells": ["#c45a22", "#8a5a1c", "#a8461e"],
              "filler": "#6b3b1e", "cell_border": "#f2b134", "cell_text": "#fff3dc", "timebar": "#d99a2b",
              "timebar_text": "#2b1a10", "spot_bg": "#3a2214", "spot_border": "#f2b134", "track": "#5a361c"},
        "cell": "round", "radius": 18, "gap": 5, "deco": "rainbow70s",
    },
    "futuristic": {
        "name": "Sleek Futuristic", "desc": "Black glass, cyan hairlines, cut corners and a soft neon glow.",
        "fonts": {"ui": "rajdhani", "display": "orbitron", "guide": "rajdhani", "guide_display": "orbitron",
                  "clock": "orbitron"},
        "c": {"bg": "#04070d", "head1": "#0a1828", "head2": "#04070d", "panel": "#0a111c", "panel2": "#0f1a2a",
              "line": "#13405a", "input": "#050a12", "page": "#03060b", "text": "#e8fbff", "muted": "#86c2d2",
              "accent": "#00e5ff", "accent2": "#ff2bd6", "on_accent": "#001318", "now": "#ff2bd6",
              "chan": "#07121d", "chan_text": "#e8fbff", "num": "#00e5ff", "cells": ["#0b1d2b", "#091723"],
              "filler": "#0d1420", "cell_border": "#00e5ff", "cell_text": "#e8fbff", "timebar": "#061019",
              "timebar_text": "#9ee9f5", "spot_bg": "#05101a", "spot_border": "#00e5ff", "track": "#0e2a38"},
        "cell": "cut", "radius": 0, "gap": 4, "deco": "circuit", "glow": True,
    },
    "artdeco": {
        "name": "Art Deco", "desc": "Gatsby black and gold: sunbursts, double gold frames, marquee lettering.",
        "fonts": {"ui": "josefin", "display": "limelight", "guide": "josefin", "guide_display": "limelight",
                  "clock": "limelight"},
        "c": {"bg": "#0c0b09", "head1": "#221d14", "head2": "#0c0b09", "panel": "#15130f", "panel2": "#1f1b14",
              "line": "#5a4a26", "input": "#0c0b09", "page": "#0a0907", "text": "#f6ecd2", "muted": "#cdbd92",
              "accent": "#d4af37", "accent2": "#3a8c7a", "on_accent": "#1a1405", "now": "#c0392b",
              "chan": "#16130e", "chan_text": "#f6ecd2", "num": "#d4af37", "cells": ["#1d1a15", "#25211a"],
              "filler": "#14120e", "cell_border": "#d4af37", "cell_text": "#f6ecd2", "timebar": "#d4af37",
              "timebar_text": "#0c0b09", "spot_bg": "#0f0d0a", "spot_border": "#d4af37", "track": "#3a3020"},
        "cell": "deco", "radius": 0, "gap": 4, "deco": "sunburst", "upper": True,
    },
    "memphis": {
        "name": "Corporate Memphis", "desc": "Flat pastels, chunky outlines, squiggles and confetti. Light theme.",
        "fonts": {"ui": "rubik", "display": "fredoka", "guide": "rubik", "guide_display": "fredoka", "clock": "fredoka"},
        "c": {"bg": "#fbf6ee", "head1": "#fff1dc", "head2": "#fbf6ee", "panel": "#ffffff", "panel2": "#f3eeff",
              "line": "#d9d2f5", "input": "#ffffff", "page": "#fbf6ee", "text": "#1e1b4b", "muted": "#5b5689",
              "accent": "#ff6b6b", "accent2": "#6c5ce7", "on_accent": "#ffffff", "now": "#ff3d6e",
              "chan": "#6c5ce7", "chan_text": "#ffffff", "num": "#ffd93d",
              "cells": ["#c4b5fd", "#ffc6a8", "#a7f3d0", "#fde68a"], "filler": "#ece7f7", "cell_border": "#1e1b4b",
              "cell_text": "#1e1b4b", "timebar": "#1e1b4b", "timebar_text": "#ffffff", "spot_bg": "#ffffff",
              "spot_border": "#1e1b4b", "track": "#ece7ff", "brand": "#1e1b4b"},
        "cell": "chunky", "radius": 14, "gap": 6, "deco": "memphis", "light": True,
    },
    "synthwave": {
        "name": "Synthwave", "desc": "Outrun sunset, chrome grid, hot pink and cyan neon.",
        "fonts": {"ui": "rajdhani", "display": "monoton", "guide": "audiowide", "guide_display": "audiowide",
                  "clock": "monoton"},
        "c": {"bg": "#12041f", "head1": "#3b0a5c", "head2": "#12041f", "panel": "#1a0830", "panel2": "#24103f",
              "line": "#5a2588", "input": "#10031c", "page": "#0e0218", "text": "#ffffff", "muted": "#e3b0ff",
              "accent": "#05d9e8", "accent2": "#ff2a6d", "on_accent": "#12041f", "now": "#ffd319",
              "chan": "#1d0733", "chan_text": "#ffffff", "num": "#ffd319", "cells": ["#3a0f5e", "#2d0b4a"],
              "filler": "#1f0838", "cell_border": "#ff2a6d", "cell_text": "#ffffff", "timebar": "#2a0845",
              "timebar_text": "#05d9e8", "spot_bg": "#1a0630", "spot_border": "#ff2a6d", "track": "#3a1060"},
        "cell": "glow", "radius": 6, "gap": 4, "deco": "outrun", "glow": True,
    },
    "teletext": {
        "name": "Teletext", "desc": "Page 100: black screen, eight blocky colours and mosaic graphics.",
        "fonts": {"ui": "vt323", "display": "vt323", "guide": "vt323", "guide_display": "vt323", "clock": "vt323"},
        "c": {"bg": "#000000", "head1": "#000000", "head2": "#000000", "panel": "#000000", "panel2": "#00007a",
              "line": "#0000ff", "input": "#000000", "page": "#000000", "text": "#ffffff", "muted": "#00ffff",
              "accent": "#ffff00", "accent2": "#00ff00", "on_accent": "#000000", "now": "#ff0000",
              "chan": "#0000ff", "chan_text": "#ffff00", "num": "#ffffff", "cells": ["#0000c0", "#00008a"],
              "filler": "#800080", "cell_border": "#000000", "cell_text": "#ffffff", "timebar": "#000000",
              "timebar_text": "#00ff00", "spot_bg": "#000000", "spot_border": "#ff00ff", "track": "#00007a",
              "brand": "text"},
        "cell": "flat", "radius": 0, "gap": 4, "deco": "teletext", "upper": True,
    },
    "tokyo": {
        "name": "Tokyo Broadcast", "desc": "Japanese TV listings: crisp white grid, red bars, genre-coloured cells, "
                                           "rounded gothic type. Light theme.",
        "fonts": {"ui": "maru", "display": "maru", "guide": "maru", "guide_display": "maru", "clock": "maru"},
        "c": {"bg": "#e9ecf1", "head1": "#ffffff", "head2": "#eef0f4", "panel": "#ffffff", "panel2": "#f1f3f6",
              "line": "#cfd5de", "input": "#ffffff", "page": "#eef0f4", "text": "#1c1f26", "muted": "#5d6675",
              "accent": "#e60033", "accent2": "#0068b7", "on_accent": "#ffffff", "now": "#e60033",
              "chan": "#1d2a44", "chan_text": "#ffffff", "num": "#ffd400", "cells": ["#ffffff", "#f7f8fa"],
              "filler": "#e2e5ea", "cell_border": "#c3cad5", "cell_text": "#1c1f26", "timebar": "#e60033",
              "timebar_text": "#ffffff", "spot_bg": "#ffffff", "spot_border": "#e60033", "track": "#e5e7eb",
              "brand": "#1d2a44"},
        "cell": "epg", "radius": 3, "gap": 3, "deco": "tokyo", "light": True, "genre_colors": True,
    },
    "aero": {
        "name": "Frutiger Aero", "desc": "Y2K glossy sky blue, bubbles, glass buttons and fresh green. Light theme.",
        "fonts": {"ui": "nunito", "display": "nunito", "guide": "nunito", "guide_display": "nunito", "clock": "nunito"},
        "c": {"bg": "#cfeeff", "head1": "#5fb8f5", "head2": "#d4f0ff", "panel": "#ffffff", "panel2": "#e6f5ff",
              "line": "#a9d6f5", "input": "#ffffff", "page": "#dff3ff", "text": "#08324f", "muted": "#3f6f8f",
              "accent": "#35b335", "accent2": "#1e90ff", "on_accent": "#ffffff", "now": "#ff5a36",
              "chan": "#1e78c8", "chan_text": "#ffffff", "num": "#ffffff", "cells": ["#ffffff", "#eef8ff"],
              "filler": "#d3ecfb", "cell_border": "#7cc4f2", "cell_text": "#08324f", "timebar": "#2a8fe0",
              "timebar_text": "#ffffff", "spot_bg": "#f4fbff", "spot_border": "#7cc4f2", "track": "#cfe9fb",
              "brand": "#0a3d66"},
        "cell": "gloss", "radius": 12, "gap": 5, "deco": "bubbles", "light": True,
    },
    "phosphor": {
        "name": "Green Phosphor", "desc": "Monochrome CRT terminal with scanlines and glowing green text.",
        "fonts": {"ui": "sharetech", "display": "vt323", "guide": "sharetech", "guide_display": "vt323",
                  "clock": "vt323"},
        "c": {"bg": "#020a03", "head1": "#05200b", "head2": "#020a03", "panel": "#031006", "panel2": "#062010",
              "line": "#0f4d1f", "input": "#010702", "page": "#010702", "text": "#7dff9a", "muted": "#3fbf5f",
              "accent": "#b8ffc9", "accent2": "#33ff66", "on_accent": "#021006", "now": "#ffb000",
              "chan": "#031406", "chan_text": "#7dff9a", "num": "#b8ffc9", "cells": ["#052611", "#041d0d"],
              "filler": "#031508", "cell_border": "#33ff66", "cell_text": "#7dff9a", "timebar": "#062010",
              "timebar_text": "#7dff9a", "spot_bg": "#020a03", "spot_border": "#33ff66", "track": "#0a3016",
              "brand": "#33ff66"},
        "cell": "outline", "radius": 0, "gap": 4, "deco": "crt", "body": "scanlines", "glow": True, "upper": True,
    },
    "atomic": {
        "name": "Atomic Age", "desc": "1950s space-age: teal, mustard and coral with starbursts and boomerangs.",
        "fonts": {"ui": "josefin", "display": "atomic", "guide": "josefin", "guide_display": "atomic",
                  "clock": "atomic"},
        "c": {"bg": "#10302f", "head1": "#1f5450", "head2": "#10302f", "panel": "#133836", "panel2": "#1a4542",
              "line": "#2e6b66", "input": "#0d2725", "page": "#0d2826", "text": "#fbf1dc", "muted": "#cfe3d8",
              "accent": "#f2c14e", "accent2": "#e76f51", "on_accent": "#10302f", "now": "#e76f51",
              "chan": "#0d2725", "chan_text": "#fbf1dc", "num": "#f2c14e", "cells": ["#2a7f75", "#3a6f8f", "#b0563c"],
              "filler": "#1a4542", "cell_border": "#f2c14e", "cell_text": "#fbf1dc", "timebar": "#f2c14e",
              "timebar_text": "#10302f", "spot_bg": "#0d2725", "spot_border": "#f2c14e", "track": "#24524e"},
        "cell": "round", "radius": 24, "gap": 5, "deco": "starburst",
    },
    "arcade": {
        "name": "8-Bit Arcade", "desc": "Pixel borders, chunky console colours and a starfield.",
        "fonts": {"ui": "vt323", "display": "pressstart", "guide": "vt323", "guide_display": "pressstart",
                  "clock": "pressstart"},
        "c": {"bg": "#0d0d1a", "head1": "#1b1b3a", "head2": "#0d0d1a", "panel": "#14142b", "panel2": "#1d1d3d",
              "line": "#3a3a7a", "input": "#0a0a16", "page": "#0a0a16", "text": "#ffffff", "muted": "#9bbcff",
              "accent": "#f8b800", "accent2": "#3cbcfc", "on_accent": "#000000", "now": "#f83800",
              "chan": "#24188c", "chan_text": "#ffffff", "num": "#f8b800", "cells": ["#0058f8", "#6844fc"],
              "filler": "#503000", "cell_border": "#000000", "cell_text": "#ffffff", "timebar": "#f83800",
              "timebar_text": "#ffffff", "spot_bg": "#000000", "spot_border": "#fcfcfc", "track": "#24188c"},
        "cell": "pixel", "radius": 0, "gap": 4, "deco": "pixel", "upper": True,
    },
    "streamline": {
        "name": "Streamline", "desc": "A modern streaming app: near-black, soft violet light, rounded cards, clean type.",
        "fonts": {"ui": "outfit", "display": "outfit", "guide": "outfit", "guide_display": "outfit", "clock": "outfit"},
        "c": {"bg": "#0b0b10", "head1": "#1d1533", "head2": "#0b0b10", "panel": "#15151d", "panel2": "#1e1e29", "line": "#2c2c3d",
              "input": "#0f0f15", "page": "#0b0b10", "text": "#f5f5fa", "muted": "#a7a7bd", "accent": "#a78bfa", "accent2": "#22d3ee",
              "on_accent": "#140b2b", "now": "#f43f5e", "chan": "#15151d", "chan_text": "#f5f5fa", "num": "#a78bfa",
              "cells": ["#1f1f2c", "#262636"], "filler": "#18181f", "cell_border": "#3b3b55", "cell_text": "#f5f5fa",
              "timebar": "#111118", "timebar_text": "#c9c9da", "spot_bg": "#121219", "spot_border": "#7c5cf0", "track": "#2c2c3d"},
        "cell": "round", "radius": 10, "gap": 5, "deco": "aurora",
    },
    "newsroom": {
        "name": "Newsroom", "desc": "Network news desk: navy and red, lower-third stripes, condensed headline type.",
        "fonts": {"ui": "franklin", "display": "oswald", "guide": "franklin", "guide_display": "oswald", "clock": "oswald"},
        "c": {"bg": "#0a1630", "head1": "#13285a", "head2": "#0a1630", "panel": "#0f1d3d", "panel2": "#162a55", "line": "#284282",
              "input": "#08122a", "page": "#0a1630", "text": "#ffffff", "muted": "#bccbe8", "accent": "#ffcc33", "accent2": "#e11d2e",
              "on_accent": "#0a1630", "now": "#e11d2e", "chan": "#0d1d42", "chan_text": "#ffffff", "num": "#ffffff",
              "cells": ["#1b3b7c", "#16316a"], "filler": "#122656", "cell_border": "#5c7cc4", "cell_text": "#ffffff",
              "timebar": "#c8102e", "timebar_text": "#ffffff", "spot_bg": "#07112a", "spot_border": "#e11d2e", "track": "#284282"},
        "cell": "flat", "radius": 0, "gap": 3, "deco": "newsdesk", "upper": True,
    },
    "saturday": {
        "name": "Saturday Morning", "desc": "Cartoon block: sky blue, candy-coloured boxes with fat black outlines, halftone and zaps.",
        "fonts": {"ui": "fredoka", "display": "luckiest", "guide": "fredoka", "guide_display": "luckiest", "clock": "luckiest"},
        "c": {"bg": "#1b5fd1", "head1": "#2f86f0", "head2": "#1b5fd1", "panel": "#1d63d6", "panel2": "#2a72e4", "line": "#0d2b66",
              "input": "#154fb0", "page": "#174fb6", "text": "#ffffff", "muted": "#dbe8ff", "accent": "#ffd60a", "accent2": "#ff5d8f",
              "on_accent": "#1a1a1a", "now": "#ff3b30", "chan": "#0d2b66", "chan_text": "#ffffff", "num": "#ffd60a",
              "cells": ["#e8590c", "#16a34a", "#d6336c", "#7048e8"], "filler": "#3b82f6", "cell_border": "#0b1533",
              "cell_text": "#ffffff", "timebar": "#0d2b66", "timebar_text": "#ffd60a", "spot_bg": "#0d2b66", "spot_border": "#ffd60a",
              "track": "#0d2b66"},
        "cell": "chunky", "radius": 14, "gap": 6, "deco": "halftone",
    },
    "newsprint": {
        "name": "TV Listings", "desc": "The weekly TV magazine: cream newsprint, black rules, bold serif headlines, red accents. "
                                       "Light theme.",
        "fonts": {"ui": "franklin", "display": "playfair", "guide": "franklin", "guide_display": "playfair", "clock": "playfair"},
        "c": {"bg": "#f3ecdc", "head1": "#fffaf0", "head2": "#efe6d2", "panel": "#fffdf7", "panel2": "#f4ecdb", "line": "#d6c9ad",
              "input": "#ffffff", "page": "#f1e9d8", "text": "#1c1a17", "muted": "#5b5348", "accent": "#c8102e", "accent2": "#1f4e8c",
              "on_accent": "#ffffff", "now": "#c8102e", "chan": "#1c1a17", "chan_text": "#fffaf0", "num": "#ff6b6b",
              "cells": ["#fffdf7", "#f6efe0"], "filler": "#ebe2cf", "cell_border": "#1c1a17", "cell_text": "#1c1a17",
              "timebar": "#1c1a17", "timebar_text": "#fffaf0", "spot_bg": "#fffdf7", "spot_border": "#1c1a17", "track": "#d6c9ad",
              "brand": "#1c1a17"},
        "cell": "outline", "radius": 0, "gap": 3, "deco": "newsprint", "light": True,
    },
    "diner": {
        "name": "Neon Diner", "desc": "Late-night diner: hot-pink and mint neon tubes, a checkerboard floor and script lettering.",
        "fonts": {"ui": "outfit", "display": "pacifico", "guide": "outfit", "guide_display": "pacifico", "clock": "righteous"},
        "c": {"bg": "#140d12", "head1": "#2c1222", "head2": "#140d12", "panel": "#1c1219", "panel2": "#271824", "line": "#48283d",
              "input": "#100a0e", "page": "#140d12", "text": "#fff4f8", "muted": "#e6bccf", "accent": "#ff4fa3", "accent2": "#3ff2d0",
              "on_accent": "#1a0711", "now": "#ff3b3b", "chan": "#21111b", "chan_text": "#fff4f8", "num": "#3ff2d0",
              "cells": ["#2a1424", "#22101d"], "filler": "#1b0e17", "cell_border": "#ff4fa3", "cell_text": "#fff4f8",
              "timebar": "#36122c", "timebar_text": "#ffffff", "spot_bg": "#120a10", "spot_border": "#3ff2d0", "track": "#48283d"},
        "cell": "glow", "radius": 10, "gap": 5, "deco": "checker", "glow": True,
    },
    "desktop95": {
        "name": "Desktop '95", "desc": "A mid-'90s computer desktop: teal wallpaper, grey bevelled windows and navy title bars. "
                                      "Light theme.",
        "fonts": {"ui": "system", "display": "system", "guide": "inter", "guide_display": "inter", "clock": "system"},
        "c": {"bg": "#008080", "head1": "#d4d0c8", "head2": "#c0c0c0", "panel": "#c0c0c0", "panel2": "#d4d0c8", "line": "#808080",
              "input": "#ffffff", "page": "#008080", "text": "#000000", "muted": "#303030", "accent": "#000080", "accent2": "#1084d0",
              "on_accent": "#ffffff", "now": "#c00000", "chan": "#c0c0c0", "chan_text": "#000000", "num": "#000080",
              "cells": ["#ffffff", "#ececec"], "filler": "#d4d0c8", "cell_border": "#808080", "cell_text": "#000000",
              "timebar": "#000080", "timebar_text": "#ffffff", "spot_bg": "#c0c0c0", "spot_border": "#000080", "track": "#808080",
              "brand": "#000080"},
        "cell": "bevel", "radius": 0, "gap": 3, "deco": "titlebar", "light": True,
    },
    "expedition94": {
        "name": "Planet Expedition '94", "desc": "A 16-bit sci-fi adventure: an alien cavern lit by glowing crystals, a "
                                               "HUD with energy tanks, a map of the rooms you've explored and steel-blue frames.",
        "fonts": {"ui": "rajdhani", "display": "pressstart", "guide": "dotgothic", "guide_display": "pressstart", "clock": "pressstart"},
        "c": {"bg": "#020814", "head1": "#0a2253", "head2": "#01040c", "panel": "#0a1736", "panel2": "#0e1f48", "line": "#3a5296",
              "input": "#050a18", "page": "#020814", "text": "#eaf2ff", "muted": "#8ca8d8", "accent": "#f0a030", "accent2": "#4ae0c0",
              "on_accent": "#1a0800", "now": "#ff4878", "chan": "#0c2257", "chan_text": "#f2f6ff", "num": "#ffd040",
              "cells": ["#0c1c48", "#102558"], "filler": "#2b1452", "cell_border": "#6f93d8", "cell_text": "#eaf2ff",
              "timebar": "#142c6b", "timebar_text": "#ffd040", "spot_bg": "#061230", "spot_border": "#4ae0c0", "track": "#1a2850"},
        "cell": "metal", "radius": 0, "gap": 3, "deco": "cavern", "body": "scanlines",
    },
    "horizon2040": {
        "name": "Horizon 2040", "desc": "Broadcast from the future: deep-space navy, streams of electric-blue light, frosted "
                                        "glass panels with glowing edges and a luminous green signal.",
        "fonts": {"ui": "outfit", "display": "outfit", "guide": "outfit", "guide_display": "outfit", "clock": "outfit"},
        "c": {"bg": "#050d24", "head1": "#0c3c9c", "head2": "#030a1f", "panel": "#0c1a3e", "panel2": "#12275a", "line": "#244a8c",
              "input": "#060f2c", "page": "#040a1c", "text": "#f2f8ff", "muted": "#a8c6f2", "accent": "#3ef08e", "accent2": "#38b6ff",
              "on_accent": "#032112", "now": "#ff5b3d", "chan": "#d7e5ff", "chan_text": "#0a2766", "num": "#1c63e6",
              "cells": ["#e3edff", "#d3e2ff"], "filler": "#c3d4f6", "cell_border": "#ffffff", "cell_text": "#0a1d4a",
              "timebar": "#0f47b8", "timebar_text": "#ffffff", "spot_bg": "#0a2a70", "spot_border": "#8fd4ff", "track": "#1a3a78"},
        "cell": "glass", "radius": 9, "gap": 6, "deco": "lightstream", "timebar_gloss": True,
    },
    "desktop01": {
        "name": "Desktop '01", "desc": "The early-2000s desktop: rolling green hill, bright blue sky, rounded blue title bars, "
                                      "a cream window and a big green button. Light theme.",
        "fonts": {"ui": "system", "display": "franklin", "guide": "inter", "guide_display": "franklin", "clock": "franklin"},
        "c": {"bg": "#ece9d8", "head1": "#6fb0f2", "head2": "#d9ecff", "panel": "#ffffff", "panel2": "#f5f4ea", "line": "#b8c7e0",
              "input": "#ffffff", "page": "#5a95e6", "text": "#0b1f44", "muted": "#3d5274", "accent": "#2f9a2f", "accent2": "#0a5fd8",
              "on_accent": "#ffffff", "now": "#e2582b", "chan": "#d6e2f8", "chan_text": "#0c2a6b", "num": "#0a5fd8",
              "cells": ["#ffffff", "#f1f5fc"], "filler": "#e1e8f6", "cell_border": "#7f9db9", "cell_text": "#000000",
              "timebar": "#245edb", "timebar_text": "#ffffff", "spot_bg": "#ffffff", "spot_border": "#0a5fd8", "track": "#c4d3ee",
              "brand": "#0c2a6b"},
        "cell": "soft3d", "radius": 5, "gap": 3, "deco": "hillside", "light": True,
    },
    "desktop09": {
        "name": "Desktop '09", "desc": "The late-2000s desktop: deep blue wallpaper with swooshes of light, see-through glass "
                                      "title bars and a red close button.",
        "fonts": {"ui": "system", "display": "inter", "guide": "inter", "guide_display": "inter", "clock": "system"},
        "c": {"bg": "#0c2c52", "head1": "#1f62a8", "head2": "#0a2547", "panel": "#123660", "panel2": "#18426f", "line": "#2d5f93",
              "input": "#0b2648", "page": "#0b2a4e", "text": "#ffffff", "muted": "#bfd8f3", "accent": "#5cc8ff", "accent2": "#2f86e0",
              "on_accent": "#002240", "now": "#e04343", "chan": "#113a68", "chan_text": "#ffffff", "num": "#9fe0ff",
              "cells": ["#24598f", "#1d4c7e"], "filler": "#163d68", "cell_border": "#8fc6f5", "cell_text": "#ffffff",
              "timebar": "#0d2442", "timebar_text": "#e6f3ff", "spot_bg": "#0f3461", "spot_border": "#a5d8ff", "track": "#174172"},
        "cell": "gloss", "radius": 6, "gap": 4, "deco": "glassdesk",
    },
}

# How each built-in theme is finished: "sheen" (modern: lit from above, glossy time bar, lit edges), "foil" (a metallic
# sheen in the accent colour), "glass" (frosted), "matte" (flat design, no gloss) or "flat" (retro: exactly as drawn).
# shadow: panels and cards cast a soft shadow.
FINISH = {"classic": ("sheen", True), "retro_cable": ("flat", False), "groovy70s": ("sheen", True), "futuristic": ("sheen", True),
          "artdeco": ("foil", True), "memphis": ("matte", False), "synthwave": ("sheen", True), "teletext": ("flat", False),
          "tokyo": ("matte", True), "aero": ("sheen", True), "phosphor": ("flat", False), "atomic": ("matte", True),
          "arcade": ("flat", False), "streamline": ("sheen", True), "newsroom": ("sheen", True), "saturday": ("matte", False),
          "newsprint": ("flat", False), "diner": ("sheen", True), "desktop95": ("flat", False), "desktop01": ("sheen", True),
          "desktop09": ("sheen", True), "horizon2040": ("glass", True), "expedition94": ("matte", False)}
FINISHES = ["sheen", "foil", "matte", "flat"]

GENRE_COLORS = [  # Japanese-EPG style genre tints (tokyo theme)
    (("anim", "anime", "kids", "children", "family"), "#ffe3ee"),
    (("news", "documentary", "history", "biography"), "#e1f5e1"),
    (("drama", "romance", "crime", "mystery"), "#e2efff"),
    (("comedy", "sitcom", "variety", "reality", "game"), "#fff0dc"),
    (("action", "adventure", "science fiction", "sci-fi", "fantasy", "thriller", "horror", "western", "war"), "#fff5c7"),
    (("music", "musical"), "#f1e6ff"),
    (("sport",), "#dff6f6"),
]


def rgb(h, default=(0, 0, 0)):
    try:
        h = h.lstrip("#")
        return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))
    except Exception:
        return default


def mix(a, b, t):
    return tuple(int(a[i] * (1 - t) + b[i] * t) for i in range(3))


# ------------------------------------------------------------------ custom themes (theme builder)

CUSTOM = {}          # id -> normalized spec, loaded from config.json by the Store
COLOR_KEYS = ["bg", "head1", "head2", "page", "panel", "panel2", "line", "input", "text", "muted", "accent", "accent2",
              "on_accent", "now", "chan", "chan_text", "num", "filler", "cell_border", "cell_text", "timebar",
              "timebar_text", "spot_bg", "spot_border", "track"]
CELL_STYLES = ["flat", "bevel", "round", "cut", "deco", "chunky", "glow", "epg", "gloss", "outline", "pixel", "soft3d", "glass", "metal"]
PAGE_STYLES = ["soft", "square", "chunky", "glow", "glass"]
PAGE_PATTERNS = ["none", "grid", "dots", "scanlines", "stripes"]
FONT_ROLES = ["ui", "display", "guide", "guide_display", "clock"]
_HEX = re.compile(r"^#[0-9a-fA-F]{6}$")


def _color(v, default):
    v = str(v or "").strip()
    if re.fullmatch(r"#?[0-9a-fA-F]{6}", v):
        return ("#" + v.lstrip("#")).lower()
    return default


def normalize(data, tid=None):
    """Clean up a theme sent by the theme builder. Anything missing comes from its 'base' theme."""
    data = data or {}
    base_id = data.get("base") if data.get("base") in THEMES else DEFAULT_THEME
    base = THEMES[base_id]
    bc = base["c"]
    c_in = data.get("c") or {}
    c = {k: _color(c_in.get(k), bc.get(k, bc["bg"]) if isinstance(bc.get(k, ""), str) and str(bc.get(k, "")).startswith("#")
                   else bc["text"]) for k in COLOR_KEYS}
    cells = [_color(x, "") for x in (c_in.get("cells") or bc["cells"])][:4]
    c["cells"] = [x for x in cells if x] or list(bc["cells"])
    brand = c_in.get("brand", bc.get("brand", ""))
    if brand not in ("", "text"):
        brand = _color(brand, "")
    if brand:
        c["brand"] = brand
    f_in = data.get("fonts") or {}
    fonts = {r: (f_in.get(r) if fontlib.get(f_in.get(r) or "") else base["fonts"].get(r, "system")) for r in FONT_ROLES}

    def num(k, lo, hi, d):
        try:
            return int(max(lo, min(hi, float(data.get(k, d)))))
        except (TypeError, ValueError):
            return d
    return {
        "id": tid or data.get("id") or "", "base": base_id, "custom": True,
        "name": (str(data.get("name") or "My theme").strip()[:40]) or "My theme",
        "desc": str(data.get("desc") or "").strip()[:160],
        "fonts": fonts, "c": c,
        "cell": data.get("cell") if data.get("cell") in CELL_STYLES else base.get("cell", "flat"),
        "radius": num("radius", 0, 30, base.get("radius", 0)), "gap": num("gap", 0, 12, base.get("gap", 3)),
        "deco": data.get("deco") if data.get("deco") in DECOS or data.get("deco") == "none" else base.get("deco", "none"),
        "body": "scanlines" if data.get("body") == "scanlines" else "",
        "glow": bool(data.get("glow")), "upper": bool(data.get("upper")), "light": bool(data.get("light")),
        "genre_colors": bool(data.get("genre_colors")),
        "finish": data.get("finish") if data.get("finish") in FINISHES else FINISH.get(base_id, ("sheen", True))[0],
        "shadow": bool(data.get("shadow", FINISH.get(base_id, ("sheen", True))[1])),
        "page_style": data.get("page_style") if data.get("page_style") in PAGE_STYLES else "soft",
        "page_pattern": data.get("page_pattern") if data.get("page_pattern") in PAGE_PATTERNS else "none",
    }


def builtin_spec(tid):
    """A built-in theme in the builder's format (to start a new theme from)."""
    b = THEMES.get(tid) or THEMES[DEFAULT_THEME]
    d = {k: b.get(k) for k in ("cell", "radius", "gap", "deco", "body", "glow", "upper", "light", "genre_colors")}
    d["finish"], d["shadow"] = FINISH.get(tid, ("sheen", True))
    if d["finish"] == "glass":
        d["finish"] = "sheen"
    d.update(base=tid if tid in THEMES else DEFAULT_THEME, name=b["name"] + " (copy)", desc=b["desc"],
             fonts=dict(b["fonts"]), c=dict(b["c"], page=b["c"].get("page", b["c"]["bg"])))
    return normalize(d)


def set_custom(specs):
    CUSTOM.clear()
    for sp in specs or []:
        if sp.get("id"):
            CUSTOM[sp["id"]] = sp


class Theme:
    """A resolved theme: colours as RGB tuples plus font ids."""

    def __init__(self, tid=None, spec=None):
        if spec is not None:
            self.id = spec.get("id") or "preview"
            self.spec = spec
        elif tid in THEMES:
            self.id, self.spec = tid, THEMES[tid]
        elif tid in CUSTOM:
            self.id, self.spec = tid, CUSTOM[tid]
        else:
            self.id, self.spec = DEFAULT_THEME, THEMES[DEFAULT_THEME]
        c = self.spec["c"]
        self.key = self.id + "-" + hashlib.md5(json.dumps(self.spec, sort_keys=True).encode()).hexdigest()[:10]
        self.hex = c
        self.c = {k: (rgb(v) if isinstance(v, str) and v.startswith("#") else v) for k, v in c.items() if k != "cells"}
        self.cells = [rgb(x) for x in c["cells"]]
        self.fonts = self.spec["fonts"]
        self.cell = self.spec.get("cell", "flat")
        self.radius = self.spec.get("radius", 0)
        self.gap = self.spec.get("gap", 3)
        self.deco = self.spec.get("deco", "none")
        self.body = self.spec.get("body", "")
        self.glow = self.spec.get("glow", False)
        self.upper = self.spec.get("upper", False)
        self.light = self.spec.get("light", False)
        self.genre_colors = self.spec.get("genre_colors", False)
        self.name = self.spec["name"]
        f = FINISH.get(self.id, (self.spec.get("finish", "sheen"), self.spec.get("shadow", True)))
        self.finish, self.shadow = (self.spec.get("finish") or f[0]), bool(self.spec.get("shadow", f[1]))
        if self.cell == "glass":
            self.finish = "glass"

    def font(self, role):
        return self.fonts.get(role) or "system"

    def cell_fill(self, i, item=None):
        if self.genre_colors and item:
            genres = " ".join(item.get("genres") or []).lower()
            for keys, col in GENRE_COLORS:
                if any(k in genres for k in keys):
                    return rgb(col)
        return self.cells[i % len(self.cells)]


def get(tid):
    return Theme(tid)


def public_list():
    return [{"id": k, "name": v["name"], "desc": v["desc"], "light": v.get("light", False), "custom": bool(v.get("custom")),
             "swatch": [v["c"]["bg"], v["c"]["head1"], v["c"]["cells"][0], v["c"]["accent"], v["c"]["accent2"]],
             "fonts": v["fonts"]} for k, v in list(THEMES.items()) + list(CUSTOM.items())]


# ------------------------------------------------------------------ drawing helpers

def gradient(W, H, top, bottom):
    base = Image.new("RGB", (1, 256))
    for y in range(256):
        a = y / 255
        base.putpixel((0, y), tuple(int(top[i] * (1 - a) + bottom[i] * a) for i in range(3)))
    return base.resize((max(1, int(W)), max(1, int(H))))


def _layer(img):
    return Image.new("RGBA", img.size, (0, 0, 0, 0))


def _comp(img, layer):
    img.alpha_composite(layer)


def background(T, W, H, s, kind="header", gutter=None):
    """Header / slate background with the theme's decoration (RGBA). gutter: where (as a fraction of the width) the
    guide header's gap between the logo + clock and the Now On box is, for decorations that peek out of it."""
    img = gradient(W, H, T.c["head1"], T.c["head2"]).convert("RGBA")
    img.info["gutter"] = gutter if gutter is not None else 0.34 + 13 * s / max(1, W)
    fn = DECOS.get(T.deco)
    if fn:
        fn(img, T, s, kind)
    return img


def scanlines(img, s, alpha=40, step=3):
    L = _layer(img)
    d = ImageDraw.Draw(L)
    st = max(2, int(step * s))
    for y in range(0, img.size[1], st):
        d.line((0, y, img.size[0], y), fill=(0, 0, 0, alpha))
    _comp(img, L)


def _stripes(img, T, s, kind):
    W, H = img.size
    L = _layer(img)
    d = ImageDraw.Draw(L)
    for x in range(-H, W, int(60 * s)):
        d.line((x, H, x + H, 0), fill=(255, 255, 255, 12), width=max(1, int(18 * s)))
    _comp(img, L)


def _vhs(img, T, s, kind):
    W, H = img.size
    L = _layer(img)
    d = ImageDraw.Draw(L)
    cols = [(255, 64, 64), (255, 160, 32), (255, 255, 85), (64, 220, 96), (64, 160, 255)]
    bh = max(2, int(7 * s))
    y0 = H - bh * len(cols) - int(10 * s)
    for i, c in enumerate(cols):
        d.rectangle((0, y0 + i * bh, W * (0.42 if kind == "header" else 1), y0 + (i + 1) * bh - 1), fill=c + (200,))
    _comp(img, L)
    scanlines(img, s, 34)


def _rainbow70s(img, T, s, kind):
    W, H = img.size
    L = _layer(img)
    d = ImageDraw.Draw(L)
    cols = [(242, 177, 52), (224, 98, 42), (176, 64, 30), (110, 52, 24)]
    band = 26 * s
    if kind == "header":        # a small rainbow rising from behind the Now On box, clear of the clock and date
        band = 14 * s
        cx, cy = W * img.info.get("gutter", 0.35), H * 1.05
        r0 = H * 0.16
    else:
        cx, cy = W * 0.98, H * 1.02
        r0 = H * 0.45
    for i, c in enumerate(cols):
        r = r0 + (len(cols) - i) * band
        d.ellipse((cx - r, cy - r, cx + r, cy + r), fill=c + (235,))
    r = r0
    d.ellipse((cx - r, cy - r, cx + r, cy + r), fill=T.c["head2"] + (255,))
    _comp(img, L)


def _circuit(img, T, s, kind):
    W, H = img.size
    acc = T.c["accent"]
    L = _layer(img)
    d = ImageDraw.Draw(L)
    step = int(32 * s)
    for x in range(0, W, step):
        d.line((x, 0, x, H), fill=acc + (14,))
    for y in range(0, H, step):
        d.line((0, y, W, y), fill=acc + (14,))
    rnd = random.Random(7)
    for _ in range(9):
        x, y = rnd.randrange(0, W // step) * step, rnd.randrange(0, H // step + 1) * step
        pts = [(x, y)]
        for _ in range(4):
            if rnd.random() < .5:
                x += rnd.choice((-1, 1)) * step * rnd.randint(1, 4)
            else:
                y += rnd.choice((-1, 1)) * step * rnd.randint(1, 2)
            pts.append((x, y))
        d.line(pts, fill=acc + (60,), width=max(1, int(2 * s)))
        ex, ey = pts[-1]
        r = 4 * s
        d.ellipse((ex - r, ey - r, ex + r, ey + r), outline=acc + (150,), width=max(1, int(2 * s)))
    # corner brackets
    m, k = 10 * s, 36 * s
    w = max(2, int(3 * s))
    for (x, y, dx, dy) in ((m, m, 1, 1), (W - m, m, -1, 1), (m, H - m, 1, -1), (W - m, H - m, -1, -1)):
        d.line((x, y, x + dx * k, y), fill=acc + (220,), width=w)
        d.line((x, y, x, y + dy * k), fill=acc + (220,), width=w)
    _comp(img, L)


def _sunburst(img, T, s, kind):
    W, H = img.size
    gold = T.c["accent"]
    L = _layer(img)
    d = ImageDraw.Draw(L)
    cx, cy = (W * 0.22, H * 1.0) if kind == "header" else (W * 0.5, H * 1.05)
    R = max(W, H) * 1.2
    n = 44
    for i in range(n):
        if i % 2:
            continue
        a0, a1 = math.pi + i * math.pi / n, math.pi + (i + 1) * math.pi / n
        d.polygon([(cx, cy), (cx + R * math.cos(a0), cy + R * math.sin(a0)), (cx + R * math.cos(a1), cy + R * math.sin(a1))],
                  fill=gold + (16,))
    # stepped double frame
    m = 10 * s
    for k, a in ((0, 200), (7 * s, 110)):
        d.rectangle((m + k, m + k, W - m - k, H - m - k), outline=gold + (a,), width=max(1, int(2 * s)))
    step = 18 * s
    for i in range(3):   # stepped corners
        o = m + 14 * s + i * step / 2
        for (x, y, dx, dy) in ((o, o, 1, 1), (W - o, o, -1, 1)):
            d.line((x, y + dy * (step - i * 4 * s), x, y, x + dx * (step - i * 4 * s), y), fill=gold + (150,),
                   width=max(1, int(2 * s)))
    _comp(img, L)


def _squiggle(d, x, y, w, amp, color, width):
    pts = [(x + t, y + amp * math.sin(t / max(1, w) * math.pi * 4)) for t in range(0, int(w), 3)]
    d.line(pts, fill=color, width=width, joint="curve")


def _memphis(img, T, s, kind):
    W, H = img.size
    ink = T.c["cell_border"] + (255,)
    rnd = random.Random(42 if kind == "header" else 43)
    pal = list(T.cells) + [T.c["accent"], T.c["accent2"]]
    L = _layer(img)
    d = ImageDraw.Draw(L)
    lw = max(2, int(3 * s))
    # big blob
    gx = img.info.get("gutter", 0.35)
    # header: the blob and the shapes peek out from behind the Now On box, in the gap next to the clock
    bx, by = (W * gx - 40 * s, H * 0.5) if kind == "header" else (W * 0.78, H * 0.2)
    d.ellipse((bx, by, bx + 170 * s, by + 170 * s), fill=pal[0] + (255,))
    zones = [(gx - 8 * s / W, gx + 30 * s / W)] if kind == "header" else [(0.0, 1.0)]
    for _ in range(9 if kind == "header" else 26):
        z = zones[0]
        x = rnd.uniform(z[0], z[1]) * W
        y = rnd.uniform(0.05, 0.95) * H
        c = rnd.choice(pal) + (255,)
        kind_ = rnd.choice(("circle", "tri", "squiggle", "dots", "ring", "half"))
        r = rnd.uniform(10, 26) * s
        if kind_ == "circle":
            d.ellipse((x - r, y - r, x + r, y + r), fill=c, outline=ink, width=lw)
        elif kind_ == "ring":
            d.ellipse((x - r, y - r, x + r, y + r), outline=c, width=max(3, int(6 * s)))
        elif kind_ == "tri":
            d.polygon([(x, y - r), (x + r, y + r), (x - r, y + r)], fill=c, outline=ink, width=lw)
        elif kind_ == "squiggle":
            _squiggle(d, x, y, 70 * s, 8 * s, ink, lw)
        elif kind_ == "half":
            d.pieslice((x - r, y - r, x + r, y + r), 180, 360, fill=c, outline=ink, width=lw)
        else:
            for i in range(3):
                for j in range(3):
                    rr = 2.5 * s
                    d.ellipse((x + i * 10 * s - rr, y + j * 10 * s - rr, x + i * 10 * s + rr, y + j * 10 * s + rr), fill=ink)
    _comp(img, L)


def _outrun(img, T, s, kind):
    W, H = img.size
    L = _layer(img)
    d = ImageDraw.Draw(L)
    horizon = H * (0.84 if kind == "header" else 0.62)
    cx = W * (0.4 if kind == "header" else 0.82)
    r = (H * 0.42) if kind == "header" else H * 0.3
    # sun: vertical gradient yellow -> pink, cut by horizontal gaps
    sun = gradient(int(2 * r), int(2 * r), (255, 211, 25), (255, 42, 109)).convert("RGBA")
    mask = Image.new("L", sun.size, 0)
    md = ImageDraw.Draw(mask)
    md.ellipse((0, 0, sun.size[0] - 1, sun.size[1] - 1), fill=255)
    for i in range(7):
        y = sun.size[1] * (0.52 + i * 0.07)
        md.rectangle((0, y, sun.size[0], y + (2 + i * 1.6) * s), fill=0)
    sun.putalpha(mask)
    glow = Image.new("RGBA", img.size, (0, 0, 0, 0))
    gd = ImageDraw.Draw(glow)
    gd.ellipse((cx - r * 1.25, horizon - r * 1.25, cx + r * 1.25, horizon + r * 0.6), fill=(255, 42, 109, 70))
    img.alpha_composite(glow.filter(ImageFilter.GaussianBlur(30 * s)))
    img.alpha_composite(sun, (int(cx - r), int(horizon - r * 1.05)))
    # ground + perspective grid
    d.rectangle((0, horizon, W, H), fill=(18, 4, 31, 235))
    pink = (255, 42, 109)
    for i in range(1, 9):
        y = horizon + (H - horizon) * (i / 8) ** 1.8
        d.line((0, y, W, y), fill=pink + (200,), width=max(1, int(2 * s)))
    for i in range(-14, 15):
        d.line((cx + i * 18 * s, horizon, cx + i * 160 * s, H), fill=pink + (170,), width=max(1, int(2 * s)))
    d.line((0, horizon, W, horizon), fill=(5, 217, 232, 255), width=max(2, int(3 * s)))
    _comp(img, L)


def _teletext(img, T, s, kind):
    W, H = img.size
    L = _layer(img)
    d = ImageDraw.Draw(L)
    cols = [(255, 0, 0), (0, 255, 0), (255, 255, 0), (0, 0, 255), (255, 0, 255), (0, 255, 255), (255, 255, 255)]
    rnd = random.Random(100)
    cw, chh = 12 * s, 9 * s
    y0 = H - 4 * chh - 10 * s
    width = W * (0.42 if kind == "header" else 1)
    x = 0
    while x < width:          # mosaic "sixel" band
        c = rnd.choice(cols)
        for j in range(4):
            if rnd.random() < 0.55:
                d.rectangle((x, y0 + j * chh, x + cw - 1, y0 + (j + 1) * chh - 1), fill=c + (255,))
        x += cw
    _comp(img, L)


def _tokyo(img, T, s, kind):
    W, H = img.size
    red = T.c["accent"]
    L = _layer(img)
    d = ImageDraw.Draw(L)
    for x in range(0, W, max(4, int(8 * s))):      # fine pinstripes
        d.line((x, 0, x, H), fill=(0, 0, 0, 7))
    cx, cy, r = (W * 0.37, H * 0.45, 70 * s) if kind == "header" else (W * 0.82, H * 0.3, 150 * s)
    d.ellipse((cx - r, cy - r, cx + r, cy + r), fill=red + (40,))
    d.rectangle((0, H - 8 * s, W, H), fill=red + (255,))
    d.rectangle((0, H - 12 * s, W, H - 10 * s), fill=T.c["accent2"] + (255,))
    _comp(img, L)


def _bubbles(img, T, s, kind):
    W, H = img.size
    rnd = random.Random(5)
    L = _layer(img)
    d = ImageDraw.Draw(L)
    # green grass swoosh
    pts = [(0, H)] + [(x, H - (22 + 16 * math.sin(x / W * math.pi * 1.5)) * s) for x in range(0, W + 1, 16)] + [(W, H)]
    d.polygon(pts, fill=(80, 190, 60, 230))
    pts2 = [(0, H)] + [(x, H - (10 + 12 * math.sin(x / W * math.pi * 2.3 + 1)) * s) for x in range(0, W + 1, 16)] + [(W, H)]
    d.polygon(pts2, fill=(130, 220, 90, 255))
    for _ in range(16 if kind == "header" else 26):
        r = rnd.uniform(6, 30) * s
        x, y = rnd.uniform(0, W * (0.5 if kind == "header" else 1)), rnd.uniform(0, H * 0.85)
        d.ellipse((x - r, y - r, x + r, y + r), fill=(255, 255, 255, 40), outline=(255, 255, 255, 170), width=max(1, int(2 * s)))
        d.ellipse((x - r * .55, y - r * .7, x - r * .05, y - r * .3), fill=(255, 255, 255, 190))
    # lens glare
    g = Image.new("RGBA", img.size, (0, 0, 0, 0))
    gd = ImageDraw.Draw(g)
    gd.ellipse((W * 0.02, -H * 0.4, W * 0.5, H * 0.5), fill=(255, 255, 255, 70))
    img.alpha_composite(g.filter(ImageFilter.GaussianBlur(40 * s)))
    _comp(img, L)


def _crt(img, T, s, kind):
    W, H = img.size
    scanlines(img, s, 70, 3)
    v = Image.new("L", (64, 36), 0)
    vd = ImageDraw.Draw(v)
    vd.ellipse((-14, -10, 78, 46), fill=255)
    v = v.filter(ImageFilter.GaussianBlur(8)).resize((W, H))
    dark = Image.new("RGBA", (W, H), (0, 0, 0, 255))
    dark.putalpha(v.point(lambda a: int((255 - a) * 0.55)))
    img.alpha_composite(dark)


def _star(d, x, y, r, color, points=4, inner=0.25, rot=0):
    pts = []
    for i in range(points * 2):
        a = rot + i * math.pi / points
        rr = r if i % 2 == 0 else r * inner
        pts.append((x + rr * math.cos(a), y + rr * math.sin(a)))
    d.polygon(pts, fill=color)


def _starburst(img, T, s, kind):
    W, H = img.size
    rnd = random.Random(1957)
    L = _layer(img)
    d = ImageDraw.Draw(L)
    mus, cor, cream = T.c["accent"], T.c["accent2"], T.c["text"]
    zone = 0.5 if kind == "header" else 1.0
    gx = img.info.get("gutter", 0.35)
    # orbit ellipses (header: half behind the Now On box, beside the clock)
    cx, cy = (W * gx + 30 * s, H * 0.5) if kind == "header" else (W * 0.82, H * 0.5)
    for k in range(3):
        box = (cx - 120 * s, cy - 36 * s, cx + 120 * s, cy + 36 * s)
        el = Image.new("RGBA", img.size, (0, 0, 0, 0))
        ImageDraw.Draw(el).ellipse(box, outline=cream + (60,), width=max(1, int(2 * s)))
        L.alpha_composite(el.rotate(k * 60, center=(cx, cy)))
    d.ellipse((cx - 10 * s, cy - 10 * s, cx + 10 * s, cy + 10 * s), fill=cor + (220,))
    for _ in range(12 if kind == "header" else 22):
        if kind == "header":       # along the top and bottom edges and in the gap, clear of the logo and clock
            x = rnd.uniform(0, W * gx)
            y = rnd.choice((rnd.uniform(0, H * 0.09), rnd.uniform(H * 0.92, H)))
            if rnd.random() < 0.35:
                x, y = W * gx + rnd.uniform(-6, 6) * s, rnd.uniform(0.1, 0.9) * H
        else:
            x, y = rnd.uniform(0, W * zone), rnd.uniform(0, H)
        r = rnd.uniform(6, 20) * s
        c = rnd.choice((mus, cream, cor))
        _star(d, x, y, r, c + (rnd.randint(90, 200),), points=rnd.choice((4, 4, 8)), inner=0.22, rot=rnd.random())
    # boomerangs
    for _ in range(0 if kind == "header" else 3):
        x, y = rnd.uniform(0.05, zone * 0.9) * W, rnd.uniform(0.15, 0.85) * H
        c = rnd.choice((mus, cor)) + (120,)
        d.polygon([(x, y), (x + 40 * s, y - 14 * s), (x + 80 * s, y + 10 * s), (x + 40 * s, y - 2 * s)], fill=c)
    _comp(img, L)


def _pixel(img, T, s, kind):
    W, H = img.size
    rnd = random.Random(8)
    L = _layer(img)
    d = ImageDraw.Draw(L)
    p = max(2, int(4 * s))
    for _ in range(70 if kind == "header" else 140):
        x = rnd.randrange(0, int(W * (0.5 if kind == "header" else 1)) // p) * p
        y = rnd.randrange(0, int(H * 0.8) // p) * p
        c = rnd.choice(((255, 255, 255), (60, 188, 252), (248, 184, 0)))
        d.rectangle((x, y, x + p - 1, y + p - 1), fill=c + (rnd.randint(120, 255),))
    # blocky mountains
    base = H
    x = 0
    rnd2 = random.Random(3)
    h = 0
    while x < W:
        h = max(1, min(int(H * 0.16 / p), h + rnd2.choice((-1, 0, 1, 1)))) if h else rnd2.randint(2, 5)
        d.rectangle((x, base - h * p, x + p * 2 - 1, base), fill=(36, 24, 140, 255))
        d.rectangle((x, base - h * p, x + p * 2 - 1, base - h * p + p - 1), fill=(104, 68, 252, 255))
        x += p * 2
    _comp(img, L)


def _aurora(img, T, s, kind):
    """Soft blurred light, like a streaming app's hero."""
    W, H = img.size
    L = _layer(img)
    d = ImageDraw.Draw(L)
    a1, a2 = T.c["accent"], T.c["accent2"]
    spots = ((0.62, -0.2, 0.55, a1, 110), (0.92, 0.5, 0.4, a2, 70), (0.3, 1.1, 0.45, a1, 60)) if kind == "header" else \
            ((0.8, -0.1, 0.6, a1, 120), (0.15, 1.0, 0.5, a2, 70), (1.0, 0.9, 0.35, a1, 60))
    for fx, fy, fr, c, a in spots:
        r = max(W, H) * fr
        d.ellipse((W * fx - r, H * fy - r * 0.6, W * fx + r, H * fy + r * 0.6), fill=c + (a,))
    L = L.filter(ImageFilter.GaussianBlur(max(W, H) * 0.08))
    _comp(img, L)
    g = _layer(img)     # a faint vignette for depth
    ImageDraw.Draw(g).rectangle((0, int(H * 0.82), W, H), fill=(0, 0, 0, 40))
    _comp(img, g.filter(ImageFilter.GaussianBlur(H * 0.08)))


def _newsdesk(img, T, s, kind):
    """A slanted red band with lower-third stripes and a faint globe grid."""
    W, H = img.size
    L = _layer(img)
    d = ImageDraw.Draw(L)
    red, white = T.c["accent2"], (255, 255, 255)
    # globe grid
    cx, cy, R = (W * 0.52, H * 0.5, H * 0.9) if kind == "header" else (W * 0.82, H * 0.45, H * 0.6)
    for k in range(1, 6):
        rx = R * k / 5
        d.ellipse((cx - rx, cy - R, cx + rx, cy + R), outline=white + (16,), width=max(1, int(s)))
    for k in range(-4, 5):
        y = cy + R * k / 5
        half = (R * R - (R * k / 5) ** 2) ** 0.5
        d.line((cx - half, y, cx + half, y), fill=white + (16,), width=max(1, int(s)))
    # the band
    band = (22 if kind != "header" else 10) * s
    y0 = H - band * (2.2 if kind != "header" else 1.0)
    slant = 28 * s
    x_end = W * (0.48 if kind == "header" else 0.7)
    d.polygon([(0, y0), (x_end, y0), (x_end - slant, y0 + band), (0, y0 + band)], fill=red + (235,))
    d.polygon([(x_end + 8 * s, y0), (x_end + 40 * s, y0), (x_end + 40 * s - slant, y0 + band), (x_end + 8 * s - slant, y0 + band)],
              fill=red + (160,))
    if y0 + band + 7 * s < H:
        d.rectangle((0, y0 + band + 4 * s, x_end - slant - 6 * s, y0 + band + 7 * s), fill=white + (200,))
    if kind != "header":
        d.rectangle((0, y0 - 6 * s, x_end * 0.6, y0 - 4 * s), fill=T.c["accent"] + (220,))
    _comp(img, L)


def _halftone(img, T, s, kind):
    """Comic-book halftone dots, zig-zag zaps and a couple of stars."""
    W, H = img.size
    L = _layer(img)
    d = ImageDraw.Draw(L)
    step = max(8, int(16 * s))
    x0 = W * (0.36 if kind == "header" else 0.45)
    for y in range(0, H + step, step):
        for x in range(int(x0), W + step, step):
            t = (x - x0) / max(1, W - x0)        # dots grow to the right
            r = step * 0.08 + step * 0.32 * t
            ox = (step / 2) if (y // step) % 2 else 0
            d.ellipse((x + ox - r, y - r, x + ox + r, y + r), fill=(255, 255, 255, 34))
    ink = T.c["cell_border"] + (255,)
    rnd = random.Random(1976 if kind == "header" else 1977)
    for _ in range(3):
        cx, cy = rnd.uniform(x0, W * 0.95), rnd.uniform(H * 0.15, H * 0.85)
        r = rnd.uniform(20, 34) * s
        col = rnd.choice((T.c["accent"], T.c["accent2"], (255, 255, 255)))
        rot = rnd.random()
        _star(d, cx + 3 * s, cy + 3 * s, r, ink, points=5, inner=0.45, rot=rot)
        _star(d, cx, cy, r, col + (255,), points=5, inner=0.45, rot=rot)
    # zig-zag zap
    if kind == "header":        # down the gap between the clock and the Now On box
        zx, zy = W * img.info.get("gutter", 0.35), H * 0.12
        pts = [(zx + (7 * s if i % 2 else -7 * s), zy + i * H * 0.095) for i in range(9)]
    else:
        zx, zy = W * 0.08, H * 0.2
        pts = [(zx + i * 14 * s, zy + (10 * s if i % 2 else 0) + i * 6 * s) for i in range(9)]
    d.line(pts, fill=ink, width=max(4, int(9 * s)), joint="curve")
    d.line(pts, fill=T.c["accent"] + (255,), width=max(2, int(5 * s)), joint="curve")
    _comp(img, L)


def _newsprint(img, T, s, kind):
    """Paper grain, a masthead double rule and column rules."""
    W, H = img.size
    L = _layer(img)
    d = ImageDraw.Draw(L)
    rnd = random.Random(5)
    ink = T.c["text"]
    for _ in range(int(W * H / (220 * max(1, s)))):         # grain
        x, y = rnd.randrange(W), rnd.randrange(H)
        d.point((x, y), fill=ink + (rnd.randint(6, 18),))
    m = 12 * s
    d.rectangle((m, m, W - m, m + 3 * s), fill=ink + (255,))
    d.rectangle((m, m + 6 * s, W - m, m + 7 * s), fill=ink + (255,))
    d.rectangle((m, H - m - 7 * s, W - m, H - m - 6 * s), fill=ink + (255,))
    d.rectangle((m, H - m - 3 * s, W - m, H - m), fill=ink + (255,))
    if kind != "header":
        for k in (1, 2):
            x = W * k / 3
            d.line((x, m + 16 * s, x, H - m - 16 * s), fill=ink + (40,), width=max(1, int(s)))
    # a red corner flash
    r = 46 * s
    cx, cy = (W * 0.56, H * 0.32) if kind == "header" else (W - 80 * s, 80 * s)
    _star(d, cx, cy, r, T.c["accent"] + (230,), points=12, inner=0.78, rot=0.1)
    _comp(img, L)


def _checker(img, T, s, kind):
    """A checkerboard floor in perspective and neon tube outlines."""
    W, H = img.size
    L = _layer(img)
    d = ImageDraw.Draw(L)
    horizon = H * (0.66 if kind == "header" else 0.62)
    cols = 16
    rows = 7
    for r in range(rows):
        y0 = horizon + (H - horizon) * (r / rows) ** 1.6
        y1 = horizon + (H - horizon) * ((r + 1) / rows) ** 1.6
        for c in range(-cols, cols * 2):
            def X(y, k):
                t = (y - horizon) / max(1, H - horizon)
                return W / 2 + (k - cols / 2) * (W / cols) * (0.35 + 1.4 * t)
            if (r + c) % 2:
                d.polygon([(X(y0, c), y0), (X(y0, c + 1), y0), (X(y1, c + 1), y1), (X(y1, c), y1)], fill=(255, 255, 255, 26))
    pink, mint = T.c["accent"], T.c["accent2"]
    glow = _layer(img)
    g = ImageDraw.Draw(glow)
    w = max(2, int(3 * s))
    if kind == "header":
        _star(g, W * 0.345, H * 0.36, 26 * s, mint + (255,), points=4, inner=0.3)
        g.ellipse((W * 0.345 - 44 * s, H * 0.36 - 44 * s, W * 0.345 + 44 * s, H * 0.36 + 44 * s), outline=pink + (255,), width=w)
    else:
        g.rounded_rectangle((W * 0.80, H * 0.07, W * 0.95, H * 0.27), radius=int(20 * s), outline=pink + (255,), width=w)
        _star(g, W * 0.875, H * 0.17, 22 * s, mint + (255,), points=4, inner=0.3)
    d.line((0, horizon, W, horizon), fill=mint + (150,), width=max(1, int(2 * s)))
    _comp(img, L)
    _comp(img, glow.filter(ImageFilter.GaussianBlur(6 * s)))
    _comp(img, glow)


def _titlebar(img, T, s, kind):
    """A grey window with a navy title bar and its three little buttons."""
    W, H = img.size
    L = _layer(img)
    d = ImageDraw.Draw(L)
    bh = int(26 * s)
    navy, blue = T.c["timebar"], T.c["accent2"]
    for x in range(W):            # navy-to-blue title bar
        t = x / max(1, W - 1)
        d.line((x, 0, x, bh), fill=tuple(int(navy[i] * (1 - t) + blue[i] * t) for i in range(3)) + (255,))
    bw = int(20 * s)
    for k in range(3):
        x1 = W - int(6 * s) - k * (bw + int(3 * s))
        x0 = x1 - bw
        y0, y1 = int(4 * s), bh - int(4 * s)
        d.rectangle((x0, y0, x1, y1), fill=(192, 192, 192, 255))
        d.line((x0, y0, x1, y0), fill=(255, 255, 255, 255)); d.line((x0, y0, x0, y1), fill=(255, 255, 255, 255))
        d.line((x0, y1, x1, y1), fill=(64, 64, 64, 255)); d.line((x1, y0, x1, y1), fill=(64, 64, 64, 255))
    # window frame bevel
    d.line((0, bh, W, bh), fill=(255, 255, 255, 255), width=max(1, int(2 * s)))
    d.line((0, H - 1, W, H - 1), fill=(64, 64, 64, 255), width=max(1, int(2 * s)))
    _comp(img, L)


def _caption_buttons(d, x1, y0, bh, s, style):
    """Minimise / maximise / close at the right end of a title bar, ending at x1. Returns the left edge."""
    bw, gap = int(bh * 0.78), max(1, int(2 * s))
    xs = []
    for k in range(3):
        w = int(bw * (1.7 if style == "glass" and k == 0 else 1))      # the glass close button is wider
        right = (xs[-1][0] - gap) if xs else x1
        xs.append((right - w, right))
    top, bot = y0 + int(bh * 0.14), y0 + int(bh * 0.86)
    lw = max(2, int(2.2 * s))
    for k, (a, b) in enumerate(xs):
        close = k == 0
        if style == "glass":
            fill_top, fill_bot = ((232, 104, 90), (180, 34, 24)) if close else ((214, 232, 250), (150, 186, 222))
            r = int(4 * s)
            mid = top + (bot - top) // 2
            d.rounded_rectangle((a, top, b, bot), radius=r, fill=fill_bot + (235,), outline=(40, 60, 90, 220), width=1)
            d.rounded_rectangle((a + 1, top + 1, b - 1, mid), radius=max(1, r - 1), fill=fill_top + (210,))
        else:                                   # rounded blue squares with a white rim, the close one orange-red
            fill = (226, 88, 43) if close else (42, 120, 240)
            d.rounded_rectangle((a, top, b, bot), radius=int(4 * s), fill=fill + (255,), outline=(255, 255, 255, 255),
                                width=max(1, int(1.5 * s)))
            hl = tuple(min(255, c + 60) for c in fill)
            d.rounded_rectangle((a + 3 * s, top + 3 * s, b - 3 * s, top + (bot - top) * 0.45), radius=int(3 * s), fill=hl + (110,))
        cx, cy, g = (a + b) / 2, (top + bot) / 2, (bot - top) * 0.22
        white = (255, 255, 255, 255)
        if close:
            d.line((cx - g, cy - g, cx + g, cy + g), fill=white, width=lw)
            d.line((cx - g, cy + g, cx + g, cy - g), fill=white, width=lw)
        elif k == 1:
            d.rectangle((cx - g, cy - g, cx + g, cy + g), outline=white, width=max(1, int(1.6 * s)))
            d.line((cx - g, cy - g + lw / 2, cx + g, cy - g + lw / 2), fill=white, width=lw)
        else:
            d.line((cx - g, cy + g, cx + g * 0.4, cy + g), fill=white, width=lw)
    return xs[-1][0]


def _hillside(img, T, s, kind):
    """Blue sky, soft clouds and a rolling green hill, under a rounded blue title bar."""
    W, H = img.size
    rnd = random.Random(3)
    sky = _layer(img)
    sd = ImageDraw.Draw(sky)
    for _ in range(4 if kind == "header" else 6):        # long, thin wisps of cloud
        cx, cy = rnd.uniform(0.3, 1.0) * W, rnd.uniform(0.18, 0.5) * H
        w, h = rnd.uniform(140, 260) * s, rnd.uniform(14, 26) * s
        for _ in range(3):
            ox, oy = rnd.uniform(-0.5, 0.5) * w, rnd.uniform(-0.6, 0.6) * h
            sd.ellipse((cx + ox - w / 2, cy + oy - h, cx + ox + w / 2, cy + oy + h), fill=(255, 255, 255, 70))
    _comp(img, sky.filter(ImageFilter.GaussianBlur(10 * s)))
    # the hill: a broad, low dome of grass, lit from the top left, with a darker one behind it on the right
    hill_h = H * (0.09 if kind == "header" else 0.4)        # kept low, under the clock and date
    top = H - hill_h
    back = Image.new("L", img.size, 0)
    ImageDraw.Draw(back).ellipse((W * 0.45, top + hill_h * 0.25, W * 1.6, H + hill_h * 1.6), fill=255)
    img.paste(gradient(W, H, (70, 150, 50), (30, 100, 26)).convert("RGBA"), (0, 0), back.filter(ImageFilter.GaussianBlur(1.5 * s)))
    mask = Image.new("L", img.size, 0)
    ImageDraw.Draw(mask).ellipse((-W * 0.45, top, W * 1.15, H + hill_h * 2.4), fill=255)
    grass = gradient(W, H, (126, 200, 78), (40, 122, 32)).convert("RGBA")
    shine = _layer(img)
    ImageDraw.Draw(shine).ellipse((-W * 0.05, top - hill_h * 0.1, W * 0.5, top + hill_h * 0.8), fill=(210, 245, 130, 80))
    grass.alpha_composite(shine.filter(ImageFilter.GaussianBlur(30 * s)))
    img.paste(grass, (0, 0), mask.filter(ImageFilter.GaussianBlur(1.5 * s)))
    # title bar: deep blue, a lighter band near the top, rounded top corners
    L = _layer(img)
    d = ImageDraw.Draw(L)
    bh = int(30 * s)
    bar = gradient(W, bh, (60, 140, 250), (6, 78, 210)).convert("RGBA")
    band = _layer(bar)
    ImageDraw.Draw(band).rectangle((0, int(bh * 0.1), W, int(bh * 0.32)), fill=(170, 210, 255, 120))
    bar.alpha_composite(band.filter(ImageFilter.GaussianBlur(2 * s)))
    bm = Image.new("L", (W, bh + int(8 * s)), 0)
    ImageDraw.Draw(bm).rounded_rectangle((0, 0, W - 1, bh + int(8 * s)), radius=int(8 * s), fill=255)
    L.paste(bar, (0, 0), bm.crop((0, 0, W, bh)))
    d.line((0, bh, W, bh), fill=(0, 40, 140, 255), width=max(1, int(2 * s)))
    _caption_buttons(d, W - int(6 * s), 0, bh, s, "xp")
    if kind != "header":        # a green start-style pill at the bottom left, on a blue bar
        tb = int(34 * s)
        tbar = gradient(W, tb, (60, 129, 243), (30, 82, 204)).convert("RGBA")
        L.paste(tbar, (0, H - tb))
        pw = int(150 * s)
        pill = gradient(pw, tb, (84, 178, 74), (40, 130, 36)).convert("RGBA")
        pm = Image.new("L", (pw, tb), 0)
        ImageDraw.Draw(pm).rounded_rectangle((-tb, 0, pw - 1, tb - 1), radius=int(tb * 0.55), fill=255)
        L.paste(pill, (0, H - tb), pm)
    _comp(img, L)


def _glassdesk(img, T, s, kind):
    """Deep blue wallpaper with soft swooshes of light, a see-through glass title bar (and a dark glass bar below)."""
    W, H = img.size
    L = _layer(img)
    d = ImageDraw.Draw(L)
    # swooshes: wide arcs of light sweeping across, blurred
    glow = _layer(img)          # a wash of light from the upper middle
    ImageDraw.Draw(glow).ellipse((W * 0.2, -H * 0.5, W * 1.1, H * 0.6), fill=(70, 160, 240, 90))
    _comp(img, glow.filter(ImageFilter.GaussianBlur(max(W, H) * 0.08)))
    for i, (amp, off, a, col) in enumerate(((0.35, 0.58, 170, (120, 210, 255)), (0.28, 0.78, 130, (255, 255, 255)),
                                            (0.45, 0.38, 110, (90, 185, 255)), (0.22, 0.95, 120, (160, 230, 255)))):
        pts = [(x, H * (off - amp * math.sin((x / W) * math.pi * 0.9 + i * 0.6))) for x in range(-20, W + 21, 10)]
        d.line(pts, fill=col + (a,), width=int((14 + 10 * i) * s))
    _comp(img, L.filter(ImageFilter.GaussianBlur(10 * s)))
    sharp = _layer(img)
    sd = ImageDraw.Draw(sharp)
    pts = [(x, H * (0.62 - 0.33 * math.sin((x / W) * math.pi * 0.9))) for x in range(-20, W + 21, 8)]
    sd.line(pts, fill=(225, 247, 255, 200), width=max(2, int(3 * s)))
    pts = [(x, H * (0.82 - 0.26 * math.sin((x / W) * math.pi * 0.9 + 0.6))) for x in range(-20, W + 21, 8)]
    sd.line(pts, fill=(200, 235, 255, 140), width=max(1, int(2 * s)))
    _comp(img, sharp.filter(ImageFilter.GaussianBlur(1 * s)))
    # glass title bar: the wallpaper shows through, frosted and lightened
    bh = int(30 * s)
    region = img.crop((0, 0, W, bh)).filter(ImageFilter.GaussianBlur(6 * s))
    frost = Image.new("RGBA", (W, bh), (190, 222, 252, 130))
    region.alpha_composite(frost)
    hl = _layer(region)
    ImageDraw.Draw(hl).rectangle((0, 0, W, bh // 2), fill=(255, 255, 255, 45))
    region.alpha_composite(hl)
    img.paste(region, (0, 0))
    G = _layer(img)
    g = ImageDraw.Draw(G)
    g.line((0, bh, W, bh), fill=(20, 40, 70, 200), width=1)
    g.line((0, bh - 1, W, bh - 1), fill=(255, 255, 255, 80), width=1)
    _caption_buttons(g, W - int(8 * s), 0, bh, s, "glass")
    if kind != "header":       # dark glass bar along the bottom with a round glowing button
        tb = int(48 * s)
        g.rectangle((0, H - tb, W, H), fill=(8, 18, 34, 175))
        g.line((0, H - tb, W, H - tb), fill=(255, 255, 255, 70), width=1)
        r = int(tb * 0.42)
        cx, cy = int(tb * 0.9), H - tb // 2
        orb = _layer(img)
        od = ImageDraw.Draw(orb)
        od.ellipse((cx - r * 1.6, cy - r * 1.6, cx + r * 1.6, cy + r * 1.6), fill=(90, 190, 255, 110))
        _comp(G, orb.filter(ImageFilter.GaussianBlur(6 * s)))
        g.ellipse((cx - r, cy - r, cx + r, cy + r), fill=(28, 100, 190, 255), outline=(170, 215, 255, 220), width=max(1, int(1.5 * s)))
        g.ellipse((cx - r * 0.75, cy - r * 0.85, cx + r * 0.75, cy - r * 0.05), fill=(255, 255, 255, 110))
    _comp(img, G)


def _lightstream(img, T, s, kind):
    """Deep space with streams of electric light sweeping up from the bottom left, a scatter of glowing particles and,
    on the full-screen cards, a holographic floor grid fading into the distance."""
    W, H = img.size
    rnd = random.Random(2040)
    a2, acc = T.c["accent2"], T.c["accent"]
    # ambient light: a big blue bloom top right, a cyan one low left
    amb = _layer(img)
    ad = ImageDraw.Draw(amb)
    ad.ellipse((W * 0.45, -H * 0.9, W * 1.25, H * 0.7), fill=(40, 110, 255, 120))
    ad.ellipse((-W * 0.25, H * 0.35, W * 0.35, H * 1.6), fill=a2 + (70,))
    _comp(img, amb.filter(ImageFilter.GaussianBlur(max(W, H) * 0.09)))
    if kind != "header":           # holographic floor
        fl = _layer(img)
        fd = ImageDraw.Draw(fl)
        hz = H * 0.68
        for i in range(-14, 15):
            fd.line((W / 2 + i * W * 0.012, hz, W / 2 + i * W * 0.16, H), fill=a2 + (34,), width=max(1, int(s)))
        y, k = hz, 6 * s
        while y < H:
            fd.line((0, y, W, y), fill=a2 + (int(18 + 40 * (y - hz) / (H - hz)),), width=max(1, int(s)))
            y += k
            k *= 1.22
        _comp(img, fl)

    def curve(p0, p1, p2, n=80):
        return [((1 - t) ** 2 * p0[0] + 2 * (1 - t) * t * p1[0] + t * t * p2[0],
                 (1 - t) ** 2 * p0[1] + 2 * (1 - t) * t * p1[1] + t * t * p2[1]) for t in (i / n for i in range(n + 1))]
    gx = img.info.get("gutter", 0.35)
    # header: the brightest stream sweeps along the bottom and climbs through the gap beside the clock (clear of the
    # text); the others run behind the glass box, where they show through frosted
    ribbons = ([((-0.02, 1.02), (gx + 0.01, 1.0), (gx + 0.06, -0.15), 1.0), ((0.2, 1.15), (0.62, 0.75), (1.05, 0.05), 0.8),
                ((gx + 0.05, 1.1), (0.8, 0.95), (1.05, 0.45), 0.55), ((0.5, -0.1), (0.75, 0.35), (1.05, 0.2), 0.4)]
               if kind == "header" else
               [((-0.05, 0.95), (0.35, 0.85), (1.05, 0.1), 1.0), ((-0.05, 1.1), (0.45, 0.9), (1.05, 0.3), 0.75),
                ((0.1, 1.05), (0.5, 0.45), (1.05, -0.15), 0.6), ((-0.05, 0.75), (0.25, 0.6), (0.75, -0.1), 0.4)])
    soft, mid, core = _layer(img), _layer(img), _layer(img)
    flares = []
    for i, (p0, p1, p2, k) in enumerate(ribbons):
        pts = curve((p0[0] * W, p0[1] * H), (p1[0] * W, p1[1] * H), (p2[0] * W, p2[1] * H))
        ImageDraw.Draw(soft).line(pts, fill=(50, 130, 255, int(190 * k)), width=int(64 * s * k + 8))
        ImageDraw.Draw(mid).line(pts, fill=a2 + (int(235 * k),), width=int(13 * s * k + 2))
        ImageDraw.Draw(core).line(pts, fill=(230, 247, 255, 255), width=max(1, int(3 * s * k)))
        if i == 0:
            flares.append(pts[int(len(pts) * (0.82 if kind == "header" else 0.7))])
    _comp(img, soft.filter(ImageFilter.GaussianBlur(26 * s)))
    _comp(img, mid.filter(ImageFilter.GaussianBlur(5 * s)))
    _comp(img, core.filter(ImageFilter.GaussianBlur(0.7 * s)))
    fl = _layer(img)                  # a flare where the brightest stream peaks
    fd = ImageDraw.Draw(fl)
    for (fx, fy) in flares:           # a small hot core, a faint halo and a horizontal lens streak
        for rr, a in ((34, 34), (12, 120), (4, 255)):
            r_ = rr * s
            fd.ellipse((fx - r_, fy - r_, fx + r_, fy + r_), fill=(215, 240, 255, a))
        fd.line((fx - 220 * s, fy, fx + 220 * s, fy), fill=(200, 232, 255, 90), width=max(1, int(1.5 * s)))
        fd.line((fx - 70 * s, fy, fx + 70 * s, fy), fill=(235, 248, 255, 200), width=max(1, int(2 * s)))
    _comp(img, fl.filter(ImageFilter.GaussianBlur(2.2 * s)))
    # particles
    pl = _layer(img)
    pd = ImageDraw.Draw(pl)
    for _ in range(46 if kind == "header" else 90):
        x, y = rnd.uniform(0, W), rnd.uniform(0, H)
        rr = rnd.choice((1, 1, 1.5, 2, 3.5)) * s
        col = rnd.choice(((200, 235, 255), a2, (255, 255, 255), acc if rnd.random() < 0.08 else a2))
        pd.ellipse((x - rr, y - rr, x + rr, y + rr), fill=col + (rnd.randint(70, 200),))
    _comp(img, pl.filter(ImageFilter.GaussianBlur(0.8 * s)))
    if kind == "header":           # a lit glass edge where the header meets the listings
        e = _layer(img)
        ImageDraw.Draw(e).line((0, H - 2, W, H - 2), fill=a2 + (200,), width=max(2, int(2 * s)))
        _comp(img, e.filter(ImageFilter.GaussianBlur(2 * s)))
        ImageDraw.Draw(img).line((0, H - 1, W, H - 1), fill=(190, 230, 255, 255), width=1)


def _cavern(img, T, s, kind):
    """An alien cavern in 16-bit pixels: stepped rock above and below, glowing crystals in the rock, a faint grid of
    explored rooms (a few lit), pixel stars, and on the header a row of energy tanks."""
    W, H = img.size
    rnd = random.Random(1994)
    px = max(2, int(4 * s))                      # the "pixel" size
    L = _layer(img)
    d = ImageDraw.Draw(L)
    teal, pink, orange = T.c["accent2"], (224, 72, 160), T.c["accent"]
    # the map grid and a few explored rooms
    cell = int(24 * s)
    for x in range(0, W, cell):
        d.line((x, 0, x, H), fill=teal + (16,), width=1)
    for y in range(0, H, cell):
        d.line((0, y, W, y), fill=teal + (16,), width=1)
    for _ in range(7 if kind == "header" else 14):
        cx, cy = rnd.randrange(0, max(1, W // cell)) * cell, rnd.randrange(0, max(1, H // cell)) * cell
        w, h = cell * rnd.choice((1, 2, 3)), cell * rnd.choice((1, 1, 2))
        d.rectangle((cx, cy, cx + w, cy + h), fill=pink + (58,), outline=pink + (150,))
        d.rectangle((cx + w // 2 - px, cy - 1, cx + w // 2 + px, cy + 1), fill=teal + (170,))      # a door marker
    # stars
    for _ in range(int(W * H / (900 * s * s))):
        x, y = rnd.randrange(0, W) // px * px, rnd.randrange(0, H) // px * px
        d.rectangle((x, y, x + px - 1, y + px - 1), fill=(200, 220, 255, rnd.randint(40, 150)))
    _comp(img, L)
    # rock: stepped columns of pixel blocks, top (stalactites) and bottom
    R_ = _layer(img)
    rd = ImageDraw.Draw(R_)
    rock, rock_hi = (44, 26, 78), (110, 74, 170)
    blk = px * 2
    top_max = H * (0.10 if kind == "header" else 0.18)
    bot_max = H * (0.16 if kind == "header" else 0.24)
    hb, ht = bot_max * 0.5, top_max * 0.5
    crystals = []
    for x in range(0, W + blk, blk):
        hb = max(blk, min(bot_max, hb + rnd.choice((-blk, 0, 0, blk))))
        ht = max(0, min(top_max, ht + rnd.choice((-blk, 0, 0, blk))))
        rd.rectangle((x, H - hb, x + blk - 1, H), fill=rock + (255,))
        rd.rectangle((x, H - hb, x + blk - 1, H - hb + px - 1), fill=rock_hi + (255,))
        for _ in range(3):                    # a few darker pixels for texture
            yy, xx = (H - rnd.uniform(0, hb - px * 2)) // px * px, x + rnd.choice((0, px))
            rd.rectangle((xx, yy, xx + px - 1, yy + px - 1), fill=(24, 14, 44, 255))
        if ht:
            rd.rectangle((x, 0, x + blk - 1, ht), fill=rock + (255,))
            rd.rectangle((x, ht - px + 1, x + blk - 1, ht), fill=rock_hi + (255,))
        clear_of_text = x > W * 0.42           # the clock and date (header) / channel name (cards) sit on the left
        if rnd.random() < 0.06 and (kind != "header" or clear_of_text):
            crystals.append((x + blk // 2, H - hb - px * 2, rnd.choice((teal, pink, (120, 255, 120)))))
        if ht and rnd.random() < 0.03 and (kind == "header" or clear_of_text):
            crystals.append((x + blk // 2, ht + px * 2, rnd.choice((teal, pink))))
    _comp(img, R_)
    # glowing crystals: a soft halo, then a crisp pixel diamond
    G = _layer(img)
    gd = ImageDraw.Draw(G)
    for (x, y, c) in crystals:
        r = px * 7
        gd.ellipse((x - r, y - r, x + r, y + r), fill=c + (70,))
    _comp(img, G.filter(ImageFilter.GaussianBlur(px * 3)))
    C = _layer(img)
    cd = ImageDraw.Draw(C)
    for (x, y, c) in crystals:
        k = px * 2
        cd.polygon([(x, y - k * 2), (x + k, y), (x, y + k), (x - k, y)], fill=c + (255,))
        cd.polygon([(x, y - k * 2), (x + k // 2, y - k // 2), (x, y)], fill=mix(c, (255, 255, 255), 0.6) + (255,))
    if kind == "header":          # energy tanks along the top left
        tw, th = px * 4, px * 3
        for i in range(8):
            x0, y0 = int(14 * s) + i * (tw + px), int(8 * s)
            cd.rectangle((x0, y0, x0 + tw, y0 + th), fill=(4, 8, 20, 255))
            cd.rectangle((x0 + 1, y0 + 1, x0 + tw - 1, y0 + th - 1), fill=(orange if i < 6 else (60, 40, 30)) + (255,))
            if i < 6:
                cd.rectangle((x0 + 1, y0 + 1, x0 + tw - 1, y0 + max(2, th // 3)), fill=mix(orange, (255, 255, 255), 0.45) + (255,))
    else:                         # a hatch door on the right wall
        dw, dh = px * 6, int(H * 0.34)
        dx, dy = W - dw - px * 2, int(H * 0.5 - dh / 2)
        blue = (40, 120, 255)
        cd.rectangle((dx - px * 2, dy - px * 3, dx + dw + px * 2, dy + dh + px * 3), fill=(70, 84, 120, 255))
        cd.rounded_rectangle((dx, dy, dx + dw, dy + dh), radius=dw // 2, fill=blue + (255,))
        cd.rounded_rectangle((dx + px, dy + px * 2, dx + px * 3, dy + dh - px * 2), radius=px, fill=(150, 200, 255, 255))
        G2 = _layer(img)
        ImageDraw.Draw(G2).rounded_rectangle((dx - px * 3, dy - px * 3, dx + dw + px * 3, dy + dh + px * 3), radius=dw, fill=blue + (90,))
        _comp(img, G2.filter(ImageFilter.GaussianBlur(px * 4)))
    _comp(img, C)


DECOS = {"stripes": _stripes, "vhs": _vhs, "rainbow70s": _rainbow70s, "circuit": _circuit, "sunburst": _sunburst,
         "memphis": _memphis, "outrun": _outrun, "teletext": _teletext, "tokyo": _tokyo, "bubbles": _bubbles,
         "crt": _crt, "starburst": _starburst, "pixel": _pixel, "aurora": _aurora, "newsdesk": _newsdesk,
         "halftone": _halftone, "newsprint": _newsprint, "checker": _checker, "titlebar": _titlebar,
         "hillside": _hillside, "glassdesk": _glassdesk, "lightstream": _lightstream, "cavern": _cavern}


# ------------------------------------------------------------------ programme cells

def draw_cell(img, d, box, fill, T, s, current=False):
    """Draws one guide cell in the theme's style. Text is drawn separately. Boxes too small for the style's
    borders and insets (a short break can be only a few pixels wide) are drawn as plain blocks."""
    x0, y0, x1, y1 = box
    inset = {"pixel": 3 * max(2, int(4 * s)), "chunky": 2 * max(2, int(4 * s)), "deco": 3 * max(3, int(4 * s)),
             "gloss": 2 * int(T.radius * s) + 8, "soft3d": 2 * int(T.radius * s) + 4, "glass": 2 * int(T.radius * s) + 6,
             "metal": int(8 * s) + 4,
             "round": 4, "glow": 4, "cut": 6, "bevel": 2 * max(2, int(3 * s)) + 2}
    if x1 - x0 < inset.get(T.cell, 2) or y1 - y0 < inset.get(T.cell, 2):
        d.rectangle((x0, y0, max(x0, x1), max(y0, y1)), fill=fill)
        return
    try:
        _draw_cell(img, d, box, fill, T, s, current)
        if T.finish in ("sheen", "foil") and T.cell in _SHEEN_SHAPES:
            sheen(img, box, T, s, fill, 0.55 if T.finish == "foil" else 1.0)
    except ValueError:      # never let one odd box take the guide channel down
        d.rectangle((x0, y0, max(x0, x1), max(y0, y1)), fill=fill)


def _draw_cell(img, d, box, fill, T, s, current=False):
    x0, y0, x1, y1 = box
    border = T.c["cell_border"]
    st, r = T.cell, int(T.radius * s)
    w1 = max(1, int(1 * s))
    if st == "flat":
        d.rectangle(box, fill=fill)
        d.line((x0, y0, x1, y0), fill=border, width=1)
    elif st == "bevel":
        d.rectangle(box, fill=fill)
        hi, lo = mix(fill, (255, 255, 255), 0.45), mix(fill, (0, 0, 0), 0.5)
        b = max(2, int(3 * s))
        d.polygon([(x0, y0), (x1, y0), (x1 - b, y0 + b), (x0 + b, y0 + b), (x0 + b, y1 - b), (x0, y1)], fill=hi)
        d.polygon([(x1, y1), (x0, y1), (x0 + b, y1 - b), (x1 - b, y1 - b), (x1 - b, y0 + b), (x1, y0)], fill=lo)
    elif st == "round":
        d.rounded_rectangle(box, radius=min(r, int((y1 - y0) / 2)), fill=fill)
    elif st == "cut":
        c = min(14 * s, (x1 - x0) / 3)
        d.polygon([(x0 + c, y0), (x1, y0), (x1, y1 - c), (x1 - c, y1), (x0, y1), (x0, y0 + c)], fill=fill,
                  outline=mix(border, fill, 0.55))
        d.line((x0 + c, y0, x0 + min(x1 - x0, 60 * s), y0), fill=border, width=max(2, int(2 * s)))
    elif st == "deco":
        d.rectangle(box, fill=fill)
        d.rectangle(box, outline=mix(border, fill, 0.35), width=w1)
        k = max(3, int(4 * s))
        if x1 - x0 > 3 * k:
            d.rectangle((x0 + k, y0 + k, x1 - k, y1 - k), outline=mix(border, fill, 0.7), width=1)
    elif st == "chunky":
        off = max(2, int(4 * s))
        d.rounded_rectangle((x0 + off, y0 + off, x1, y1), radius=r, fill=border)
        d.rounded_rectangle((x0, y0, x1 - off, y1 - off), radius=r, fill=fill, outline=border, width=max(2, int(2.5 * s)))
    elif st == "glow":
        d.rounded_rectangle(box, radius=r, fill=fill, outline=border, width=max(1, int(2 * s)))
    elif st == "epg":
        d.rectangle(box, fill=fill, outline=border, width=1)
        if current:
            d.rectangle((x0, y0, x0 + max(3, int(5 * s)), y1), fill=T.c["accent"])
    elif st == "gloss":
        d.rounded_rectangle(box, radius=r, fill=fill, outline=border, width=max(1, int(1.5 * s)))
        hl = mix(fill, (255, 255, 255), 0.7 if sum(fill) > 540 else 0.2)
        mid = y0 + (y1 - y0) * 0.45
        if x1 - x0 > 2 * r + 4:
            d.rounded_rectangle((x0 + 3 * s, y0 + 3 * s, x1 - 3 * s, mid), radius=max(1, r - 3), fill=hl)
    elif st == "outline":
        d.rectangle(box, fill=fill, outline=border, width=w1)
    elif st == "glass":
        _glass_cell(img, d, box, fill, T, s, r)
    elif st == "metal":
        metal_frame(d, box, fill, T.c["cell_border"], s)
    elif st == "soft3d":
        sh = max(1, int(2 * s))
        d.rounded_rectangle((x0, y0 + sh, x1, y1), radius=r, fill=mix(border, (0, 0, 0), 0.15))     # a little shadow
        d.rounded_rectangle((x0, y0, x1, y1 - sh), radius=r, fill=fill, outline=border, width=w1)
        if y1 - y0 > 3 * r and x1 - x0 > 2 * r + 4:
            d.line((x0 + r, y0 + w1 + 1, x1 - r, y0 + w1 + 1), fill=mix(fill, (255, 255, 255), 0.8), width=w1)
    elif st == "pixel":
        p = max(2, int(4 * s))
        d.rectangle((x0 + p, y0, x1 - p, y1), fill=(0, 0, 0))
        d.rectangle((x0, y0 + p, x1, y1 - p), fill=(0, 0, 0))
        d.rectangle((x0 + p, y0 + p, x1 - p, y1 - p), fill=fill)
        d.rectangle((x0 + p, y0 + p, x1 - p, y0 + 2 * p - 1), fill=mix(fill, (255, 255, 255), 0.35))
    else:
        d.rectangle(box, fill=fill)
    if current and st not in ("epg",):
        d.line((x0, y1 - max(2, int(3 * s)), x1, y1 - max(2, int(3 * s))), fill=T.c["accent"], width=max(2, int(3 * s)))


def metal_frame(d, box, fill, steel, s, thick=2):
    """A 16-bit game menu frame: a dark outline, a bevelled steel band (lit top left, shaded bottom right), a dark
    inner line, then the fill."""
    x0, y0, x1, y1 = (int(round(v)) for v in box)
    if x1 - x0 < 8 or y1 - y0 < 8:
        d.rectangle((x0, y0, max(x0, x1), max(y0, y1)), fill=fill)
        return
    p = max(1, int(thick * s))
    dark = (4, 8, 20)
    d.rectangle((x0, y0, x1, y1), fill=dark)
    d.rectangle((x0 + 1, y0 + 1, x1 - 1, y1 - 1), fill=mix(steel, (0, 0, 0), 0.45))
    hi = mix(steel, (255, 255, 255), 0.35)
    d.polygon([(x0 + 1, y1 - 1), (x0 + 1, y0 + 1), (x1 - 1, y0 + 1), (x1 - 1 - p, y0 + 1 + p), (x0 + 1 + p, y0 + 1 + p),
               (x0 + 1 + p, y1 - 1 - p)], fill=hi)
    d.rectangle((x0 + 1 + p, y0 + 1 + p, x1 - 1 - p, y1 - 1 - p), fill=steel)
    k = 1 + p + max(1, p // 2)
    d.rectangle((x0 + k, y0 + k, x1 - k, y1 - k), fill=dark)
    d.rectangle((x0 + k + 1, y0 + k + 1, x1 - k - 1, y1 - k - 1), fill=fill)


_GLASS_CACHE = {}
_SHEEN_CACHE = {}
_SHEEN_SHAPES = ("flat", "round", "glow", "cut", "epg", "deco", "outline")


def _shape_mask(T, s, w, h):
    """A cell's shape (as _draw_cell draws it) as an L mask of w x h."""
    m = Image.new("L", (w, h), 0)
    md = ImageDraw.Draw(m)
    r = int(T.radius * s)
    if T.cell in ("round", "glow", "gloss") and r:
        md.rounded_rectangle((0, 0, w - 1, h - 1), radius=min(r, h // 2), fill=255)
    elif T.cell == "cut":
        c = min(14 * s, w / 3)
        md.polygon([(c, 0), (w, 0), (w, h - c), (w - c, h), (0, h), (0, c)], fill=255)
    else:
        md.rectangle((0, 0, w - 1, h - 1), fill=255)
    return m


def sheen(img, box, T, s, fill, strength=1.0, mask=None):
    """Light from above on a box already drawn on img (RGBA): a soft highlight down from the top, a crisp lit top edge
    and a little shade at the bottom, clipped to the box's shape. The finishing touch of the "sheen" themes."""
    x0, y0, x1, y1 = (int(round(v)) for v in box)
    w, h = x1 - x0 + 1, y1 - y0 + 1
    if w < 6 or h < 6:
        return
    dark = sum(fill[:3]) < 3 * 140
    key = (w, h, T.cell, int(T.radius * s), dark, round(strength, 2), mask is not None)
    ov = None if mask is not None else _SHEEN_CACHE.get(key)
    if ov is None:
        top_a = int((40 if dark else 70) * strength)
        bot_a = int((46 if dark else 26) * strength)
        a = Image.new("L", (1, 256))
        for i in range(256):
            t = i / 255
            a.putpixel((0, i), int(top_a * max(0.0, 1 - t / 0.55) ** 1.5))
        hi = Image.new("RGBA", (w, h), (255, 255, 255, 0))
        hi.putalpha(a.resize((w, h)))
        b = Image.new("L", (1, 256))
        for i in range(256):
            t = i / 255
            b.putpixel((0, i), int(bot_a * max(0.0, (t - 0.62) / 0.38) ** 1.4))
        lo = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        lo.putalpha(b.resize((w, h)))
        ov = Image.alpha_composite(hi, lo)
        edge = ImageDraw.Draw(ov)
        lw = max(1, int(s))
        inset = int(T.radius * s) if T.cell in ("round", "glow") else (int(min(14 * s, w / 3)) if T.cell == "cut" else 0)
        edge.line((inset, 0, w - 1 - inset, 0), fill=(255, 255, 255, int((60 if dark else 120) * strength)), width=lw)
        m = mask if mask is not None else _shape_mask(T, s, w, h)
        if m.size != (w, h):
            m = m.resize((w, h))
        ov.putalpha(Image.composite(ov.getchannel("A"), Image.new("L", (w, h), 0), m))
        if mask is None:
            if len(_SHEEN_CACHE) > 500:
                _SHEEN_CACHE.clear()
            _SHEEN_CACHE[key] = ov
    img.alpha_composite(ov, (x0, y0))


def soft_shadow(img, box, T, s, r=None, strength=1.0):
    """A soft drop shadow under a panel (drawn on img before the panel)."""
    x0, y0, x1, y1 = (int(round(v)) for v in box)
    W, H = img.size
    m = int(30 * s)
    gx0, gy0, gx1, gy1 = max(0, x0 - m), max(0, y0 - m), min(W, x1 + m), min(H, y1 + m + int(10 * s))
    if gx1 <= gx0 or gy1 <= gy0:
        return
    r = int(max(T.radius, 10) * s) if r is None else r
    sh = Image.new("RGBA", (gx1 - gx0, gy1 - gy0), (0, 0, 0, 0))
    a = int((70 if T.light else 150) * strength)
    ImageDraw.Draw(sh).rounded_rectangle((x0 - gx0, y0 - gy0 + int(8 * s), x1 - gx0, y1 - gy0 + int(8 * s)), radius=r,
                                         fill=(0, 0, 0, a))
    img.alpha_composite(sh.filter(ImageFilter.GaussianBlur(14 * s)), (gx0, gy0))


def lit_bar(T, W, h):
    """The time bar (and other bars) for finished themes: a vertical gradient, metallic for "foil"."""
    tb = T.c["timebar"]
    if T.finish == "foil":
        return gradient(W, h, mix(tb, (255, 255, 255), 0.42), mix(tb, (0, 0, 0), 0.38))
    return gradient(W, h, mix(tb, (255, 255, 255), 0.2 if T.finish != "glass" else 0.28), mix(tb, (0, 0, 0), 0.26))


def _glass_cell(img, d, box, fill, T, s, r):
    """A pane of frosted glass: lit from above (lighter at the top, a soft sheen across it), a thin bright rim and a
    crisp highlight along the top edge."""
    x0, y0, x1, y1 = (int(round(v)) for v in box)
    w, h = max(1, x1 - x0 + 1), max(1, y1 - y0 + 1)
    r = min(r, h // 2, w // 2)
    key = (w, h, fill, r, T.c["bg"])
    pane = _GLASS_CACHE.get(key)
    if pane is None:
        top, bot = mix(fill, (255, 255, 255), 0.55), mix(fill, T.c["bg"], 0.14)
        pane = gradient(w, h, top, bot).convert("RGBA")
        sheen = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        k = min(w, 6 * h)               # a diagonal band of light across the left part
        ImageDraw.Draw(sheen).polygon([(k * 0.10, 0), (k * 0.32, 0), (k * 0.22, h), (0, h)], fill=(255, 255, 255, 46))
        pane.alpha_composite(sheen.filter(ImageFilter.GaussianBlur(max(1, h / 10))))
        m = Image.new("L", (w, h), 0)
        ImageDraw.Draw(m).rounded_rectangle((0, 0, w - 1, h - 1), radius=r, fill=255)
        pane.putalpha(m)
        if len(_GLASS_CACHE) > 400:
            _GLASS_CACHE.clear()
        _GLASS_CACHE[key] = pane
    img.alpha_composite(pane, (x0, y0))
    w1 = max(1, int(1 * s))
    d.rounded_rectangle((x0, y0, x1, y1), radius=r, outline=mix(fill, (255, 255, 255), 0.75), width=w1)
    if w > 2 * r + 4:
        d.line((x0 + r, y0 + w1, x1 - r, y0 + w1), fill=(255, 255, 255), width=w1)
        d.line((x0 + r, y1 - w1, x1 - r, y1 - w1), fill=mix(fill, T.c["bg"], 0.4), width=w1)


def glass_panel(img, box, T, s, tint_alpha=118):
    """A frosted glass panel on img (RGBA): what's behind it shows through blurred and tinted, with a soft glow around
    the edge, a sheen from the top and a bright rim."""
    x0, y0, x1, y1 = (int(round(v)) for v in box)
    W, H = img.size
    x0, y0, x1, y1 = max(0, x0), max(0, y0), min(W, x1), min(H, y1)
    if x1 - x0 < 8 or y1 - y0 < 8:
        return
    c = T.c
    r = int(max(T.radius, 14) * s)
    # glow around the edge
    m = int(26 * s)
    gx0, gy0, gx1, gy1 = max(0, x0 - m), max(0, y0 - m), min(W, x1 + m), min(H, y1 + m)
    glow = Image.new("RGBA", (gx1 - gx0, gy1 - gy0), (0, 0, 0, 0))
    ImageDraw.Draw(glow).rounded_rectangle((x0 - gx0, y0 - gy0, x1 - gx0, y1 - gy0), radius=r,
                                           outline=c["accent2"] + (220,), width=max(2, int(7 * s)))
    img.alpha_composite(glow.filter(ImageFilter.GaussianBlur(11 * s)), (gx0, gy0))
    # the frosted pane
    pane = img.crop((x0, y0, x1, y1)).filter(ImageFilter.GaussianBlur(9 * s))
    pane.alpha_composite(Image.new("RGBA", pane.size, c["spot_bg"] + (tint_alpha,)))
    w, h = pane.size
    hl = Image.new("L", (1, 256))
    for i in range(256):
        hl.putpixel((0, i), int(max(0.0, 1 - i / 150) ** 1.6 * 62))
    sheen = Image.new("RGBA", (w, h), (255, 255, 255, 0))
    sheen.putalpha(hl.resize((w, h)))
    pane.alpha_composite(sheen)
    band = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    ImageDraw.Draw(band).polygon([(w * 0.52, 0), (w * 0.70, 0), (w * 0.48, h), (w * 0.30, h)], fill=(255, 255, 255, 16))
    pane.alpha_composite(band.filter(ImageFilter.GaussianBlur(18 * s)))
    mask = Image.new("L", (w, h), 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, w - 1, h - 1), radius=r, fill=255)
    img.paste(pane, (x0, y0), mask)
    # rim: bright along the top, softer down the sides
    L = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    ld = ImageDraw.Draw(L)
    ld.rounded_rectangle((0, 0, w - 1, h - 1), radius=r, outline=c["spot_border"] + (170,), width=max(1, int(1.5 * s)))
    ld.line((r, 1, w - r, 1), fill=(255, 255, 255, 200), width=max(1, int(1.5 * s)))
    img.alpha_composite(L, (x0, y0))


def text_glow(layer, s, color=None, radius=3.0, strength=2):
    """Returns layer composited over its own blurred copy (neon glow)."""
    g = layer.filter(ImageFilter.GaussianBlur(radius * s))
    out = Image.new("RGBA", layer.size, (0, 0, 0, 0))
    for _ in range(strength):
        out.alpha_composite(g)
    out.alpha_composite(layer)
    return out


# ------------------------------------------------------------------ web (admin / TV / remote)

EXTRA_CSS = {
    "retro_cable": """
body { background-image: repeating-linear-gradient(0deg, #0000 0 2px, #00000033 2px 3px); }
header.top { background: linear-gradient(180deg, #2a2ad0, #000058 60%) !important; border-right: 3px solid #ff5555; }
.card, .btn, .eguide .prog { box-shadow: inset 2px 2px 0 #ffffff40, inset -2px -2px 0 #00000080; border-radius: 0 !important; }
h1, h2, .brand { text-transform: uppercase; letter-spacing: .06em; }
#banner, #controls, #guide, .np, .rbtn, .rocker, .keys button, #castpick .box { border-radius: 0 !important; box-shadow: inset 3px 3px 0 #ffffff33, inset -3px -3px 0 #0008; }
""",
    "groovy70s": """
header.top { background: linear-gradient(90deg, #5c3419 calc(100% - 18px), #b0401e calc(100% - 18px) calc(100% - 12px), #e0622a calc(100% - 12px) calc(100% - 6px), #f2b134 calc(100% - 6px)) !important; padding-right: 30px !important; }
.card { border-radius: 22px; } .btn { border-radius: 99px; }
h1 { font-style: italic; }
#banner, #controls, #guide, .np { border-radius: 26px !important; }
""",
    "futuristic": """
body { background-image: linear-gradient(#00e5ff0a 1px, transparent 1px), linear-gradient(90deg, #00e5ff0a 1px, transparent 1px); background-size: 32px 32px; }
.card { clip-path: polygon(14px 0, 100% 0, 100% calc(100% - 14px), calc(100% - 14px) 100%, 0 100%, 0 14px); border-color: #00e5ff55; box-shadow: inset 0 0 30px #00e5ff10; }
.btn { border-color: #00e5ff66; box-shadow: 0 0 10px #00e5ff22; }
.btn.primary { box-shadow: 0 0 16px #00e5ff88; }
h1, h2, .brand, #banner .num, .gi .n { text-shadow: 0 0 12px #00e5ff99; letter-spacing: .08em; }
#banner, #controls, #guide, .np, .volrow, .rocker { border-color: #00e5ff88 !important; box-shadow: 0 0 24px #00e5ff33, inset 0 0 24px #00e5ff14 !important; }
""",
    "artdeco": """
header.top { border-right: 2px solid #d4af37; box-shadow: 4px 0 0 #0c0b09, 5px 0 0 #d4af3788; }
.card { border: 1px solid #d4af37; outline: 1px solid #d4af3755; outline-offset: -6px; border-radius: 0; }
.btn { border-radius: 0; border-color: #d4af37; letter-spacing: .08em; text-transform: uppercase; font-size: 13px; }
h1, h2, h3, .brand { text-transform: uppercase; letter-spacing: .14em; }
nav a { text-transform: uppercase; letter-spacing: .06em; font-size: 13px; }
h1 { text-align: left; border-bottom: 1px solid #d4af37; padding-bottom: 6px; }
#banner, #guide, .np, #castpick .box { border-radius: 0 !important; border: 1px solid #d4af37 !important; outline: 1px solid #d4af3766; outline-offset: -6px; }
""",
    "memphis": """
body { background-image: radial-gradient(#1e1b4b22 1.5px, transparent 1.5px); background-size: 22px 22px; }
header.top { background: #fff !important; border-right: 3px solid #1e1b4b; }
.card { border: 2.5px solid #1e1b4b; box-shadow: 6px 6px 0 #1e1b4b; border-radius: 18px; }
.btn { border: 2px solid #1e1b4b; box-shadow: 3px 3px 0 #1e1b4b; border-radius: 99px; }
.btn:active { transform: translate(2px, 2px); box-shadow: 1px 1px 0 #1e1b4b; }
.btn.primary { background: #ff6b6b; color: #fff; }
input[type=text], input[type=number], input[type=password], input[type=url], select, textarea { border: 2px solid #1e1b4b; }
#banner, #controls, #guide, .np, .volrow, #castpick .box { border: 2.5px solid #1e1b4b !important; box-shadow: 6px 6px 0 #1e1b4b !important; }
""",
    "synthwave": """
body { background: linear-gradient(180deg, #12041f 0%, #2a0845 55%, #12041f 100%) fixed; }
header.top { background: linear-gradient(180deg, #3b0a5c, #12041f 70%) !important; border-right: 2px solid #ff2a6d; box-shadow: 0 0 22px #ff2a6d66; }
h1, .brand { text-shadow: 0 0 14px #ff2a6d, 0 0 2px #fff; }
.card { border-color: #ff2a6d66; box-shadow: 0 0 22px #ff2a6d22; }
.btn.primary { background: linear-gradient(90deg, #ff2a6d, #05d9e8); color: #12041f; border: 0; }
#banner, #controls, #guide, .np, .volrow { border-color: #ff2a6d !important; box-shadow: 0 0 26px #ff2a6d55 !important; }
#banner .num, .gi .n { text-shadow: 0 0 12px #ffd319; }
""",
    "teletext": """
body { font-size: 20px !important; }
* { border-radius: 0 !important; }
header.top { background: #000 !important; border-right: 4px solid #0000ff; }
.card { border: 0; border-top: 6px solid #0000ff; }
h1 { background: #0000ff; color: #ffff00; padding: 4px 10px; display: inline-block; }
h2 { color: #00ffff; } h3 { color: #00ff00 !important; }
.btn { background: #00007a; border-color: #00ffff; color: #fff; }
.btn.primary { background: #ffff00; color: #000; }
""",
    "tokyo": """
header.top { background: #fff !important; border-right: 4px solid #e60033; box-shadow: -2px 0 0 #0068b7 inset; }
.card { box-shadow: 0 1px 3px #0001, 0 4px 14px #0000000d; border-radius: 6px; }
h1 { border-left: 6px solid #e60033; padding-left: 10px; }
#banner { background: #ffffffee !important; border-left: 8px solid #e60033 !important; }
#banner .num { color: #e60033 !important; }
""",
    "desktop01": """
body { background: radial-gradient(140% 55% at 25% 108%, #4fae32 0 47%, #3d8f27 52%, transparent 52.2%), linear-gradient(180deg, #2f6fd6 0%, #5a95e6 35%, #a9d0f7 75%) fixed; background-attachment: fixed; }
header.top { background: linear-gradient(180deg, #7ba2e7, #6375d6) !important; border-right: 1px solid #3b4fb0; color: #fff; }
.brand { color: #fff; } .sidefoot .ver { color: #e6eeff; }
nav a { color: #fff; border-radius: 4px; } nav a .ic { color: #fff; } nav a:hover { background: #ffffff33; color: #fff; }
nav a.active { background: #fff; color: #0c2a6b; } nav a.active .ic { color: #0a5fd8; } nav a.active::before { display: none; }
.card, .stat, .health { background: #ece9d8; border: 3px solid #0a5fd8; border-top-width: 0; border-radius: 8px 8px 3px 3px; box-shadow: 2px 3px 10px #0003; }
.card { border-top-width: 9px; box-shadow: inset 0 1px 0 #5fa2ff, 2px 3px 10px #0003; }
.card > h2:first-child { margin: -20px -20px 14px; padding: 6px 10px; background: linear-gradient(180deg, #3c8cfa 0%, #0a5fd8 18%, #0553d6 70%, #0a4cc2 100%); color: #fff; font-family: 'Trebuchet MS', var(--font-display); font-size: 15px; text-shadow: 1px 1px 0 #0a246a; border-radius: 6px 6px 0 0; }
h1 { color: #fff; text-shadow: 1px 1px 2px #0a246a; font-family: 'Trebuchet MS', var(--font-display); }
.pagehead .sub, main > .sub, main > p.sub, .row > .sub { color: #fff; text-shadow: 0 1px 1px #0a246a88; }
.btn { background: linear-gradient(180deg, #ffffff, #ecebe6 85%, #d6d0c5); color: #000; border: 1px solid #003c74; border-radius: 3px; }
.btn:hover { box-shadow: inset 0 0 0 2px #f8b330; }
.btn.primary { background: linear-gradient(180deg, #74c66b, #3c9a3c 45%, #2f852f); color: #fff; border-color: #1f5e1f; border-radius: 4px 12px 12px 4px; font-style: italic; font-weight: 700; text-shadow: 1px 1px 1px #0006; }
.btn.danger { color: #b3261e; }
input[type=text], input[type=number], input[type=password], input[type=url], input[type=search], select, textarea { border: 1px solid #7f9db9; border-radius: 0; background: #fff; color: #000; }
.chan .acts { background: #e3e0cf; }
.seg { background: #fff; border: 1px solid #7f9db9; } .seg button { color: #0c2a6b; } .seg button.on { background: #0a5fd8; color: #fff; }
.mbar { background: linear-gradient(180deg, #3c81f3, #245edb) !important; }
#banner, #guide, .np, #castpick .box, #subpick .box, #vizpick .box, #controls, .volrow { background: #ece9d8 !important; color: #0b1f44 !important; border: 3px solid #0a5fd8 !important; border-radius: 8px 8px 3px 3px !important; box-shadow: 3px 4px 14px #0005 !important; }
#guide header { background: linear-gradient(180deg, #3c8cfa 0%, #0a5fd8 18%, #0553d6 70%, #0a4cc2 100%) !important; color: #fff !important; border-radius: 4px 4px 0 0; }
#guide header span, #guide header .hint { color: #fff !important; }
#guide header button { background: linear-gradient(180deg, #ffffff, #ecebe6 85%, #d6d0c5) !important; border: 1px solid #003c74 !important; border-radius: 3px !important; }
#guide header button, #guide header button span { color: #0b1f44 !important; }
.gi.sel { background: #316ac5 !important; color: #fff !important; } .gi.sel small, .gi.sel .n, .gi.sel .nx small:first-child { color: #e6eeff !important; }
#controls button span { color: #0b1f44 !important; }
#controls button:focus span, #controls button:focus-visible span { color: #fff !important; }
""",
    "desktop09": """
body { background: radial-gradient(90% 60% at 70% 0%, #2f86e055, transparent 70%), radial-gradient(160% 40% at 30% 70%, transparent 48%, #7fd0ff2e 50%, transparent 53%), radial-gradient(150% 45% at 60% 95%, transparent 47%, #ffffff22 49%, transparent 52%), linear-gradient(180deg, #11457f, #0a2547 70%, #071b36) fixed; background-attachment: fixed; }
header.top { background: linear-gradient(180deg, #ffffff22, #ffffff0a 40%, #0000) , #0a1e3acc !important; backdrop-filter: blur(14px); border-right: 1px solid #ffffff40; box-shadow: inset -1px 0 0 #0006; }
nav a.active { background: linear-gradient(180deg, #ffffff40, #ffffff14 50%, #ffffff08 51%, #ffffff1c); box-shadow: inset 0 0 0 1px #ffffff55; color: #fff; }
nav a.active::before { display: none; } nav a:hover { background: #ffffff1a; }
.card, .stat, .health { background: linear-gradient(180deg, #ffffff26, #ffffff0d 35%, #ffffff08); border: 1px solid #ffffff55; border-radius: 8px; box-shadow: inset 0 1px 0 #ffffff66, inset 0 0 0 1px #0003, 0 10px 28px #0006; backdrop-filter: blur(12px); }
.btn { background: linear-gradient(180deg, #f2f2f2, #ebebeb 50%, #dddddd 51%, #cfcfcf); color: #000; border: 1px solid #707070; border-radius: 3px; text-shadow: none; }
.btn .ic { color: #1c3f66; }
.btn:hover { background: linear-gradient(180deg, #eaf6fd, #d9f0fc 50%, #bee6fd 51%, #a7d9f5); border-color: #3c7fb1; }
.btn.primary { background: linear-gradient(180deg, #8fd8ff, #3fa9f0 50%, #1d84d6 51%, #3fa0e8); border-color: #0e4f8c; color: #fff; text-shadow: 0 1px 1px #0005; }
.btn.primary .ic { color: #fff; }
.btn.danger { background: linear-gradient(180deg, #f3a59c, #e05a4c 50%, #c42b1c 51%, #d8493a); border-color: #7a1a10; color: #fff; }
input[type=text], input[type=number], input[type=password], input[type=url], input[type=search], select, textarea { background: #ffffffee; color: #000; border: 1px solid #abadb3; border-top-color: #707070; border-radius: 2px; }
input:focus, select:focus, textarea:focus { border-color: #3c7fb1; box-shadow: 0 0 0 1px #5cc8ff; }
input::placeholder, textarea::placeholder { color: #6d7a88; }
select option { background: #fff; color: #000; }
.mbar { background: #0a1e3acc !important; backdrop-filter: blur(14px); }
#banner, #controls, .np, .volrow, #guide, #castpick .box, #subpick .box, #vizpick .box { background: linear-gradient(180deg, #ffffff2e, #ffffff10 30%, #0a254799) !important; border: 1px solid #ffffff66 !important; border-radius: 8px !important; box-shadow: inset 0 1px 0 #ffffff77, 0 12px 36px #000a !important; backdrop-filter: blur(16px); }
.gi.sel { background: linear-gradient(180deg, #ffffff40, #ffffff18 50%, #ffffff0c 51%, #ffffff22) !important; box-shadow: inset 0 0 0 1px #ffffff88; }
""",
    "expedition94": """
body { background: radial-gradient(900px 520px at 18% 8%, #0d2a6b66, transparent 60%), radial-gradient(900px 600px at 88% 96%, #4a145a59, transparent 60%),
  linear-gradient(#4ae0c00c 1px, transparent 1px) 0 0 / 28px 28px, linear-gradient(90deg, #4ae0c00c 1px, transparent 1px) 0 0 / 28px 28px, #020814;
  background-attachment: fixed; }
header.top { background: linear-gradient(180deg, #071633, #020814) !important; border-right: 2px solid #6f93d8; box-shadow: inset -4px 0 0 #050a18, inset -6px 0 0 #3a5296; }
.brand { color: #ffd040; text-shadow: 2px 2px 0 #7a2c08; }
.card, .stat, .health { background: #0a1736; border: 2px solid #6f93d8; border-radius: 3px;
  box-shadow: inset 2px 2px 0 #a9c4f055, inset 0 0 0 3px #050a18, inset 0 0 0 4px #3a5296, 4px 4px 0 #01040c; }
h1 { font-size: 22px; color: #ffd040; text-shadow: 3px 3px 0 #7a2c08; letter-spacing: .04em; }
.card h2 { font-family: var(--font-display); font-size: 13px; color: #4ae0c0; letter-spacing: .06em; text-transform: uppercase; }
nav a { border-radius: 2px; }
nav a.active { background: #4ae0c01f; box-shadow: inset 0 0 0 2px #4ae0c0; color: #eaffff; }
nav a.active::before { display: none; }
nav a.active .ic { color: #4ae0c0; }
.btn { border-radius: 3px; background: linear-gradient(180deg, #2a4a92, #14285c); border: 2px solid #6f93d8; color: #eaf2ff;
  box-shadow: inset 0 2px 0 #a9c4f066, inset 0 -2px 0 #050a18; }
.btn:hover { border-color: #4ae0c0; box-shadow: inset 0 2px 0 #a9c4f066, inset 0 -2px 0 #050a18, 0 0 14px #4ae0c055; }
.btn.primary { background: linear-gradient(180deg, #ffc060, #f08a20 55%, #b85810); border-color: #ffe0a0; color: #1a0800;
  box-shadow: inset 0 2px 0 #fff6, inset 0 -2px 0 #7a2c08, 0 0 16px #f0802055; }
.btn.danger { color: #ff7a9a; }
.progress { background: #050a18; border: 1px solid #3a5296; border-radius: 0; }
.progress > div { border-radius: 0; background: repeating-linear-gradient(90deg, #f0a030 0 12px, #ffd890 12px 13px, #050a18 13px 15px); box-shadow: 0 0 8px #f0a03077; }
input[type=text], input[type=number], input[type=password], input[type=url], input[type=search], select, textarea {
  background: #050a18; border: 2px solid #3a5296; border-radius: 3px; color: #eaf2ff; }
input:focus, select:focus, textarea:focus { border-color: #4ae0c0; box-shadow: 0 0 12px #4ae0c055; outline: none; }
.seg { border-radius: 3px; border: 2px solid #3a5296; background: #050a18; } .seg button.on { background: #4ae0c0; color: #021; border-radius: 1px; }
.badge.live { background: #ff487822; color: #ff7a9a; border-color: #ff487866; }
.chan .acts { background: #050a18; border-top: 2px solid #3a5296; }
#banner, #guide, #controls, .np, .volrow, #castpick .box, #subpick .box, #vizpick .box {
  background: #061230f2 !important; border: 2px solid #6f93d8 !important; border-radius: 4px !important;
  box-shadow: inset 2px 2px 0 #a9c4f044, inset 0 0 0 3px #050a18, inset 0 0 0 4px #3a5296, 0 24px 60px #000c !important; }
#banner .num, .gi .n, #osd { color: #ffd040 !important; text-shadow: 3px 3px 0 #7a2c08; }
#banner .pr .bar div, .np .bar div, #vizprog .track div { background: repeating-linear-gradient(90deg, #f0a030 0 12px, #ffd890 12px 13px, #050a18 13px 15px) !important; border-radius: 0 !important; }
.gi.sel { background: #4ae0c026 !important; box-shadow: inset 0 0 0 2px #4ae0c0; }
#guide header { background: #0a2253 !important; border-bottom: 2px solid #6f93d8; }
#controls button:focus-visible, #controls button:focus { box-shadow: 0 0 0 2px #4ae0c0, 0 0 16px #4ae0c088 !important; }
""",
    "horizon2040": """
body { background:
  radial-gradient(1400px 700px at 85% -15%, #1f6bff55, transparent 62%),
  radial-gradient(1000px 600px at -10% 110%, #00c2ff2e, transparent 60%),
  linear-gradient(112deg, transparent 0 58%, #6fc8ff10 58.4%, #9fdcff26 58.7%, #6fc8ff10 59%, transparent 59.4%),
  linear-gradient(104deg, transparent 0 70%, #6fc8ff0c 70.3%, #c8ecff22 70.5%, #6fc8ff0c 70.7%, transparent 71%),
  linear-gradient(160deg, #040a1c, #071640 55%, #030816) fixed; background-attachment: fixed; }
header.top { background: linear-gradient(180deg, #13306fd9, #071433e6) !important; backdrop-filter: blur(20px) saturate(150%); -webkit-backdrop-filter: blur(20px) saturate(150%);
  border-right: 1px solid #8fd4ff2e; box-shadow: inset -1px 0 0 #ffffff12, 10px 0 50px #1e6bff1f; }
nav a { border-radius: 12px; transition: background var(--fast), box-shadow var(--fast); }
nav a:hover { background: #8fd4ff14; }
nav a.active { background: linear-gradient(90deg, #2f7bff4d, #2f7bff0d); box-shadow: inset 0 0 0 1px #8fd4ff3d, 0 0 24px #2f7bff26; color: #fff; }
nav a.active .ic { color: #3ef08e; filter: drop-shadow(0 0 6px #3ef08e99); }
nav a.active::before { background: #3ef08e; box-shadow: 0 0 12px #3ef08e; }
h1 { letter-spacing: -.02em; background: linear-gradient(92deg, #ffffff 0%, #bfe6ff 55%, #7cc8ff 100%); -webkit-background-clip: text; background-clip: text; color: transparent; }
.card, .stat, .health { background: linear-gradient(180deg, #ffffff14, #ffffff04 40%), #0b1a40a6; border: 1px solid #8fd4ff2b; border-radius: 18px;
  box-shadow: inset 0 1px 0 #ffffff2e, inset 0 0 0 1px #ffffff06, 0 18px 48px #00000080, 0 0 0 1px #2f7bff10; backdrop-filter: blur(16px) saturate(140%); -webkit-backdrop-filter: blur(16px) saturate(140%); }
.card:hover { border-color: #8fd4ff47; }
.chan .acts { background: #ffffff06; border-top-color: #8fd4ff1f; }
.btn { border-radius: 12px; background: linear-gradient(180deg, #ffffff1f, #ffffff08); border: 1px solid #9fdcff3d; color: #eaf5ff;
  box-shadow: inset 0 1px 0 #ffffff33; transition: border-color var(--fast), box-shadow var(--fast), transform var(--fast); }
.btn:hover { border-color: #8fd4ff; box-shadow: inset 0 1px 0 #ffffff47, 0 0 18px #38b6ff4d; }
.btn.primary { background: linear-gradient(180deg, #8dffc0, #3ef08e 45%, #1fcf6c); color: #032112; border-color: #b6ffd5;
  box-shadow: inset 0 1px 0 #ffffffb3, 0 0 22px #3ef08e59, 0 6px 18px #0006; }
.btn.primary:hover { box-shadow: inset 0 1px 0 #ffffffcc, 0 0 30px #3ef08e8c, 0 6px 18px #0006; }
.btn.danger { color: #ff8a73; border-color: #ff5b3d59; }
input[type=text], input[type=number], input[type=password], input[type=url], input[type=search], select, textarea {
  background: #040b24cc; border: 1px solid #8fd4ff33; border-radius: 12px; color: #f2f8ff; box-shadow: inset 0 1px 3px #0008; }
input:focus, select:focus, textarea:focus { outline: none; border-color: #7cc8ff; box-shadow: inset 0 1px 3px #0008, 0 0 0 3px #38b6ff33, 0 0 18px #38b6ff40; }
input[type=range] { accent-color: #3ef08e; }
.seg { background: #040b24b3; border: 1px solid #8fd4ff2b; border-radius: 14px; }
.seg button.on { background: linear-gradient(180deg, #2f7bff, #1a56d6); color: #fff; box-shadow: 0 0 16px #2f7bff66, inset 0 1px 0 #ffffff40; }
.badge { border-color: #8fd4ff40; background: #8fd4ff12; }
.mbar { background: #071433cc !important; backdrop-filter: blur(16px); -webkit-backdrop-filter: blur(16px); border-bottom-color: #8fd4ff2b !important; }
#banner, #controls, .np, .volrow, #guide, #castpick .box, #subpick .box, #vizpick .box {
  background: linear-gradient(180deg, #ffffff1c, #ffffff05 45%), #0a1a46b8 !important; border: 1px solid #8fd4ff47 !important; border-radius: 22px !important;
  box-shadow: inset 0 1px 0 #ffffff40, 0 0 0 1px #2f7bff1a, 0 0 40px #2f7bff33, 0 24px 60px #000a !important;
  backdrop-filter: blur(22px) saturate(150%); -webkit-backdrop-filter: blur(22px) saturate(150%); }
#guide header { background: linear-gradient(180deg, #2f7bff40, #2f7bff0d) !important; border-bottom: 1px solid #8fd4ff2e; }
.gi.sel { background: linear-gradient(90deg, #2f7bff66, #2f7bff1a) !important; box-shadow: inset 0 0 0 1px #8fd4ff66, 0 0 24px #2f7bff40; }
#controls button:focus, #controls button:focus-visible { box-shadow: 0 0 0 2px #3ef08e, 0 0 22px #3ef08e80 !important; }
@media (prefers-reduced-transparency: reduce) { .card, header.top, #banner, #controls, #guide { backdrop-filter: none; -webkit-backdrop-filter: none; } }
""",
    "aero": """
body { background: linear-gradient(180deg, #8fd3ff 0%, #dff3ff 45%, #f4fff0 100%) fixed; }
header.top { background: linear-gradient(180deg, #ffffffcc, #bfe6ffcc) !important; backdrop-filter: blur(10px); border-right: 1px solid #ffffff; box-shadow: 2px 0 12px #1e90ff33; }
.card { background: linear-gradient(180deg, #ffffffee, #f0f9ffcc); border: 1px solid #ffffff; box-shadow: 0 6px 22px #1e90ff26, inset 0 1px 0 #fff; border-radius: 16px; backdrop-filter: blur(8px); }
.btn { background: linear-gradient(180deg, #ffffff, #d6efff 50%, #bfe4ff 51%, #e6f6ff); border-color: #8cc8f0; border-radius: 99px; color: #08324f; }
.btn.primary { background: linear-gradient(180deg, #a6f08a, #4cc33a 50%, #36a826 51%, #7ad85e); border-color: #2e8f22; color: #fff; text-shadow: 0 1px 1px #0005; }
#banner, #controls, .np, .volrow, #guide { background: linear-gradient(180deg, #ffffffee, #d9f0ffdd) !important; border: 1px solid #fff !important; box-shadow: 0 8px 30px #1e90ff44 !important; }
""",
    "phosphor": """
body { text-shadow: 0 0 6px #33ff6688; background-image: repeating-linear-gradient(0deg, #0000 0 2px, #00000066 2px 3px); }
* { border-radius: 0 !important; }
header.top { background: #020a03 !important; border-right: 1px dashed #33ff66; }
.card { border: 1px dashed #1f7a35; }
.btn { background: transparent; border: 1px solid #33ff66; color: #7dff9a; }
.btn.primary { background: #33ff66; color: #021006; text-shadow: none; }
img { filter: grayscale(1) sepia(1) hue-rotate(70deg) saturate(3) brightness(.9); }
""",
    "atomic": """
body { background-image: radial-gradient(circle at 20% 10%, #f2c14e18 0 2px, transparent 3px), radial-gradient(circle at 70% 60%, #e76f5118 0 2px, transparent 3px); background-size: 140px 140px, 90px 90px; }
header.top { background: linear-gradient(180deg, #1f5450, #10302f) !important; border-right: 4px solid #f2c14e; }
.card { border-radius: 28px 6px 28px 6px; border-color: #2e6b66; }
.btn { border-radius: 99px; }
.btn.primary { background: #e76f51; border-color: #e76f51; color: #fbf1dc; }
#banner, .np { border-radius: 40px 8px 40px 8px !important; }
""",
    "streamline": """
body { background: radial-gradient(1200px 600px at 85% -10%, #7c5cf02e, transparent 60%), radial-gradient(900px 500px at -10% 110%, #22d3ee1a, transparent 60%), #0b0b10 fixed; }
header.top { background: #0e0e15cc !important; backdrop-filter: blur(16px); border-right: 1px solid #ffffff12; }
.card, .stat { background: #15151dcc; border-color: #ffffff12; border-radius: 18px; }
.btn { border-radius: 99px; border-color: #ffffff1a; }
.btn.primary { background: linear-gradient(135deg, #c4b5fd, #8b5cf6); border: 0; color: #140b2b; }
nav a { border-radius: 99px; }
nav a.active::before { display: none; }
#banner, #controls, #guide, .np, .volrow, #castpick .box, #subpick .box, #vizpick .box { border-color: #ffffff1a !important; }
""",
    "newsroom": """
header.top { background: linear-gradient(180deg, #13285a, #0a1630 70%) !important; border-right: 0; box-shadow: inset -6px 0 0 #c8102e, inset -9px 0 0 #ffffff; }
h1 { text-transform: uppercase; letter-spacing: .03em; font-size: 30px; border-left: 8px solid #e11d2e; padding-left: 12px; }
h2, .brand { text-transform: uppercase; letter-spacing: .04em; }
.card { border-radius: 4px; border-top: 3px solid #e11d2e; }
.btn { border-radius: 3px; text-transform: uppercase; letter-spacing: .05em; font-size: 13px; }
.stat > .ic { background: #e11d2e !important; color: #fff !important; border-radius: 3px; }
#banner { border-radius: 4px !important; border-left: 10px solid #e11d2e !important; }
#banner .ch .tag, .gi .tag { background: #e11d2e !important; color: #fff !important; }
#guide header { background: linear-gradient(90deg, #c8102e, #13285a 45%) !important; }
""",
    "saturday": """
body { background-image: radial-gradient(#ffffff1f 2px, transparent 2.5px); background-size: 24px 24px; }
header.top { background: #2f86f0 !important; border-right: 4px solid #0b1533; }
h1, h2 { text-shadow: 3px 3px 0 #0b1533; letter-spacing: .02em; }
h1 { font-family: var(--font-display); font-weight: 400; font-size: 34px; }
.card, .stat { border: 3px solid #0b1533; box-shadow: 6px 6px 0 #0b1533; border-radius: 18px; }
.btn { border: 2.5px solid #0b1533; box-shadow: 3px 3px 0 #0b1533; border-radius: 99px; }
.btn:active { transform: translate(2px, 2px); box-shadow: 1px 1px 0 #0b1533; }
.chan:hover { transform: rotate(-.4deg) translateY(-2px); }
#banner, #controls, #guide, .np, .volrow, #castpick .box, #subpick .box, #vizpick .box { border: 3px solid #0b1533 !important; box-shadow: 8px 8px 0 #0b1533 !important; }
""",
    "newsprint": """
body { background-image: radial-gradient(#1c1a1712 .8px, transparent 1px); background-size: 4px 4px; }
header.top { background: #fffaf0 !important; border-right: 0; box-shadow: inset -3px 0 0 #1c1a17, inset -7px 0 0 #fffaf0, inset -8px 0 0 #1c1a17; }
h1 { font-family: var(--font-display); font-size: 34px; border-bottom: 3px double #1c1a17; padding-bottom: 6px; }
h2 { font-family: var(--font-display); }
h3 { color: #c8102e; }
.card, .stat { border: 1px solid #1c1a17; box-shadow: 3px 3px 0 #1c1a17; border-radius: 0; }
.btn { border-radius: 0; border-color: #1c1a17; }
.chan .acts { background: #f4ecdb; }
nav a.active { background: #1c1a17; color: #fffaf0; } nav a.active .ic { color: #fffaf0; } nav a.active::before { display: none; }
#banner, #guide, .np, #castpick .box, #subpick .box, #vizpick .box { border-radius: 0 !important; border: 2px solid #1c1a17 !important; box-shadow: 6px 6px 0 #1c1a17 !important; }
#controls { border: 2px solid #1c1a17 !important; }
""",
    "diner": """
body { background: linear-gradient(180deg, #140d12 0%, #1d0f19 70%, #140d12 100%) fixed; }
header.top { background: linear-gradient(180deg, #2c1222, #140d12 70%) !important; border-right: 2px solid #ff4fa3; box-shadow: 0 0 24px #ff4fa355; }
h1, .brand #station { font-family: var(--font-display); font-weight: 400; color: #ff4fa3; text-shadow: 0 0 6px #ff4fa3, 0 0 18px #ff4fa388; }
h1 { font-size: 34px; }
.card { border-color: #ff4fa340; box-shadow: 0 0 0 1px #3ff2d014, 0 10px 30px #0008; }
.btn.primary { box-shadow: 0 0 14px #ff4fa388; }
nav a.active .ic { filter: drop-shadow(0 0 4px #ff4fa3); }
#banner, #controls, #guide, .np, .volrow { border-color: #ff4fa3 !important; box-shadow: 0 0 26px #ff4fa355 !important; }
#banner .num, .gi .n { text-shadow: 0 0 10px #3ff2d0; }
""",
    "desktop95": """
body { font-size: 14px; }
* { border-radius: 0 !important; }
header.top { background: #c0c0c0 !important; border-right: 0; box-shadow: inset -1px 0 0 #000, inset -2px 0 0 #808080, inset 1px 1px 0 #fff; color: #000; }
.brand { color: #000080; } .sidefoot .ver { color: #000; }
nav a { color: #000; } nav a:hover { background: #d4d0c8; color: #000; } nav a.active { background: #000080; color: #fff; } nav a.active .ic { color: #fff; } nav a.active::before { display: none; }
.card, .stat, .health { background: #c0c0c0; border: 0; box-shadow: inset -1px -1px 0 #000, inset 1px 1px 0 #fff, inset -2px -2px 0 #808080, inset 2px 2px 0 #dfdfdf; }
.card > h2:first-child { margin: -20px -20px 14px; padding: 4px 8px; background: linear-gradient(90deg, #000080, #1084d0); color: #fff; font-size: 14px; }
.btn { background: #c0c0c0; color: #000; border: 0; box-shadow: inset -1px -1px 0 #000, inset 1px 1px 0 #fff, inset -2px -2px 0 #808080, inset 2px 2px 0 #dfdfdf; }
.btn:hover { background: #d4d0c8; }
.btn:active { box-shadow: inset 1px 1px 0 #000, inset -1px -1px 0 #fff, inset 2px 2px 0 #808080; }
.btn.primary { background: #c0c0c0; color: #000; outline: 1px solid #000; outline-offset: -1px; font-weight: 700; }
.btn.danger { color: #c00000; background: #c0c0c0; }
input[type=text], input[type=number], input[type=password], input[type=url], input[type=search], select, textarea { border: 0; box-shadow: inset 1px 1px 0 #808080, inset -1px -1px 0 #fff, inset 2px 2px 0 #000, inset -2px -2px 0 #dfdfdf; }
h1 { color: #fff; text-shadow: 1px 1px 0 #000; }
.pagehead .sub, main > .sub, main > p.sub, .row > .sub { color: #fff; }
.chan .acts { background: #c0c0c0; }
.seg { background: #c0c0c0; box-shadow: inset 1px 1px 0 #808080, inset -1px -1px 0 #fff; border: 0; } .seg button { color: #000; } .seg button.on { background: #fff; color: #000; box-shadow: inset 1px 1px 0 #808080; }
.mbar { background: #c0c0c0 !important; }
#banner, #guide, .np, #castpick .box, #subpick .box, #vizpick .box, #controls { background: #c0c0c0 !important; color: #000 !important; border: 0 !important; box-shadow: inset -1px -1px 0 #000, inset 1px 1px 0 #fff, inset -2px -2px 0 #808080, inset 2px 2px 0 #dfdfdf, 6px 6px 0 #0006 !important; }
#guide header { background: linear-gradient(90deg, #000080, #1084d0) !important; color: #fff !important; }
#guide header span, #guide header .hint { color: #fff !important; }
#guide header button, #guide header button span { color: #000 !important; }
.gi.sel { background: #000080 !important; color: #fff !important; } .gi.sel small, .gi.sel .n, .gi.sel .nx small:first-child { color: #dfe7ff !important; }
.gi.sel .tag { background: #fff !important; color: #000080 !important; }
#controls button:focus, #controls button:focus-visible { transform: none !important; box-shadow: inset 1px 1px 0 #000, inset -1px -1px 0 #fff !important; }
#controls button:focus span, #controls button:focus-visible span { color: #fff !important; }
#controls button span { color: #000 !important; }
""",
    "arcade": """
body { font-size: 19px !important; }
* { border-radius: 0 !important; }
.card, .btn, input, select, textarea { border-width: 3px !important; border-style: solid; box-shadow: 4px 4px 0 #000; }
.btn.primary { background: #f8b800; color: #000; border-color: #000; }
h1, h2, .brand, nav a { font-family: var(--font-display) !important; font-size: 12px !important; line-height: 1.8; }
h1 { font-size: 18px !important; color: #f8b800; }
#banner, #controls, #guide, .np { border: 4px solid #fcfcfc !important; box-shadow: 6px 6px 0 #000 !important; }
""",
}


def css(T, ui_font=None):
    """Theme stylesheet for the admin page, the TV page and the remote."""
    h = T.hex
    ui = ui_font if ui_font and ui_font != "theme" else T.font("ui")
    light = T.light

    def a(hexc, alpha):  # hex + alpha suffix
        return hexc + alpha

    tv_panel = h["panel2"] if not light else "#ffffff"
    v = {
        "--bg": h.get("page", h["bg"]), "--panel": h["panel"], "--panel2": h["panel2"], "--line": h["line"],
        "--text": h["text"], "--muted": h["muted"], "--accent": h["accent"], "--blue": h["accent2"],
        "--on-accent": h["on_accent"], "--red": h["now"], "--input": h["input"],
        "--head-bg": f"linear-gradient(90deg, {h['head1']}, {h.get('page', h['bg'])})",
        "--head1": h["head1"], "--head2": h["head2"],
        "--cell": h["cells"][0], "--cell2": h["cells"][1 % len(h["cells"])], "--cell-text": h["cell_text"],
        "--chan": h["chan"], "--chan-text": h["chan_text"], "--timebar": h["timebar"], "--timebar-text": h["timebar_text"],
        "--font": fontlib.css_family(ui), "--font-display": fontlib.css_family(T.font("display")),
        # TV page / remote
        "--yellow": h["accent"], "--sub": h["muted"], "--tvtext": h["text"],
        "--tvp": tv_panel, "--tvp-a": a(tv_panel, "e6"), "--tvh": h["head1"] if not light else h["panel2"],
        "--tvhi": a(h["accent2"], "4d" if light else "cc"), "--tvbg": a(h["bg"], "f2"),
        "--tvgrad": f"radial-gradient(circle at 50% 0%, {h['head1']}, {h['bg']} 70%)",
        "--tvbanner": f"linear-gradient(180deg, {a(h['head1'], 'ee')}, {a(h['bg'], 'ee')})",
    }
    root = ":root { " + " ".join(f"{k}: {val};" for k, val in v.items()) + f" color-scheme: {'light' if light else 'dark'}; }}"
    brand = h.get("brand")
    art = ""
    if light:      # the station artwork is white: darken it on light themes
        art = ".brandart { filter: brightness(0) saturate(100%) opacity(.85) !important; }"
    elif isinstance(brand, str) and brand.startswith("#"):
        art = f".brandart {{ filter: drop-shadow(0 0 6px {brand}88) !important; }}"
    base = art + """
body { font-family: var(--font) !important; }
h1, h2, .brand #station, #banner .num, .gi .n, #guide header > b, .np .ch, #power h1 { font-family: var(--font-display); }
"""
    extra = EXTRA_CSS.get(T.id, "") if not T.spec.get("custom") else (
        PAGE_STYLE_CSS.get(T.spec.get("page_style"), "") + PAGE_PATTERN_CSS.get(T.spec.get("page_pattern"), ""))
    return "\n".join([fontlib.font_face_css(), root, base, polish_css(T), extra])


def polish_css(T):
    """The finishing layer for the admin page, TV page and remote, by the theme's finish: depth (layered shadows and a
    lit top edge), ambient light in the theme's own colours, glowing accents, hover lift, frosted overlays. "flat"
    (retro) themes get none of it, "matte" ones depth without gloss or glow. A theme's own CSS comes after and wins."""
    if T.finish == "flat":
        return ""
    light = T.light
    rim = "inset 0 1px 0 #ffffff" + ("b3" if light else "17")
    e1 = "0 1px 2px #0000001f, 0 8px 22px -10px #0000004d" if light else "0 1px 2px #00000040, 0 10px 26px -12px #000000b3"
    e2 = "0 2px 6px #00000026, 0 22px 44px -20px #00000066" if light else "0 3px 8px #00000055, 0 28px 56px -22px #000000d9"
    css = f"""
:root {{ --rim: {rim}; --elev1: {e1}; --elev2: {e2}; }}
header.top {{ box-shadow: 12px 0 44px -24px #000{'4' if light else 'c'}; }}
.card, .stat {{ box-shadow: var(--rim), var(--elev1); }}
.chan {{ transition: border-color var(--fast), transform var(--mid) var(--ease), box-shadow var(--mid) var(--ease); }}
.chan:hover {{ transform: translateY(-3px); box-shadow: var(--rim), var(--elev2), 0 0 0 1px color-mix(in srgb, var(--accent) 28%, transparent); }}
.chan .logo {{ box-shadow: var(--rim), 0 6px 14px -8px #000{'5' if light else 'c'}; }}
.modal-wrap {{ backdrop-filter: blur(8px) saturate(120%); -webkit-backdrop-filter: blur(8px) saturate(120%); background: color-mix(in srgb, #000 58%, transparent); }}
.modal-wrap > .card {{ box-shadow: var(--rim), 0 40px 90px -20px #000{'6' if light else 'e'}; }}
.toast {{ backdrop-filter: blur(14px) saturate(140%); -webkit-backdrop-filter: blur(14px) saturate(140%);
  background: color-mix(in srgb, var(--panel2) 86%, transparent); box-shadow: var(--rim), 0 20px 50px -10px #000{'5' if light else 'c'}; }}
h1 {{ font-weight: 800; letter-spacing: -.02em; }}
.progress {{ box-shadow: inset 0 1px 2px #000{'2' if light else '6'}; }}
.seg button.on {{ box-shadow: var(--rim), 0 2px 8px -2px #000{'3' if light else '8'}; }}
@media (prefers-reduced-motion: reduce) {{ .chan:hover {{ transform: none; }} }}
/* TV page & remote */
#banner, #guide, #controls, .np, .volrow, #vol, #castpick .box, #subpick .box, #vizpick .box {{
  box-shadow: var(--rim, inset 0 1px 0 #ffffff17), 0 26px 70px -18px #000d; }}
#banner, #guide, #controls, #vol {{ backdrop-filter: blur(14px) saturate(130%); -webkit-backdrop-filter: blur(14px) saturate(130%); }}
"""
    if T.finish == "matte":
        return css
    # sheen / foil / glass: light, gloss and glow
    acc_glow = "color-mix(in srgb, var(--accent) 55%, transparent)"
    css += f"""
body {{ background-image: radial-gradient(1200px 640px at 88% -12%, color-mix(in srgb, var(--blue) {'10' if light else '20'}%, transparent), transparent 62%),
  radial-gradient(1000px 640px at -8% 112%, color-mix(in srgb, var(--accent) {'6' if light else '10'}%, transparent), transparent 60%); background-attachment: fixed; }}
.card, .stat {{ background-image: linear-gradient(180deg, color-mix(in srgb, #fff {'40' if light else '4'}%, transparent), transparent 140px); }}
.btn {{ background-image: linear-gradient(180deg, color-mix(in srgb, #fff {'55' if light else '7'}%, transparent), transparent); box-shadow: var(--rim); }}
.btn.primary {{ background-image: linear-gradient(180deg, color-mix(in srgb, #fff 24%, transparent), transparent 62%);
  box-shadow: inset 0 1px 0 color-mix(in srgb, #fff 50%, transparent), 0 8px 22px -8px {acc_glow}; }}
.btn.primary:hover {{ box-shadow: inset 0 1px 0 color-mix(in srgb, #fff 55%, transparent), 0 10px 30px -6px color-mix(in srgb, var(--accent) 75%, transparent); }}
.progress > div {{ background-image: linear-gradient(180deg, color-mix(in srgb, #fff 35%, transparent), transparent 70%); box-shadow: 0 0 12px {acc_glow}; }}
nav a.active {{ box-shadow: inset 0 0 0 1px color-mix(in srgb, var(--accent) 22%, transparent); }}
nav a.active::before {{ box-shadow: 0 0 12px var(--accent); }}
.stat > .ic {{ box-shadow: inset 0 0 0 1px color-mix(in srgb, var(--accent) 26%, transparent), 0 0 22px -4px color-mix(in srgb, var(--accent) 40%, transparent); }}
.badge.live {{ box-shadow: 0 0 14px -2px color-mix(in srgb, var(--red) 70%, transparent); }}
input[type=text]:focus, input[type=number]:focus, input[type=password]:focus, input[type=url]:focus, input[type=search]:focus, select:focus, textarea:focus {{
  box-shadow: 0 0 0 3px color-mix(in srgb, var(--accent) 30%, transparent), 0 0 20px -4px color-mix(in srgb, var(--accent) 45%, transparent); }}
.brand .mark {{ filter: drop-shadow(0 0 10px color-mix(in srgb, var(--blue) 55%, transparent)); }}
/* TV page & remote: lit panels, glowing progress, glowing focus */
#banner, #guide header, #controls {{ background-image: linear-gradient(180deg, #ffffff{'55' if light else '12'}, transparent 60%); }}
#banner .bar div, .np .bar div, #vol .bar div {{ background-image: linear-gradient(180deg, #ffffff59, transparent 70%); box-shadow: 0 0 12px color-mix(in srgb, var(--yellow) 60%, transparent); }}
.gi.sel {{ box-shadow: inset 0 0 0 1px color-mix(in srgb, var(--yellow) 45%, transparent), 0 0 26px -6px color-mix(in srgb, var(--tvhi) 90%, transparent); }}
#controls button:focus-visible, .rocker button:focus-visible, .pad button:focus-visible {{ outline: none; box-shadow: 0 0 0 2px var(--yellow), 0 0 22px -2px color-mix(in srgb, var(--yellow) 70%, transparent); }}
#banner .num, .gi .n {{ text-shadow: 0 0 18px color-mix(in srgb, var(--yellow) 45%, transparent); }}
/* the admin Guide page: lit programme blocks, a glossy time bar */
.eguide .prog {{ background-image: linear-gradient(180deg, #ffffff{'66' if light else '1f'}, transparent 55%, #00000014); box-shadow: inset 0 1px 0 #ffffff{'99' if light else '24'}; }}
.eguide .hdr {{ background-image: linear-gradient(180deg, #ffffff2e, transparent 60%, #0000001f); }}
.eguide {{ box-shadow: var(--rim), var(--elev1); }}
"""
    if T.finish == "foil":       # metallic accents
        css += """
.stat > .ic { box-shadow: inset 0 0 0 1px color-mix(in srgb, var(--accent) 60%, transparent), 0 0 22px -4px color-mix(in srgb, var(--accent) 40%, transparent); }
.btn.primary, nav a.active::before { background-image: linear-gradient(180deg, color-mix(in srgb, var(--accent) 55%, #fff), var(--accent) 55%, color-mix(in srgb, var(--accent) 70%, #000)); }
h1 { background: linear-gradient(180deg, color-mix(in srgb, var(--accent) 45%, #fff), var(--accent) 60%, color-mix(in srgb, var(--accent) 70%, #000)); -webkit-background-clip: text; background-clip: text; color: transparent; }
"""
    return css


# page looks for custom themes, written only with the theme's own colours (CSS variables)
PAGE_STYLE_CSS = {
    "soft": "",
    "square": "* { border-radius: 0 !important; }\n",
    "chunky": """
.card { border: 2.5px solid var(--text); box-shadow: 6px 6px 0 var(--text); }
.btn { border: 2px solid var(--text); box-shadow: 3px 3px 0 var(--text); border-radius: 99px; }
#banner, #controls, #guide, .np, .volrow, #castpick .box { border: 2.5px solid var(--tvtext) !important; box-shadow: 6px 6px 0 var(--tvtext) !important; }
""",
    "glow": """
.card { border-color: color-mix(in srgb, var(--accent) 45%, transparent); box-shadow: 0 0 22px color-mix(in srgb, var(--accent) 18%, transparent); }
.btn.primary { box-shadow: 0 0 16px color-mix(in srgb, var(--accent) 60%, transparent); }
h1, h2, .brand { text-shadow: 0 0 12px color-mix(in srgb, var(--accent) 60%, transparent); }
#banner, #controls, #guide, .np, .volrow { border-color: var(--accent) !important; box-shadow: 0 0 26px color-mix(in srgb, var(--accent) 35%, transparent) !important; }
""",
    "glass": """
.card { background: color-mix(in srgb, var(--panel) 70%, transparent); backdrop-filter: blur(10px); border-color: color-mix(in srgb, var(--text) 18%, transparent); box-shadow: 0 8px 30px #0003; }
header.top { backdrop-filter: blur(10px); }
#banner, #controls, .np, .volrow { backdrop-filter: blur(12px); }
""",
}
PAGE_PATTERN_CSS = {
    "none": "",
    "grid": "body { background-image: linear-gradient(color-mix(in srgb, var(--accent) 6%, transparent) 1px, transparent 1px), linear-gradient(90deg, color-mix(in srgb, var(--accent) 6%, transparent) 1px, transparent 1px); background-size: 32px 32px; }\n",
    "dots": "body { background-image: radial-gradient(color-mix(in srgb, var(--text) 14%, transparent) 1.5px, transparent 1.5px); background-size: 22px 22px; }\n",
    "scanlines": "body { background-image: repeating-linear-gradient(0deg, #0000 0 2px, #00000040 2px 3px); }\n",
    "stripes": "body { background-image: repeating-linear-gradient(135deg, color-mix(in srgb, var(--accent) 5%, transparent) 0 14px, transparent 14px 28px); }\n",
}
