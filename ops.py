import bpy
import subprocess
import json
import os
import shutil
import time
import tempfile
from pathlib import Path
from platform import system
from .core import get_target, get_sound_strips, is_wav_complete, debugger


class RHUBARB_OT_Execute_Rhubarb_Lipsync(bpy.types.Operator):
    """Run Rhubarb 2D Lipsync"""

    bl_idname = "rhubarb.execute_rhubarb_lipsync"
    bl_label = "Rhubarb lipsync"

    cue_prefix = "Mouth_"
    hold_frame_threshold = 4

    @classmethod
    def poll(cls, context: bpy.types.Context):
        if not cls.poll_target(context):
            return
        rhubarb = context.window_manager.rhubarb_panel_settings
        if not (rhubarb.sound_file or rhubarb.sound_file):
            cls.poll_message_set(f"Select  Sound/Dialogue File")
            return
        return True

    @classmethod
    def poll_target(cls, context: bpy.types.Context):
        rhubarb = context.window_manager.rhubarb_panel_settings
        if rhubarb.obj_modes == "":
            cls.poll_message_set(f"Select a Target Type")
            return
        if not context.active_object:
            cls.poll_message_set(f"Ensure there is an Active Object")
            return
        if rhubarb.obj_modes == "bone" and context.active_object.type != "ARMATURE":
            cls.poll_message_set(f"Active object is not an Armature")
            return
        if rhubarb.presets == "":
            cls.poll_message_set(f"Select an avaliable Property")
            return
        return True

    def set_keyframes_on_target(self, obj, target, rhubarb, frame_num, set_pose):
        prop_name = rhubarb.presets
        if rhubarb.obj_modes != "timeoffset":
            target["{0}".format(prop_name)] = set_pose
            self.set_keyframe(
                obj, target, rhubarb, frame_num - self.hold_frame_threshold
            )
        else:
            set_pose = target[f"{prop_name}"].offset = set_pose
            self.set_keyframe(
                obj, target, rhubarb, frame_num - self.hold_frame_threshold
            )
        # obj.animation_data.action.fcurves[-1].keyframe_points[
        #     -1
        # ].interpolation = "CONSTANT"

    def modal(self, context, event):
        if event.type == "ESC":
            self.cleanup(context)
            return {"CANCELLED"}
        if event.type != "TIMER":
            return {"PASS_THROUGH"}
        result = self.step(context)
        if result != {"PASS_THROUGH"}:
            self.cleanup(context)
        return result

    def step(self, context):
        wm = context.window_manager
        rhubarb = wm.rhubarb_panel_settings
        target, obj = get_target(context)

        wm.progress_update(50)
        try:
            (stdout, stderr) = self.rhubarb.communicate(timeout=1)
            if stderr is None and stdout == "":
                self.report({"ERROR"}, f"Rhubarb failed to generate lipsync data. \nEnsure that your file is encoded correctly.")
                return {"CANCELLED"}
            try:
                result = json.loads(stderr)
                if result["type"] == "progress":
                    debugger(result["log"]["message"])
                    self.message = result["log"]["message"]

                if result["type"] == "failure":
                    self.report(type={"ERROR Type Failure"}, message=result["reason"])
                    return {"CANCELLED"}

            except ValueError:
                pass
            except TypeError:
                pass
            except json.decoder.JSONDecodeError:
                pass

            self.rhubarb.poll()

            if self.rhubarb.returncode is not None:
                results = json.loads(stdout)
                debugger(f"DEBUG cues={len(results['mouthCues'])} meta={results['metadata']} first={results['mouthCues'][:3]}")
                fps = context.scene.render.fps
                last_frame = 0
                prev_pose = 0

                # Logic for Armature or GPencil obj
                for cue in results["mouthCues"]:
                    frame_num = round(cue["start"] * fps) + self.start_frame
                    if frame_num - last_frame > self.hold_frame_threshold:
                        debugger(
                            "hold frame: {0}".format(
                                frame_num - self.hold_frame_threshold
                            )
                        )
                        # Set prev_pose for Armature or GPencil obj
                        self.set_keyframes_on_target(
                            obj, target, rhubarb, frame_num, prev_pose
                        )

                    debugger(
                        "start: {0} frame: {1} value: {2}".format(
                            cue["start"], frame_num, cue["value"]
                        )
                    )

                    mouth_shape = "mouth_" + cue["value"].lower()
                    if mouth_shape in rhubarb:
                        pose_index = rhubarb[mouth_shape]
                    else:
                        pose_index = 0

                    # Set pose_index for Armature or GPencil obj
                    self.set_keyframes_on_target(
                        obj, target, rhubarb, frame_num, pose_index
                    )
                    prev_pose = pose_index
                    last_frame = frame_num

                    wm.progress_end()
                self.report({"INFO"}, f"Rhubarb Lipsync Complete on '{obj.name}'")
                return {"FINISHED"}

            return {"PASS_THROUGH"}
        except subprocess.TimeoutExpired as ex:
            return {"PASS_THROUGH"}
        except json.decoder.JSONDecodeError:
            debugger(stdout)
            wm.progress_end()
            self.report(
                {"ERROR"},
                "Error!!! Json Decoder. Try re-encoding your audio file into .wav",
            )
            return {"CANCELLED"}
        except Exception as ex:
            template = "An exception of type {0} occurred. Arguments:\n{1!r}"
            self.report({"ERROR"}, template.format(type(ex).__name__, ex.args))
            wm.progress_end()
            return {"CANCELLED"}

    def set_keyframe(self, obj, target, rhubarb, frame):
        data_path = rhubarb.presets
        if rhubarb.obj_modes == "bone":
            key_name = f'pose.bones["{target.name}"]["{data_path}"]'
            key_target = obj
        elif rhubarb.obj_modes == "timeoffset":
            key_name = "offset"
            key_target = target.get(data_path)
        else:
            key_name = f'["{data_path}"]'
            key_target = target

        # Keyframe target
        key_target.keyframe_insert(
            data_path=key_name,
            frame=frame,
        )

        if key_target.animation_data and key_target.animation_data.action:
            action = key_target.animation_data.action
            fcurve = action.fcurve_ensure_for_datablock(
                key_target,
                key_name,
                index=0,
            )
            if fcurve.keyframe_points:
                fcurve.keyframe_points[-1].interpolation = "CONSTANT"

    def start_rhubarb(self, context, inputfile):
        """Launches the Rhubarb process on inputfile. Returns False if it can't start."""
        preferences = context.preferences
        addon_prefs = preferences.addons[__package__].preferences

        dialogfile = bpy.path.abspath(
            context.window_manager.rhubarb_panel_settings.dialog_file
        )
        recognizer = bpy.path.abspath(addon_prefs.recognizer)
        executable = bpy.path.abspath(addon_prefs.executable_path)

        if executable.strip() == "":
            # If the executable is set to none then find the shipped executable
            # Developer note! This path really only works when traditionally installed
            executable = Path(__file__).parent.joinpath("bin/rhubarb").as_posix() + (
                ".exe" if system() == "Windows" else ""
            )

        # This is ugly, but Blender unpacks the zip without execute permission
        try:
            os.chmod(executable, 0o744)
        except FileNotFoundError:
            self.report(
                {"ERROR"},
                f"Executable path is invalid, check addon preferences. \nRhubarb Executable not found at following path. \n{executable}.",
            )
            return False

        command = [
            executable,
            "-f",
            "json",
            "--machineReadable",
            "--extendedShapes",
            "GHX",
            "-r",
            recognizer,
            inputfile,
        ]

        if dialogfile:
            command.append("--dialogFile")
            command.append(dialogfile)
        self.rhubarb = subprocess.Popen(
            command, stdout=subprocess.PIPE, universal_newlines=True
        )
        return True

    def begin_modal(self, context):
        wm = context.window_manager
        self._timer = wm.event_timer_add(1, window=context.window)
        wm.modal_handler_add(self)
        wm.progress_begin(0, 100)
        return {"RUNNING_MODAL"}

    def invoke(self, context, event):
        self.start_frame = context.window_manager.rhubarb_panel_settings.start_frame
        inputfile = bpy.path.abspath(
            context.window_manager.rhubarb_panel_settings.sound_file
        )
        if not self.start_rhubarb(context, inputfile):
            return {"CANCELLED"}
        return self.begin_modal(context)

    def execute(self, context):
        return self.invoke(context, None)

    def finished(self, context):
        context.scene.frame_set(context.scene.frame_current + 1)
        wm = context.window_manager
        wm.event_timer_remove(self._timer)

    def cleanup(self, context):
        wm = context.window_manager
        if getattr(self, "_timer", None):
            wm.event_timer_remove(self._timer)
            self._timer = None
        wm.progress_end()
        process = getattr(self, "rhubarb", None)
        if process and process.poll() is None:
            process.terminate()
        temp_dir = getattr(self, "temp_dir", None)
        if temp_dir:
            debugger(f"DEBUG kept {temp_dir}")  # shutil.rmtree(temp_dir, ignore_errors=True)
            self.temp_dir = None

    def cancel(self, context):
        self.cleanup(context)


