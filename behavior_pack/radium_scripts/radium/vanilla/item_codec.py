# coding=utf-8
"""Lossless, detached item conversion at the native-container boundary only."""
import math
from ..core.item_resource import ItemResource, item_resource, normalize_item
from ..core.resource import _text
from ..core.values import integer_types, string_types, resource_id


_TYPE = "__type__"
_VALUE = "__value__"
_DERIVED = frozenset(("itemId", "isDiggerItem", "modId", "modItemId",
                      "showInHand"))
_PROPERTIES = frozenset(("userData", "canDestroy", "canPlaceOn", "extraId",
                         "customTips", "enchantData", "modEnchantData",
                         "durability"))
_ALLOWED_ITEM_KEYS = _PROPERTIES | _DERIVED
_ENTRY_KEYS = frozenset(("Name", "Damage", "Count", "Slot", "WasPickedUp",
                         "tag", "CanDestroy", "CanPlaceOn", "Block"))
_STACK_KEYS = frozenset(("itemName", "newItemName", "auxValue", "newAuxValue",
                         "count"))
_ALLOWED_STACK_KEYS = _STACK_KEYS | _PROPERTIES | _DERIVED
_BLOCK_KEYS = frozenset(("name", "val", "version", "states"))
_FLOAT_TYPES = (float,) + integer_types
_STATE_NUM_TYPES = integer_types + (bool,)
_INT_BOUNDS = {
    1: (-128, 127),
    2: (-32768, 32767),
    3: (-2147483648, 2147483647),
    4: (-2147483648, 2147483647),
}
_EMPTY_FROZEN_DICT = ("dict", ())
_ZERO_DAMAGE = {_TYPE: 3, _VALUE: 0}


def _integer(value, minimum=0, maximum=2147483647):
    if type(value) is int:
        if value < minimum or value > maximum:
            raise ValueError("Native item integer is outside its supported range")
        return value
    if isinstance(value, bool) or not isinstance(value, integer_types):
        raise TypeError("Native item integer expected")
    if value < minimum or value > maximum:
        raise ValueError("Native item integer is outside its supported range")
    return int(value)


def _atom(kind, value):
    return {_TYPE: kind, _VALUE: value}


def _kind(value):
    if isinstance(value, dict):
        return value.get(_TYPE, 10)
    if isinstance(value, list):
        return 9
    raise TypeError("Expected a typed NBT value")


def _copy_list(values):
    if not isinstance(values, list):
        raise TypeError("NBT list expected")
    if not values:
        return []
    first_kind = _kind(values[0])
    result = []
    for value in values:
        if _kind(value) != first_kind:
            raise ValueError("NBT lists must be homogeneous")
        result.append(_copy_nbt(value))
    return result


def _copy_nbt(value):
    """Preserve NBT widths, reject unsupported shapes and unsafe Python values."""
    if isinstance(value, list):
        return _copy_list(value)
    if not isinstance(value, dict):
        raise TypeError("Untyped NBT scalar is not supported")
    if _TYPE not in value:
        result = {}
        for key, child in value.items():
            if type(key) is not str:
                if not isinstance(key, string_types):
                    raise TypeError("NBT compound keys must be strings")
                key = _text(key)
            if key in result:
                raise ValueError("Duplicate NBT compound key")
            result[key] = _copy_nbt(child)
        return result
    if len(value) != 2 or _VALUE not in value:
        raise ValueError("Malformed typed NBT value")
    kind = _integer(value[_TYPE], 1, 11)
    raw = value[_VALUE]
    if kind in (1, 2, 3, 4):
        low, high = _INT_BOUNDS[kind]
        raw = _integer(raw, low, high)
    elif kind in (5, 6):
        if isinstance(raw, bool) or not isinstance(raw, _FLOAT_TYPES):
            raise TypeError("NBT floating-point value expected")
        raw = float(raw)
        if math.isnan(raw) or math.isinf(raw):
            raise ValueError("Non-finite NBT value")
        if kind == 5 and abs(raw) > 3.4028234663852886e38:
            raise ValueError("NBT float would overflow its native width")
    elif kind == 8:
        if type(raw) is not str:
            if not isinstance(raw, string_types):
                raise TypeError("NBT string expected")
            raw = _text(raw)
    elif kind == 9:
        raw = _copy_list(raw)
    elif kind == 10:
        if not isinstance(raw, dict) or _TYPE in raw:
            raise TypeError("NBT compound expected")
        raw = _copy_nbt(raw)
    else:
        if not isinstance(raw, list):
            raise TypeError("NBT array expected")
        low, high = (-128, 127) if kind == 7 else (-2147483648, 2147483647)
        raw = [_integer(entry, low, high) for entry in raw]
    return {_TYPE: kind, _VALUE: raw}


