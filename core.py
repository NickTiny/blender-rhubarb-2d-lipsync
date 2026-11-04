import os
import struct

import bpy


# List to store avaliable target properties
prop_list = []


def find_target_and_refresh_properties(context):
    """Returns target's object and updates list
    of avaliable target properties from the target
    to populate target property list"""
    prop_list.clear()
    target, object = get_target(context)
    if target:
        get_target_properties(context.window_manager.rhubarb_panel_settings, target)
    return object


def get_target(context):
    """Returns target item, based on user selected obj_mode."""
    sc = context.scene
    obj = context.active_object
    rhubarb = context.window_manager.rhubarb_panel_settings
    if rhubarb.obj_modes == "bone" and obj.type == "ARMATURE":
        return obj.pose.bones.get(sc.bone_selection), obj
    if rhubarb.obj_modes == "timeoffset":
        target = obj.modifiers
        return target, obj
    else:
        target = context.object
        return target, obj


def get_target_properties(rhubarb_settings, target):
    """Update items in target props list"""
    # Reset list and append avaliable properties
    for prop_name, _ in target.items():
        # if GPencil find TimeOffset modifier's offset property
        if rhubarb_settings.obj_modes != "timeoffset":
            if "int" in str(type(target[f"{prop_name}"])):
                prop_list.append(
                    (
                        prop_name,
                        prop_name,
                        f"Integer '{prop_name}' on object '{target.id_data.name}' ",
                    )
                )
            if "float" in str(type(target[f"{prop_name}"])):
                prop_list.append(
                    (
                        prop_name,
                        prop_name,
                        f"Float '{prop_name}' on object '{target.id_data.name}' ",
                    )
                )
        else:
            prop_list.append(
                (
                    prop_name,
                    prop_name,
                    f"Modifier '{prop_name}' on grease pencil object '{target.id_data.name}' ",
                )
            )


def initilize_mouth_values(rig_settings):
    """Integer Properties must be initilized if they are not already set to a value
    NOTE: Default value on prop doesn't return as integer until user resets integer to default."""
    # if a single setting is set do not initilie props
    mouth_shapes = (
        "mouth_a",
        "mouth_b",
        "mouth_c",
        "mouth_d",
        "mouth_e",
        "mouth_f",
        "mouth_g",
        "mouth_h",
        "mouth_x",
    )
    initilized = True
    for index, mouth in enumerate(mouth_shapes):
        if not rig_settings.get(mouth):
            initilized = False
    if initilized:
        return

    for index, mouth in enumerate(mouth_shapes):
        if not rig_settings.get(mouth):
            rig_settings[mouth] = index + 1


def debugger(msg):
    print(f"Blender Rhubarb Lip Sync: {msg}")


def get_sound_strips(scene):
    """Returns the un-muted sound strips of the scene's sequencer."""
    sequence_editor = scene.sequence_editor
    if not sequence_editor:
        return []
    return [
        strip
        for strip in sequence_editor.strips_all
        if strip.type == "SOUND" and not strip.mute
    ]


def is_wav_complete(filepath, min_seconds, sample_rate, bytes_per_second_frame):
    """Blender writes the sequencer mixdown asynchronously and keeps the WAV header
    consistent with the partial data, so the header alone can't tell if writing is done.
    The file is complete once its data chunk covers the expected duration."""
    expected_bytes = int(min_seconds * sample_rate) * bytes_per_second_frame
    try:
        file_size = os.path.getsize(filepath)
        with open(filepath, "rb") as file:
            header = file.read(12)
            if len(header) < 12 or header[:4] != b"RIFF" or header[8:12] != b"WAVE":
                return False
            while True:
                chunk = file.read(8)
                if len(chunk) < 8:
                    return False
                chunk_id, chunk_size = struct.unpack("<4sI", chunk)
                if chunk_id == b"data":
                    available = min(chunk_size, file_size - file.tell())
                    return available >= expected_bytes
                file.seek(chunk_size + (chunk_size & 1), os.SEEK_CUR)
    except OSError:
        return False