class RHUBARB_OT_Execute_Sequencer_Lipsync(RHUBARB_OT_Execute_Rhubarb_Lipsync):
    """Render the scene's sequencer audio over the scene frame range and run Rhubarb 2D Lipsync on it"""

    bl_idname = "rhubarb.execute_sequencer_lipsync"
    bl_label = "Rhubarb lipsync from Sequencer"

    # Blender's default mixdown layout (stereo, 48 kHz, 16-bit). Setting mono or a
    # custom rate produced silent files, and Rhubarb downmixes/resamples by itself.
    mixdown_rate = 48000
    mixdown_bytes_per_frame = 4
    mixdown_timeout = 120

    @classmethod
    def poll(cls, context: bpy.types.Context):
        if not cls.poll_target(context):
            return
        if not get_sound_strips(context.scene):
            cls.poll_message_set("Add a sound strip to the sequencer")
            return
        return True

    def invoke(self, context, event):
        scene = context.scene
        self.rhubarb = None
        self.start_frame = scene.frame_start
        frame_count = scene.frame_end - scene.frame_start + 1
        # Allow a small tolerance for rounding of the rendered length
        self.expected_seconds = max(frame_count / scene.render.fps - 0.1, 0.0)
        self.temp_dir = tempfile.mkdtemp(prefix="rhubarb_lipsync_")
        self.audio_path = os.path.join(self.temp_dir, "sequencer_mixdown.wav")

        # WAV (PCM, 16-bit) is the uncompressed format Rhubarb reads reliably.
        try:
            result = bpy.ops.sound.mixdown(
                "EXEC_DEFAULT",
                filepath=self.audio_path,
                check_existing=False,
                container="WAV",
                codec="PCM",
                format="S16",
            )
        except RuntimeError as ex:
            self.report({"ERROR"}, f"Could not render sequencer audio: {ex}")
            self.cleanup(context)
            return {"CANCELLED"}
        if result != {"FINISHED"}:
            self.report({"ERROR"}, "Could not render sequencer audio")
            self.cleanup(context)
            return {"CANCELLED"}

        # Blender writes the mixdown from a background thread that only progresses while
        # this thread sleeps, so block here until the file covers the whole frame range.
        deadline = time.time() + self.mixdown_timeout
        while not is_wav_complete(
            self.audio_path,
            self.expected_seconds,
            self.mixdown_rate,
            self.mixdown_bytes_per_frame,
        ):
            if time.time() > deadline:
                self.report({"ERROR"}, "Timed out rendering sequencer audio")
                self.cleanup(context)
                return {"CANCELLED"}
            time.sleep(0.1)

        if not self.start_rhubarb(context, self.audio_path):
            self.cleanup(context)
            return {"CANCELLED"}
        return self.begin_modal(context)


classes = (
    RHUBARB_OT_Execute_Rhubarb_Lipsync,
    RHUBARB_OT_Execute_Sequencer_Lipsync,
)


def register():
    for cls in classes:
        bpy.utils.register_class(cls)


def unregister():
    for cls in classes:
        bpy.utils.unregister_class(cls)