def _validate_list(values):
    if not isinstance(values, list):
        raise TypeError("NBT list expected")
    if not values:
        return
    first_kind = _kind(values[0])
    for value in values:
        if _kind(value) != first_kind:
            raise ValueError("NBT lists must be homogeneous")
        _validate_nbt(value)


def _validate_nbt(value):
    """Read-only NBT validation matching _copy_nbt without allocating copies."""
    if isinstance(value, list):
        _validate_list(value)
        return
    if not isinstance(value, dict):
        raise TypeError("Untyped NBT scalar is not supported")
    if _TYPE not in value:
        seen_unicode = False
        for key, child in value.items():
            if type(key) is not str:
                if not isinstance(key, string_types):
                    raise TypeError("NBT compound keys must be strings")
                seen_unicode = True
            _validate_nbt(child)
        if seen_unicode:
            seen = set()
            for key in value:
                norm = _text(key)
                if norm in seen:
                    raise ValueError("Duplicate NBT compound key")
                seen.add(norm)
        return
    if len(value) != 2 or _VALUE not in value:
        raise ValueError("Malformed typed NBT value")
    kind = _integer(value[_TYPE], 1, 11)
    raw = value[_VALUE]
    if kind in (1, 2, 3, 4):
        low, high = _INT_BOUNDS[kind]
        _integer(raw, low, high)
    elif kind in (5, 6):
        if isinstance(raw, bool) or not isinstance(raw, _FLOAT_TYPES):
            raise TypeError("NBT floating-point value expected")
        val = float(raw)
        if math.isnan(val) or math.isinf(val):
            raise ValueError("Non-finite NBT value")
        if kind == 5 and abs(val) > 3.4028234663852886e38:
            raise ValueError("NBT float would overflow its native width")
    elif kind == 8:
        if type(raw) is not str and not isinstance(raw, string_types):
            raise TypeError("NBT string expected")
    elif kind == 9:
        _validate_list(raw)
    elif kind == 10:
        if not isinstance(raw, dict) or _TYPE in raw:
            raise TypeError("NBT compound expected")
        _validate_nbt(raw)
    else:
        if not isinstance(raw, list):
            raise TypeError("NBT array expected")
        low, high = (-128, 127) if kind == 7 else (-2147483648, 2147483647)
        for entry in raw:
            _integer(entry, low, high)


def _read_atom(value, kind):
    copied = _copy_nbt(value)
    if not isinstance(copied, dict) or copied.get(_TYPE) != kind:
        raise ValueError("Unexpected NBT value type")
    return copied[_VALUE]


def _read_trusted_atom(value, kind):
    if not isinstance(value, dict):
        raise TypeError("Untyped NBT scalar is not supported")
    if value.get(_TYPE) != kind or len(value) != 2 or _VALUE not in value:
        raise ValueError("Unexpected NBT value type")
    raw = value[_VALUE]
    if kind == 8:
        return raw if type(raw) is str else _text(raw)
    return raw if type(raw) is int else int(raw)


def _strings(values):
    if not isinstance(values, (list, tuple)):
        raise TypeError("Item block restrictions must be a sequence")
    result = []
    for value in values:
        if type(value) is str:
            result.append(value)
        elif isinstance(value, string_types):
            result.append(_text(value))
        else:
            raise TypeError("Item block restrictions must contain strings")
    return result


def _merge(tag, name, value):
    if name in tag and tag[name] != value:
        raise ValueError("Conflicting item property and userData: " + name)
    tag[name] = value


def _enchantments(values, custom):
    if not isinstance(values, (list, tuple)):
        raise TypeError("Enchantments must be a sequence")
    if not values:
        return []
    result = []
    seen = set()
    for pair in values:
        if not isinstance(pair, (list, tuple)) or len(pair) != 2:
            raise ValueError("Invalid enchantment pair")
        key, level = pair
        if custom:
            if not isinstance(key, string_types) or not key:
                raise ValueError("Custom enchantment identifier expected")
            key = _text(key)
        else:
            key = _integer(key, 0, 32767)
        if key in seen:
            raise ValueError("Duplicate enchantment identifier")
        seen.add(key)
        result.append((key, _integer(level, 0, 32767)))
    return result


