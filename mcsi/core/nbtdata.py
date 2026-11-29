"""Names the game does not report: NBT tags, item components, selector options and other fixed word lists.

The command tree and the id lists come from the game itself (mcdata). NBT is free-form there, so the common
tags are listed here by hand, with the spelling each version uses (many were renamed in 1.20.2 - 1.21.5).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional, Union


@dataclass
class E:
    """One NBT key: example values, and what is inside when the value is a compound or a list."""
    values: tuple = ()
    child: Union[dict, str, None] = None        # dict of keys, or "@keys:<registry>" (ids are the keys)
    many: bool = False                          # the value is a list (of `child` compounds or of `values`)


BOOL = ("1b", "0b")
TF = ("true", "false")
COLORS = ("black", "dark_blue", "dark_green", "dark_aqua", "dark_red", "dark_purple", "gold", "gray", "dark_gray",
          "blue", "green", "aqua", "red", "light_purple", "yellow", "white")
GAMEMODES = ("survival", "creative", "adventure", "spectator")


def _q(words) -> tuple:
    return tuple(f'"{w}"' for w in words)


def text_schema(v) -> dict:
    """A text component (tellraw, title, custom names)."""
    snake = v.at_least(1, 21, 5)
    click = {"action": E(_q(("run_command", "suggest_command", "open_url", "copy_to_clipboard", "change_page"))),
             ("command" if snake else "value"): E(('""',)), "url": E(('"https://"',))}
    hover = {"action": E(_q(("show_text", "show_item", "show_entity"))),
             ("value" if snake else "contents"): E(('""',)), "id": E(("@id:item",))}
    return {
        "text": E(('""',)), "color": E(_q(COLORS) + ('"#ff5555"',)), "bold": E(TF), "italic": E(TF),
        "underlined": E(TF), "strikethrough": E(TF), "obfuscated": E(TF), "extra": E(child="@text", many=True),
        "translate": E(('""',)), "with": E(many=True), "selector": E(('"@a"', '"@p"', '"@s"')),
        "score": E(child={"name": E(('"@s"', '"*"')), "objective": E(('""',))}), "keybind": E(('"key.jump"',)),
        "nbt": E(('""',)), "entity": E(('"@s"',)), "insertion": E(('""',)), "font": E(('"minecraft:default"',)),
        "shadow_color": E(("0",)),
        ("click_event" if snake else "clickEvent"): E(child=click),
        ("hover_event" if snake else "hoverEvent"): E(child=hover),
    }


def name_values(v) -> tuple:
    """How a custom name is written: plain SNBT text from 1.21.5, JSON inside a string before."""
    if v.at_least(1, 21, 5):
        return ('"Name"', '{text:"Name",color:"gold"}')
    return ("'\"Name\"'", "'{\"text\":\"Name\",\"color\":\"gold\"}'")


def stack_schema(v) -> dict:
    """An item inside NBT ({id:..,count:..})."""
    if v.at_least(1, 20, 5):
        return {"id": E(("@id:item",)), "count": E(("1", "64")), "components": E(child=component_keys(v))}
    return {"id": E(("@id:item",)), "Count": E(("1b", "64b")), "tag": E(child=item_tag(v)), "Slot": E(("0b",))}


def item_tag(v) -> dict:
    """The {…} after an item id before 1.20.5."""
    attr = "generic.attack_damage"
    return {
        "display": E(child={"Name": E(name_values(v)), "Lore": E(name_values(v)[:1], many=True),
                            "color": E(("16711680",))}),
        "Enchantments": E(child={"id": E(("@id:enchantment",)), "lvl": E(("1s", "5s", "10s", "255s"))}, many=True),
        "StoredEnchantments": E(child={"id": E(("@id:enchantment",)), "lvl": E(("1s", "5s"))}, many=True),
        "Unbreakable": E(BOOL), "Damage": E(("0",)), "CustomModelData": E(("1",)), "HideFlags": E(("127", "1")),
        "RepairCost": E(("0",)),
        "AttributeModifiers": E(child={"AttributeName": E((f'"{attr}"', "@id:attribute")), "Name": E(('"mod"',)),
                                       "Amount": E(("10d", "1d")), "Operation": E(("0", "1", "2")),
                                       "UUID": E(("[I;1,2,3,4]",)),
                                       "Slot": E(_q(("mainhand", "offhand", "head", "chest", "legs", "feet")))},
                              many=True),
        "CanDestroy": E(("@id:block",), many=True), "CanPlaceOn": E(("@id:block",), many=True),
        "Potion": E(("@id:potion",)),
        "CustomPotionEffects": E(child=effect_schema(v), many=True), "CustomPotionColor": E(("16711680",)),
        "SkullOwner": E(('"Steve"',)), "BlockEntityTag": E(child=block_schema(v)),
        "EntityTag": E(child={"id": E(("@id:entity_type",))}),
        "Fireworks": E(child={"Flight": E(("1b", "2b", "3b")),
                              "Explosions": E(child={"Type": E(("0b", "1b", "2b", "3b", "4b")),
                                                     "Colors": E(("[I;16711680]",)), "FadeColors": E(("[I;255]",)),
                                                     "Flicker": E(BOOL), "Trail": E(BOOL)}, many=True)}),
        "pages": E(("'\"page\"'",), many=True), "title": E(('"Title"',)), "author": E(('"Steve"',)),
        "Trim": E(child={"material": E(("@id:trim_material",)), "pattern": E(("@id:trim_pattern",))}),
    }


def component_values(v) -> dict:
    """Item components (1.20.5+): what to write after `name=`."""
    new = v.at_least(1, 21, 5)
    ench = E(child="@keys:enchantment") if new else E(child={"levels": E(child="@keys:enchantment"),
                                                             "show_in_tooltip": E(TF)})
    name = E(name_values(v), child=text_schema(v))
    mod = {"type": E(("@id:attribute",)), "id": E(('"mod"',)), "amount": E(("10", "1")),
           "operation": E(_q(("add_value", "add_multiplied_base", "add_multiplied_total"))),
           "slot": E(_q(("any", "mainhand", "offhand", "hand", "head", "chest", "legs", "feet", "armor", "body")))}
    return {
        "custom_name": name, "item_name": name, "lore": E(name_values(v)[:1], child=text_schema(v), many=True),
        "enchantments": ench, "stored_enchantments": ench, "unbreakable": E(("{}",)), "damage": E(("0",)),
        "max_damage": E(("1000",)), "max_stack_size": E(("64", "99", "1")),
        "rarity": E(("common", "uncommon", "rare", "epic")), "enchantment_glint_override": E(TF),
        "custom_model_data": E(("{floats:[1]}",) if v.at_least(1, 21, 4) else ("1",)),
        "item_model": E(("@id:item",)), "repair_cost": E(("0",)), "hide_tooltip": E(("{}",)),
        "fire_resistant": E(("{}",)), "glider": E(("{}",)), "enchantable": E(("{value:15}",)),
        "food": E(("{nutrition:4,saturation:2.4}",),
                  child={"nutrition": E(("4",)), "saturation": E(("2.4",)), "can_always_eat": E(TF)}),
        "consumable": E(("{}",), child={"consume_seconds": E(("1.6",)), "animation": E(_q(("eat", "drink", "none"))),
                                        "has_consume_particles": E(TF)}),
        "attribute_modifiers": E(child=mod if new else {"modifiers": E(child=mod, many=True)}, many=new),
        "potion_contents": E(child={"potion": E(("@id:potion",)), "custom_color": E(("16711680",)),
                                    "custom_effects": E(child=effect_schema(v), many=True)}),
        "dyed_color": E(("16711680",)), "profile": E(('"Steve"',), child={"name": E(('"Steve"',))}),
        "custom_data": E(("{}",)), "entity_data": E(child={"id": E(("@id:entity_type",))}),
        "block_entity_data": E(child=block_schema(v)),
        "container": E(child={"slot": E(("0",)), "item": E(child="@stack")}, many=True),
        "bundle_contents": E(child="@stack", many=True), "charged_projectiles": E(child="@stack", many=True),
        "fireworks": E(child={"flight_duration": E(("1", "2", "3")),
                              "explosions": E(child={"shape": E(_q(("small_ball", "large_ball", "star", "creeper",
                                                                    "burst"))),
                                                     "colors": E(("[I;16711680]",)), "has_trail": E(TF),
                                                     "has_twinkle": E(TF)}, many=True)}),
        "trim": E(child={"material": E(("@id:trim_material",)), "pattern": E(("@id:trim_pattern",))}),
        "can_break": E(child={"blocks": E(("@id:block",))}), "can_place_on": E(child={"blocks": E(("@id:block",))}),
        "instrument": E(("@id:instrument",)), "jukebox_playable": E(("@id:jukebox_song",)),
        "tool": E(child={"default_mining_speed": E(("1.0",)), "damage_per_block": E(("1",)),
                         "rules": E(child={"blocks": E(("@id:block",)), "speed": E(("10.0",)),
                                           "correct_for_drops": E(TF)}, many=True)}),
        "equippable": E(child={"slot": E(_q(("head", "chest", "legs", "feet", "body", "mainhand", "offhand"))),
                               "asset_id": E(("@id:equipment",)), "dispensable": E(TF), "swappable": E(TF)}),
        "use_cooldown": E(child={"seconds": E(("1.0",)), "cooldown_group": E(('""',))}),
        "death_protection": E(("{}",)), "tooltip_style": E(('""',)), "ominous_bottle_amplifier": E(("0", "4")),
        "written_book_content": E(child={"title": E(('"Title"',)), "author": E(('"Steve"',)),
                                         "pages": E(name_values(v)[:1], many=True)}),
        "map_color": E(("16711680",)), "base_color": E(_q(("white", "red", "blue", "black"))),
        "note_block_sound": E(("@id:sound_event",)), "lock": E(('""',)),
    }


def component_keys(v) -> dict:
    """Components written as NBT keys ({components:{…}})."""
    return {"minecraft:" + k: e for k, e in component_values(v).items()}


def effect_schema(v) -> dict:
    if v.at_least(1, 20, 2):
        return {"id": E(("@id:mob_effect",)), "amplifier": E(("0b", "1b", "4b")), "duration": E(("200", "-1")),
                "show_particles": E(BOOL), "show_icon": E(BOOL), "ambient": E(BOOL)}
    return {"Id": E(("1", "5", "10")), "Amplifier": E(("0b", "1b", "4b")), "Duration": E(("200", "1000000")),
            "ShowParticles": E(BOOL), "ShowIcon": E(BOOL), "Ambient": E(BOOL)}


def block_schema(v) -> dict:
    """Block entities: chests, signs, spawners, command blocks, ..."""
    sign = {"messages": E(name_values(v)[:1], many=True), "color": E(_q(("black", "white", "red"))),
            "has_glowing_text": E(BOOL)}
    return {
        "CustomName": E(name_values(v)), ("lock" if v.at_least(1, 21, 2) else "Lock"): E(('""',)),
        "Items": E(child="@slot", many=True), "LootTable": E(("@id:loot_table",)), "LootTableSeed": E(("0L",)),
        "Command": E(('""',)), "auto": E(BOOL), "powered": E(BOOL), "TrackOutput": E(BOOL),
        "SpawnData": E(child={"entity": E(child={"id": E(("@id:entity_type",))})}), "Delay": E(("20s",)),
        "MinSpawnDelay": E(("200s",)), "MaxSpawnDelay": E(("800s",)), "SpawnCount": E(("4s",)),
        "MaxNearbyEntities": E(("6s",)), "RequiredPlayerRange": E(("16s",)), "SpawnRange": E(("4s",)),
        "front_text": E(child=sign), "back_text": E(child=sign), "is_waxed": E(BOOL),
        "BurnTime": E(("0s",)), "CookTime": E(("0s",)), "TransferCooldown": E(("0",)),
        "primary_effect": E(("@id:mob_effect",)), "secondary_effect": E(("@id:mob_effect",)),
        "note_block_sound": E(("@id:sound_event",)), "RecordItem": E(child="@stack"),
    }


COMMON = ("CustomName", "CustomNameVisible", "Glowing", "Invulnerable", "NoGravity", "Silent", "Tags", "Passengers",
          "Motion", "Rotation", "Fire", "HasVisualFire", "Air", "TicksFrozen", "PortalCooldown", "UUID")
LIVING = ("Health", "NoAI", "PersistenceRequired", "CanPickUpLoot", "LeftHanded", "AbsorptionAmount",
          "DeathLootTable", "Team", "IsBaby", "Age")
BY_TYPE = {
    "armor_stand": ("Invisible", "Marker", "Small", "ShowArms", "NoBasePlate", "Pose", "DisabledSlots"),
    "item": ("Item", "PickupDelay", "Age", "Owner", "Thrower"),
    "falling_block": ("BlockState", "Time", "DropItem", "HurtEntities", "FallHurtAmount", "TileEntityData"),
    "tnt": ("fuse", "Fuse", "block_state", "explosion_power"),
    "creeper": ("powered", "ExplosionRadius", "Fuse", "ignited"),
    "slime": ("Size",), "magma_cube": ("Size",), "phantom": ("size", "Size"),
    "villager": ("VillagerData", "Offers", "Xp", "Willing"), "zombie_villager": ("VillagerData", "ConversionTime"),
    "sheep": ("Color", "Sheared"), "wolf": ("Owner", "Sitting", "CollarColor", "AngerTime", "variant"),
    "cat": ("Owner", "Sitting", "CollarColor", "variant"), "horse": ("Tame", "Owner", "Variant", "Temper"),
    "area_effect_cloud": ("Radius", "Duration", "Age", "WaitTime", "potion_contents", "Particle"),
    "firework_rocket": ("LifeTime", "FireworksItem", "ShotAtAngle"), "fireball": ("ExplosionPower",),
    "experience_orb": ("Value", "Count", "Age"), "item_frame": ("Item", "ItemRotation", "Fixed", "Invisible"),
    "glow_item_frame": ("Item", "ItemRotation", "Fixed", "Invisible"),
    "block_display": ("block_state", "transformation", "billboard", "brightness", "shadow_radius", "glow_color_override",
                      "interpolation_duration", "view_range", "width", "height"),
    "item_display": ("item", "item_display", "transformation", "billboard", "brightness", "shadow_radius",
                     "glow_color_override", "interpolation_duration", "view_range"),
    "text_display": ("text", "background", "line_width", "see_through", "shadow", "alignment", "text_opacity",
                     "transformation", "billboard", "brightness", "view_range"),
    "interaction": ("width", "height", "response"), "marker": ("data",),
    "zombie": ("IsBaby", "CanBreakDoors"), "piglin": ("IsImmuneToZombification", "IsBaby"),
    "enderman": ("carriedBlockState",), "shulker": ("Color", "AttachFace", "Peek"),
    "tropical_fish": ("Variant",), "axolotl": ("Variant",), "fox": ("Type", "Sitting", "Sleeping"),
    "bee": ("HasNectar", "HasStung", "AngerTime"), "end_crystal": ("ShowBottom", "BeamTarget"),
    "minecart": ("CustomDisplayTile", "DisplayState", "DisplayOffset"), "command_block_minecart": ("Command",),
    "spawner_minecart": ("SpawnData", "Delay"), "tnt_minecart": ("TNTFuse", "fuse"),
    "arrow": ("damage", "pickup", "crit", "PierceLevel", "life", "item"), "trident": ("item", "DealtDamage"),
    "allay": ("DuplicationCooldown", "CanDuplicate"), "warden": ("anger",), "boat": ("Type",),
}
NOT_LIVING = {"armor_stand", "item", "falling_block", "tnt", "area_effect_cloud", "firework_rocket", "fireball",
              "experience_orb", "item_frame", "glow_item_frame", "block_display", "item_display", "text_display",
              "interaction", "marker", "end_crystal", "minecart", "command_block_minecart", "spawner_minecart",
              "tnt_minecart", "arrow", "trident", "boat", "lightning_bolt", "snowball", "egg", "ender_pearl"}


def entity_schema(v, kind: str = "") -> dict:
    """Entity NBT for /summon and /data. Known keys of that entity type come first."""
    stack = "@stack"
    vec3 = ("[0.0d,0.0d,0.0d]",)
    block_state = {"Name": E(("@id:block",)), "Properties": E(("{}",))}
    full = {
        "CustomName": E(name_values(v), child=text_schema(v) if v.at_least(1, 21, 5) else None),
        "CustomNameVisible": E(BOOL), "Glowing": E(BOOL), "Invulnerable": E(BOOL), "NoGravity": E(BOOL),
        "Silent": E(BOOL), "Tags": E(('"tag"',), many=True),
        "Passengers": E(child="@entity", many=True), "Motion": E(vec3), "Rotation": E(("[0f,0f]",)),
        "Fire": E(("-1s", "200s")), "HasVisualFire": E(BOOL), "Air": E(("300s",)), "TicksFrozen": E(("0",)),
        "PortalCooldown": E(("0",)), "UUID": E(("[I;1,2,3,4]",)),
        "Health": E(("20f", "100f", "1024f")), "NoAI": E(BOOL), "PersistenceRequired": E(BOOL),
        "CanPickUpLoot": E(BOOL), "LeftHanded": E(BOOL), "AbsorptionAmount": E(("4f",)),
        "DeathLootTable": E(("@id:loot_table", '"minecraft:empty"')), "Team": E(('""',)),
        "IsBaby": E(BOOL), "Age": E(("-24000", "0", "-32768")),
        "Invisible": E(BOOL), "Marker": E(BOOL), "Small": E(BOOL), "ShowArms": E(BOOL), "NoBasePlate": E(BOOL),
        "Pose": E(child={k: E(("[0f,0f,0f]",)) for k in ("Head", "Body", "LeftArm", "RightArm", "LeftLeg",
                                                         "RightLeg")}),
        "DisabledSlots": E(("4144959",)), "Item": E(child=stack), "item": E(child=stack),
        "PickupDelay": E(("0s", "32767s")), "Owner": E(("[I;1,2,3,4]",)), "Thrower": E(("[I;1,2,3,4]",)),
        "BlockState": E(child=block_state), "block_state": E(child=block_state),
        "carriedBlockState": E(child=block_state), "DisplayState": E(child=block_state),
        "Time": E(("1",)), "DropItem": E(BOOL), "HurtEntities": E(BOOL), "FallHurtAmount": E(("2f",)),
        "TileEntityData": E(child=block_schema(v)), "fuse": E(("80s", "0s")), "Fuse": E(("80s", "0s")),
        "explosion_power": E(("4f",)), "powered": E(BOOL), "ExplosionRadius": E(("3b", "10b", "127b")),
        "ignited": E(BOOL), "Size": E(("0", "1", "3", "10")), "size": E(("0", "5")),
        "VillagerData": E(child={"profession": E(("@id:villager_profession",)), "level": E(("1", "5")),
                                 "type": E(("@id:villager_type",))}),
        "Offers": E(child={"Recipes": E(child={"buy": E(child=stack), "buyB": E(child=stack),
                                               "sell": E(child=stack), "maxUses": E(("9999999",)),
                                               "rewardExp": E(BOOL), "xp": E(("1",))}, many=True)}),
        "Xp": E(("0",)), "Willing": E(BOOL), "ConversionTime": E(("-1",)), "Color": E(("0b", "14b")),
        "Sheared": E(BOOL), "Sitting": E(BOOL), "Sleeping": E(BOOL), "CollarColor": E(("14b",)),
        "AngerTime": E(("0",)), "variant": E(('""',)), "Variant": E(("0",)), "Type": E(('""',)),
        "Tame": E(BOOL), "Temper": E(("100",)), "Radius": E(("3f",)), "Duration": E(("600",)),
        "WaitTime": E(("0",)), "potion_contents": E(child={"potion": E(("@id:potion",))}),
        "Particle": E(('""',)), "LifeTime": E(("20",)), "FireworksItem": E(child=stack), "ShotAtAngle": E(BOOL),
        "ExplosionPower": E(("1b", "10b")), "Value": E(("1s", "1000s")), "Count": E(("1",)),
        "ItemRotation": E(("0b",)), "Fixed": E(BOOL),
        "transformation": E(child={"translation": E(("[0f,0f,0f]",)), "scale": E(("[1f,1f,1f]",)),
                                   "left_rotation": E(("[0f,0f,0f,1f]",)), "right_rotation": E(("[0f,0f,0f,1f]",))}),
        "billboard": E(_q(("fixed", "vertical", "horizontal", "center"))),
        "brightness": E(child={"sky": E(("15",)), "block": E(("15",))}), "shadow_radius": E(("0f",)),
        "glow_color_override": E(("16711680",)), "interpolation_duration": E(("0",)), "view_range": E(("1f",)),
        "width": E(("1f",)), "height": E(("1f",)), "response": E(BOOL),
        "item_display": E(_q(("none", "head", "gui", "ground", "fixed", "thirdperson_righthand"))),
        "text": E(name_values(v), child=text_schema(v) if v.at_least(1, 21, 5) else None),
        "background": E(("0",)), "line_width": E(("200",)), "see_through": E(BOOL), "shadow": E(BOOL),
        "alignment": E(_q(("center", "left", "right"))), "text_opacity": E(("-1b",)), "data": E(("{}",)),
        "CanBreakDoors": E(BOOL), "IsImmuneToZombification": E(BOOL), "AttachFace": E(("0b",)), "Peek": E(("0b",)),
        "HasNectar": E(BOOL), "HasStung": E(BOOL), "ShowBottom": E(BOOL),
        "BeamTarget": E(("[I;0,64,0]",) if v.at_least(1, 20, 5) else ("{X:0,Y:64,Z:0}",)),
        "CustomDisplayTile": E(BOOL), "DisplayOffset": E(("6",)), "Command": E(('""',)),
        "SpawnData": E(child={"entity": E(child="@entity")}), "Delay": E(("20s",)), "TNTFuse": E(("80",)),
        "damage": E(("2d",)), "pickup": E(("0b", "1b", "2b")), "crit": E(BOOL), "PierceLevel": E(("0b",)),
        "life": E(("0s",)), "DealtDamage": E(BOOL), "DuplicationCooldown": E(("0L",)), "CanDuplicate": E(BOOL),
        "anger": E(("{}",)),
    }
    names = list(BY_TYPE.get(kind, ())) + list(COMMON)
    living = kind not in NOT_LIVING
    out = {}
    if living:
        names += list(LIVING)
    for n in names:
        if n in full and n not in out:
            out[n] = full[n]
    if living:
        out.update(living_schema(v))
    if not kind:                                          # type unknown: offer everything else after the basics
        for n, e in full.items():
            out.setdefault(n, e)
    out["id"] = E(("@id:entity_type",))
    return out


def living_schema(v) -> dict:
    """Attributes, effects and equipment of mobs: all renamed between 1.20.2 and 1.21.5."""
    stack = "@stack"
    out = {}
    if v.at_least(1, 21):
        out["attributes"] = E(child={"id": E(("@id:attribute",)), "base": E(("20d", "1d", "0.5d"))}, many=True)
    else:
        out["Attributes"] = E(child={"Name": E(("@id:attribute",)), "Base": E(("20d", "1d", "0.5d"))}, many=True)
    out["active_effects" if v.at_least(1, 20, 2) else "ActiveEffects"] = E(child=effect_schema(v), many=True)
    if v.at_least(1, 21, 5):
        slots = ("head", "chest", "legs", "feet", "mainhand", "offhand", "body", "saddle")
        out["equipment"] = E(child={s: E(child=stack) for s in slots})
        out["drop_chances"] = E(child={s: E(("0f", "1f", "2f")) for s in slots})
    else:
        out["HandItems"] = E(("[{},{}]",), child=stack, many=True)
        out["ArmorItems"] = E(("[{},{},{},{}]",), child=stack, many=True)
        out["HandDropChances"] = E(("[0f,0f]",))
        out["ArmorDropChances"] = E(("[0f,0f,0f,0f]",))
    return out


def slot_schema(v) -> dict:
    """An item in a container: the item plus its slot number."""
    s = dict(stack_schema(v))
    s["Slot"] = E(("0b", "13b", "26b"))
    return s


def child_of(v, entry: Optional[E]):
    """The keys inside an entry's value (resolving the shared pieces named with @)."""
    if entry is None:
        return None
    c = entry.child
    if c == "@stack":
        return stack_schema(v)
    if c == "@slot":
        return slot_schema(v)
    if c == "@entity":
        return entity_schema(v)
    if c == "@text":
        return text_schema(v)
    return c


