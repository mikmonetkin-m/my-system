#!/usr/bin/env python3
"""5-axis shuffled prompt generator for faceless Reels backgrounds in Nano Banana (9:16)."""
import argparse
import json
import random

LOCATIONS = [
    ("kitchen_evening", "a quiet home kitchen in the evening with dark wooden cabinets and a matte ceramic kettle"),
    ("desk_lamp", "a calm wooden home desk beside a dark shadowed window with a small warm brass desk lamp"),
    ("fireplace_chair", "a cozy dimly lit living room corner with a fabric armchair near a glowing low fireplace"),
    ("rainy_cafe", "a small intimate neighborhood cafe interior during evening rain with wet glass windows outside"),
    ("evening_street", "a quiet narrow evening street with warm dimmed shopfronts and soft distant streetlamps"),
    ("car_dusk", "the interior of a parked car at blue-hour dusk looking out at soft muted city lights through the windshield"),
    ("book_corner", "a quiet home reading nook with dark oak shelves, muted cloth-bound books, and a knitted throw"),
    ("balcony_sunset", "a calm shaded apartment balcony overlooking distant muted rooftops just after sunset"),
    ("predawn_morning", "a still dimly lit apartment room in deep blue-hour predawn before sunrise"),
    ("studio_table", "a minimalist dark walnut wooden table in a quiet home studio with textured matte plaster walls"),
]

ACTIONS = [
    ("brewing", "slowly pouring hot water to brew tea or coffee in a dark matte ceramic mug"),
    ("writing", "calmly writing short notes with a dark pen in a muted cloth-covered notebook"),
    ("laptop", "typing quietly on a dark open laptop with a blurred unreadable dimly glowing screen"),
    ("holding_mug", "holding a warm dark stoneware mug gently with both hands"),
    ("walking_away", "walking slowly away from the camera down the calm corridor or sidewalk"),
    ("reading", "holding and reading a dimly lit paperback book with slightly shadowed pages"),
    ("watching_rain", "standing or sitting quietly looking out at gentle evening rain streaks on dark glass"),
]

ANGLES = [
    ("from_behind", "shot directly from behind, back of the head and shoulders only"),
    ("over_shoulder", "over-the-shoulder candid perspective from behind the right shoulder"),
    ("rear_three_quarter", "rear three-quarter side-back angle with face completely turned away"),
    ("hands_table_closeup", "intimate close-up of hands and shoulders over the dark wooden surface"),
]

OUTFITS = [
    ("dark_knit", "wearing a textured dark charcoal knit sweater"),
    ("graphite", "wearing a soft matte graphite wool pullover"),
    ("olive", "wearing a muted deep olive cotton sweatshirt"),
    ("chocolate", "wearing a warm dark chocolate brown knit cardigan"),
    ("navy", "wearing a deep navy textured long-sleeve sweater"),
    ("shadowed_beige", "wearing a muted oatmeal-beige knit sweater resting softly in deep shadow"),
]

LIGHTING = [
    ("desk_lamp_glow", "lit by a single low warm tungsten desk lamp casting soft falloff"),
    ("fireplace_embers", "lit by gentle low warm amber fireplace embers from the side"),
    ("rain_lanterns", "lit by soft diffused blue dusk light and muted warm streetlamp reflections through wet glass"),
    ("warm_shopfronts", "lit by subtle warm amber glow from quiet evening shopfronts in the distance"),
    ("cloudy_dusk", "lit by overcast blue-hour twilight with deep calm ambient shadows"),
]

MANDATORY_STYLE = (
    "Vertical 9:16 candid 35mm film photography, natural subtle grain, candid editorial look, "
    "quiet comfort aesthetic, natural wood and matte ceramic textures, tidy uncluttered composition."
)
MANDATORY_LIGHT = (
    "slightly underexposed, deep calm shadows, dark moody midtones, uncluttered center area, "
    "soft shallow depth of field, no bright white highlights or glare in the center."
)
MANDATORY_SAFE = (
    "main subject placed in centered lower-third, generous framing margins, "
    "no objects or hands cut off near frame edges. "
    "No face visible, no text, no logos, no watermark, realistic hands."
)


def compat_action(loc_key: str, act_key: str) -> bool:
    if loc_key == "evening_street" and act_key in {"brewing", "writing", "laptop", "reading"}:
        return False
    if loc_key == "car_dusk" and act_key in {"brewing", "walking_away"}:
        return False
    if act_key == "walking_away" and loc_key not in {"evening_street", "balcony_sunset", "kitchen_evening", "studio_table", "predawn_morning"}:
        return False
    return True


def build_prompts(count: int, seed: int | None = None) -> list[dict]:
    rng = random.Random(seed)
    locs = list(LOCATIONS)
    rng.shuffle(locs)
    out = []
    used_actions: dict[str, int] = {}
    used_angles: dict[str, int] = {}
    used_outfits: dict[str, int] = {}
    used_lights: dict[str, int] = {}

    for i in range(count):
        loc_key, loc_desc = locs[i % len(locs)]

        # Pick least-used compatible action
        valid_acts = [a for a in ACTIONS if compat_action(loc_key, a[0])]
        rng.shuffle(valid_acts)
        valid_acts.sort(key=lambda a: used_actions.get(a[0], 0))
        act_key, act_desc = valid_acts[0]
        used_actions[act_key] = used_actions.get(act_key, 0) + 1

        # Pick least-used angle (avoid walking_away + hands_table_closeup)
        valid_angs = [g for g in ANGLES if not (act_key == "walking_away" and g[0] == "hands_table_closeup")]
        rng.shuffle(valid_angs)
        valid_angs.sort(key=lambda g: used_angles.get(g[0], 0))
        ang_key, ang_desc = valid_angs[0]
        used_angles[ang_key] = used_angles.get(ang_key, 0) + 1

        # Pick least-used outfit
        o_list = list(OUTFITS)
        rng.shuffle(o_list)
        o_list.sort(key=lambda o: used_outfits.get(o[0], 0))
        out_key, out_desc = o_list[0]
        used_outfits[out_key] = used_outfits.get(out_key, 0) + 1

        # Pick least-used lighting
        l_list = list(LIGHTING)
        rng.shuffle(l_list)
        l_list.sort(key=lambda l: used_lights.get(l[0], 0))
        lit_key, lit_desc = l_list[0]
        used_lights[lit_key] = used_lights.get(lit_key, 0) + 1

        prompt = (
            f"{MANDATORY_STYLE} "
            f"Scene: an adult person {out_desc} in {loc_desc}, {act_desc}. "
            f"Framing: {ang_desc}. "
            f"Lighting: {lit_desc}; {MANDATORY_LIGHT} "
            f"{MANDATORY_SAFE}"
        )
        out.append({
            "id": i + 1,
            "location": loc_key,
            "action": act_key,
            "angle": ang_key,
            "outfit": out_key,
            "lighting": lit_key,
            "prompt": prompt,
        })
    return out


def main():
    ap = argparse.ArgumentParser(description="Generate diverse Nano Banana prompts for Reels backgrounds")
    ap.add_argument("--count", type=int, default=10)
    ap.add_argument("--seed", type=int, default=None)
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    items = build_prompts(args.count, args.seed)
    if args.json:
        print(json.dumps(items, ensure_ascii=False, indent=2))
    else:
        for it in items:
            print(f"### {it['id']:02d} [{it['location']} | {it['action']} | {it['angle']} | {it['outfit']} | {it['lighting']}]")
            print(it["prompt"])
            print()


if __name__ == "__main__":
    main()