def _existing_enchantments(tag):
    normal, custom = [], []
    entries = tag.get("ench", [])
    if not isinstance(entries, list):
        raise ValueError("Unsupported enchantment NBT shape")
    for entry in entries:
        if not isinstance(entry, dict):
            raise ValueError("Unsupported enchantment entry")
        level = _read_trusted_atom(entry.get("lvl"), 2)
        name = _read_trusted_atom(entry["modEnchant"], 8) if "modEnchant" in entry else ""
        if name:
            custom.append((name, level))
        else:
            normal.append((_read_trusted_atom(entry.get("id"), 2), level))
    return normal, custom


def _merge_enchantments(tag, properties):
    raw_normal = properties.get("enchantData")
    raw_custom = properties.get("modEnchantData")
    if raw_normal is None and raw_custom is None:
        return
    normal = [] if raw_normal is None else _enchantments(raw_normal, False)
    custom = [] if raw_custom is None else _enchantments(raw_custom, True)
    if not normal and not custom:
        return
    if "ench" in tag:
        saved_normal, saved_custom = _existing_enchantments(tag)
        if normal and sorted(normal) != sorted(saved_normal):
            raise ValueError("Conflicting native enchantments")
        if custom and sorted(custom) != sorted(saved_custom):
            raise ValueError("Conflicting custom enchantments")
        return
    if custom:
        raise ValueError("Custom enchantment encoding requires verified native userData")
    tag["ench"] = [{"id": _atom(2, key), "lvl": _atom(2, level),
                    "modEnchant": _atom(8, "")} for key, level in normal]


def _canonical_parts(name, aux, properties, basic_info=None, trusted_tag=False):
    aux = _integer(aux, 0, 32767)
    if not properties:
        return item_resource(name, aux)
    for key in properties:
        if key not in _ALLOWED_ITEM_KEYS:
            raise ValueError("Unsupported native item properties")
    raw_tag = properties.get("userData")
    if raw_tag is None:
        tag = {}
    else:
        if not isinstance(raw_tag, dict) or _TYPE in raw_tag:
            raise TypeError("Item userData must be an NBT compound")
        tag = raw_tag if trusted_tag else _copy_nbt(raw_tag)
    copied_trusted = False
    for field, native in (("extraId", "ItemExtraID"),
                          ("customTips", "ItemCustomTips")):
        value = properties.get(field)
        if value is not None:
            if not isinstance(value, string_types):
                raise TypeError("Native item text property must be a string")
            if value:
                if trusted_tag and not copied_trusted:
                    tag = dict(tag)
                    copied_trusted = True
                _merge(tag, native, _atom(8, _text(value)))
    if ("enchantData" in properties or "modEnchantData" in properties):
        if trusted_tag and not copied_trusted:
            tag = dict(tag)
            copied_trusted = True
        _merge_enchantments(tag, properties)
    durability = properties.get("durability")
    if durability is not None:
        durability = _integer(durability)
        if basic_info is None or not callable(basic_info):
            raise ValueError("Durability conversion requires item basic information")
        basic = basic_info(name, aux)
        if not isinstance(basic, dict) or "maxDurability" not in basic:
            raise ValueError("Missing maximum item durability")
        maximum = _integer(basic["maxDurability"])
        if durability > maximum:
            raise ValueError("Remaining durability exceeds maximum")
        if maximum:
            if trusted_tag and not copied_trusted:
                tag = dict(tag)
                copied_trusted = True
            _merge(tag, "Damage", _atom(3, maximum - durability))
        elif durability:
            raise ValueError("Non-durable item has durability")
    # Native tools may materialize their default zero damage on a write.
    if tag.get("Damage") == _ZERO_DAMAGE:
        if trusted_tag and not copied_trusted:
            tag = dict(tag)
            copied_trusted = True
        del tag["Damage"]
    result = {"userData": tag} if tag else {}
    for field in ("canDestroy", "canPlaceOn"):
        if field in properties and properties[field] is not None:
            values = _strings(properties[field])
            if values:
                result[field] = values
    return item_resource(name, aux, result)


def canonical(resource, basic_info=None):
    """Normalize writable native identity without changing core ItemResource rules.

    basic_info, when needed, is callable(item_id, aux) -> GetItemBasicInfo dict.
    Conflicting convenience fields and NBT are rejected instead of overwritten.
    """
    if isinstance(resource, ItemResource) and resource[2] == _EMPTY_FROZEN_DICT:
        _integer(resource[1], 0, 32767)
        return resource
    resource = normalize_item(resource)
    return _canonical_parts(resource.item_id, resource.aux, resource.properties,
                            basic_info, trusted_tag=False)