# ---- fixed word lists of argument types the game does not put in its registries
SELECTOR_OPTIONS = ("type", "name", "distance", "limit", "sort", "tag", "gamemode", "level", "team", "scores", "nbt",
                    "x", "y", "z", "dx", "dy", "dz", "x_rotation", "y_rotation", "advancements", "predicate")
SORTS = ("nearest", "furthest", "random", "arbitrary")
OPERATIONS = ("=", "+=", "-=", "*=", "/=", "%=", "<", ">", "><")
SWIZZLE = ("x", "y", "z", "xy", "xz", "yz", "xyz")
CRITERIA = ("dummy", "trigger", "deathCount", "playerKillCount", "totalKillCount", "health", "xp", "level", "food",
            "air", "armor")
HEIGHTMAPS = ("world_surface", "motion_blocking", "motion_blocking_no_leaves", "ocean_floor")
DIMENSIONS = ("overworld", "the_nether", "the_end")


def item_slots() -> list:
    out = ["weapon", "weapon.mainhand", "weapon.offhand", "armor.head", "armor.chest", "armor.legs", "armor.feet",
           "armor.body", "contents", "player.cursor", "horse.saddle", "horse.chest", "saddle"]
    out += [f"hotbar.{i}" for i in range(9)] + [f"inventory.{i}" for i in range(27)]
    out += [f"container.{i}" for i in range(54)] + [f"enderchest.{i}" for i in range(27)]
    return out


def scoreboard_slots(v) -> list:
    out = ["list", "sidebar", "below_name" if v.at_least(1, 20, 2) else "belowName"]
    return out + [f"sidebar.team.{c}" for c in COLORS]