def _validate_derived_value(value):
    if value is None or isinstance(value, (bool,) + integer_types + string_types):
        return
    if isinstance(value, float):
        if math.isnan(value) or math.isinf(value):
            raise ValueError("Fluid properties must be finite")
        return
    if isinstance(value, (list, tuple)):
        for child in value:
            _validate_derived_value(child)
        return
    if isinstance(value, dict):
        seen = set()
        for key, child in value.items():
            norm = _text(key)
            if norm in seen:
                raise ValueError("Duplicate normalized item property key")
            seen.add(norm)
            _validate_derived_value(child)
        return
    raise TypeError("Invalid item property value")


def decode_stack(stack, basic_info=None):
    """Return (canonical resource, count); known API-only fields are discarded."""
    if stack is None or stack == {}:
        return None, 0
    if not isinstance(stack, dict):
        raise TypeError("Native item stack must be a dictionary")
    for key in stack:
        if not isinstance(key, string_types):
            raise TypeError("Property keys and text must be strings")
        if _text(key) not in _ALLOWED_STACK_KEYS:
            raise ValueError("Unsupported native stack fields")
    count = _integer(stack.get("count"), 0, 127)
    if count == 0:
        return None, 0
    # Current names supersede legacy aliases, which may refer to pre-flattening IDs.
    name = stack.get("newItemName", stack.get("itemName"))
    aux = stack.get("newAuxValue", stack.get("auxValue", 0))
    properties = {}
    seen_unicode = False
    for key, value in stack.items():
        if type(key) is not str:
            seen_unicode = True
            norm = _text(key)
        else:
            norm = key
        if norm in _STACK_KEYS:
            continue
        if norm in _DERIVED:
            _validate_derived_value(value)
            continue
        if norm in properties:
            raise ValueError("Duplicate normalized item property key")
        properties[norm] = value
    if seen_unicode:
        seen = set()
        for key in stack:
            norm = _text(key)
            if norm not in _STACK_KEYS:
                if norm in seen:
                    raise ValueError("Duplicate normalized item property key")
                seen.add(norm)
    return _canonical_parts(name, aux, properties, basic_info, trusted_tag=False), count


decode_api_stack = decode_stack


def _validate_block(block, name, aux, basic_info):
    """Drop only a palette description the engine can exactly reconstruct.

    Engine.basic_info supplies _radium_block_states using the documented native
    GetBlockStatesFromAuxValue query. The original palette stays in templates.
    """
    if (not isinstance(block, dict) or len(block) != 4 or
            any(key not in _BLOCK_KEYS for key in block)):
        raise ValueError("Unsupported native item Block palette")
    if (_read_trusted_atom(block["name"], 8) != name or
            _read_trusted_atom(block["val"], 2) != aux):
        raise ValueError("Native Block palette disagrees with item identity")
    _integer(_read_trusted_atom(block["version"], 3))
    states = block["states"]
    if not isinstance(states, dict) or _TYPE in states:
        raise ValueError("Unsupported native Block states")
    if basic_info is None or not callable(basic_info):
        raise ValueError("Block palette conversion requires verified native states")
    basic = basic_info(name, aux)
    if not isinstance(basic, dict) or not isinstance(basic.get("_radium_block_states"), dict):
        raise ValueError("Native block states are unavailable for this item")
    expected = basic["_radium_block_states"]
    if len(states) != len(expected) or any(key not in expected for key in states):
        raise ValueError("Native Block states cannot be reconstructed from item aux")
    for key, node in states.items():
        kind = _kind(node)
        if kind not in (1, 3, 8):
            raise ValueError("Unsupported native Block state type")
        value = _read_trusted_atom(node, kind)
        target = expected[key]
        if kind == 8:
            if not isinstance(target, string_types) or value != _text(target):
                raise ValueError("Native Block string state differs from item aux")
        elif not isinstance(target, _STATE_NUM_TYPES) or value != target:
            raise ValueError("Native Block numeric state differs from item aux")


def validate_entry(entry, basic_info=None, trusted_nbt=False):
    """Validate a typed item NBT entry without materializing an ItemResource."""
    if not isinstance(entry, dict) or any(key not in _ENTRY_KEYS for key in entry):
        raise ValueError("Unsupported native item entry fields")
    if not trusted_nbt:
        _validate_nbt(entry)
    slot = _integer(_read_trusted_atom(entry.get("Slot"), 1), 0, 127)
    count = _integer(_read_trusted_atom(entry.get("Count"), 1), 0, 127)
    if "WasPickedUp" in entry:
        _integer(_read_trusted_atom(entry["WasPickedUp"], 1), 0, 1)
    if not count:
        return slot
    name = _read_trusted_atom(entry.get("Name"), 8)
    resource_id(name)
    if name == "minecraft:air":
        raise ValueError("Air is not a stored item resource")
    aux = _integer(_read_trusted_atom(entry.get("Damage"), 2), 0, 32767)
    if "Block" in entry:
        _validate_block(entry["Block"], name, aux, basic_info)
    if "tag" in entry:
        tag = entry["tag"]
        if not isinstance(tag, dict) or _TYPE in tag:
            raise TypeError("Item userData must be an NBT compound")
    for native in ("CanDestroy", "CanPlaceOn"):
        if native in entry:
            values = entry[native]
            if not isinstance(values, list):
                raise ValueError("Unsupported block restriction NBT")
            for value in values:
                _read_trusted_atom(value, 8)
    return slot


def decode_entry(entry, basic_info=None, trusted_nbt=False):
    """Return (canonical resource, count, physical slot) from typed item NBT."""
    if not isinstance(entry, dict) or any(key not in _ENTRY_KEYS for key in entry):
        raise ValueError("Unsupported native item entry fields")
    if not trusted_nbt:
        entry = _copy_nbt(entry)
    slot = _integer(_read_trusted_atom(entry.get("Slot"), 1), 0, 127)
    count = _integer(_read_trusted_atom(entry.get("Count"), 1), 0, 127)
    if "WasPickedUp" in entry:
        _integer(_read_trusted_atom(entry["WasPickedUp"], 1), 0, 1)
    if not count:
        return None, 0, slot
    name = _read_trusted_atom(entry.get("Name"), 8)
    aux = _integer(_read_trusted_atom(entry.get("Damage"), 2), 0, 32767)
    if "Block" in entry:
        _validate_block(entry["Block"], name, aux, basic_info)
    properties = {}
    if "tag" in entry:
        properties["userData"] = entry["tag"]
    for native, field in (("CanDestroy", "canDestroy"), ("CanPlaceOn", "canPlaceOn")):
        if native in entry:
            if not isinstance(entry[native], list):
                raise ValueError("Unsupported block restriction NBT")
            properties[field] = [_read_trusted_atom(value, 8) for value in entry[native]]
    return _canonical_parts(name, aux, properties, basic_info, trusted_tag=True), count, slot


def encode_entry(resource, count, slot, template=None, basic_info=None):
    """Encode one physical slot, retaining exact template fields for count edits.

    Empty slots return None and must be omitted from the block entity's Items list.
    A template is reused only when its canonical item identity matches.
    """
    count = _integer(count, 0, 127)
    slot = _integer(slot, 0, 127)
    if not count:
        return None
    resource = canonical(resource, basic_info)
    if template is not None:
        previous, ignored_count, ignored_slot = decode_entry(template, basic_info)
        if previous == resource:
            result = _copy_nbt(template)
            result["Count"] = _atom(1, count)
            result["Slot"] = _atom(1, slot)
            return result
    result = {"Name": _atom(8, resource.item_id),
              "Damage": _atom(2, resource.aux), "Count": _atom(1, count),
              "Slot": _atom(1, slot), "WasPickedUp": _atom(1, 0)}
    if resource[2] != _EMPTY_FROZEN_DICT:
        properties = resource.properties
        if properties.get("userData"):
            result["tag"] = _copy_nbt(properties["userData"])
        for field, native in (("canDestroy", "CanDestroy"), ("canPlaceOn", "CanPlaceOn")):
            if properties.get(field):
                result[native] = [_atom(8, value) for value in properties[field]]
    return result


def api_stack(resource, count, basic_info=None):
    """Return a detached native API stack. Empty slots use the documented {}."""
    count = _integer(count, 0, 127)
    if not count:
        return {}
    resource = canonical(resource, basic_info)
    result = {} if resource[2] == _EMPTY_FROZEN_DICT else resource.properties
    result.update({"newItemName": resource.item_id, "newAuxValue": resource.aux,
                   "count": count})
    return result
