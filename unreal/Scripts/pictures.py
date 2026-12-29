"""Pictures of imported characters as Unreal draws them, for a person to look at."""
import array
import struct
import zlib

import unreal

WIDTH, HEIGHT = 700, 1000
MARGIN = 1.08
# name -> direction the camera stands in, as in scripts/blender_render_views.py: a character
# faces -Y in Blender and +Y here
VIEWS = {"front": unreal.Vector(0, 1, 0), "side": unreal.Vector(1, 0, 0),
         "back": unreal.Vector(0, -1, 0)}
# (yaw from the camera, pitch, lux): the lights turn with the camera, so every view is lit alike
LIGHTS = ((35, -35, 2.2), (-50, -10, 1.0), (180, -30, 1.0))
GREY = 0.18
# The lit picture is encoded for a screen by the engine, by the target's gamma; an sRGB
# target would do it a second time.
SOURCES = {"lit": (unreal.SceneCaptureSource.SCS_FINAL_COLOR_LDR,
                   unreal.TextureRenderTargetFormat.RTF_RGBA8),
           "colour": (unreal.SceneCaptureSource.SCS_BASE_COLOR,
                      unreal.TextureRenderTargetFormat.RTF_RGBA8_SRGB)}
rendering = unreal.RenderingLibrary


def spawn(kind, place=None, turn=None):
    return unreal.get_editor_subsystem(unreal.EditorActorSubsystem).spawn_actor_from_class(
        kind, place or unreal.Vector(), turn or unreal.Rotator())


def bounds_of(files):
    """Middle and size of the vertices written at rest: the bounds an actor gives are
    much wider than the character."""
    values = array.array("f")
    for file in files:
        values.frombytes(file.read_bytes())
    low = unreal.Vector(*(min(values[axis::3]) for axis in range(3)))
    high = unreal.Vector(*(max(values[axis::3]) for axis in range(3)))
    return (low + high) * 0.5, high - low


def background(folder):
    """A plain grey of its own light, the same in both kinds of picture."""
    path = f"{folder}/M_PictureBackground"
    if unreal.EditorAssetLibrary.does_asset_exist(path):
        return unreal.EditorAssetLibrary.load_asset(path)
    material = unreal.AssetToolsHelpers.get_asset_tools().create_asset(
        "M_PictureBackground", folder, unreal.Material, unreal.MaterialFactoryNew())
    material.set_editor_property("two_sided", True)
    editing = unreal.MaterialEditingLibrary
    grey = editing.create_material_expression(
        material, unreal.MaterialExpressionConstant3Vector, -300, 0)
    grey.set_editor_property("constant", unreal.LinearColor(GREY, GREY, GREY, 1))
    for target in (unreal.MaterialProperty.MP_BASE_COLOR,
                   unreal.MaterialProperty.MP_EMISSIVE_COLOR):
        editing.connect_material_property(grey, "", target)
    editing.recompile_material(material)
    return material


def covered(pixels):
    """The share of the pixels unlike the one in the corner by more than a trace."""
    red, green, blue = pixels[0]
    unlike = sum(abs(r - red) + abs(g - green) + abs(b - blue) > 9 for r, g, b in pixels)
    return round(unlike / len(pixels), 4)


def write_png(path, shots):
    """The pictures side by side. Written here because Unreal's own export keeps the alpha
    of the capture, with which a base colour picture is all transparent."""
    rows = b"".join(b"\0" + b"".join(bytes(value for pixel in shot[row:row + WIDTH]
                                           for value in pixel) for shot in shots)
                    for row in range(0, WIDTH * HEIGHT, WIDTH))
    header = struct.pack(">IIBBBBB", WIDTH * len(shots), HEIGHT, 8, 2, 0, 0, 0)
    path.write_bytes(b"\x89PNG\r\n\x1a\n" + b"".join(
        struct.pack(">I", len(data)) + name + data + struct.pack(">I", zlib.crc32(name + data))
        for name, data in ((b"IHDR", header), (b"IDAT", zlib.compress(rows)), (b"IEND", b""))))


def draw(meshes, at_rest, folder, directory, stem="unreal", motion=None):
    """Draw the meshes together at rest, where the files `at_rest` have their vertices; return each picture written (front, side and back
    in one) with the share of every view that is not background: 0 means nothing was drawn.
    With `motion`, an animation and a time in it, they are in that pose, the files say
    where their vertices are then, and only the lit picture is made."""
    world = unreal.get_editor_subsystem(unreal.UnrealEditorSubsystem).get_editor_world()
    actors, written = [], {}
    middle, size = bounds_of(at_rest)
    try:
        for mesh in meshes:
            actor = spawn(unreal.SkeletalMeshActor)
            actors.append(actor)
            actor.skeletal_mesh_component.set_skinned_asset_and_update(mesh)
            # The bounds stay with the root bone. A part that a motion carries out of its own
            # would not be drawn, so they are made to reach from there past the character.
            half = mesh.get_bounds().box_extent
            actor.skeletal_mesh_component.set_editor_property(
                "bounds_scale", 1 + 2 * (middle.length() + size.length())
                / max(min(half.x, half.y, half.z), 0.1))
            if motion and not unreal.VerifyLibrary.pose_by_animation(
                    actor.skeletal_mesh_component, *motion):
                raise RuntimeError(f"{mesh.get_name()} could not be posed by the animation")
        across = max(size.x, size.y)
        distance = 2 * max(size.x, size.y, size.z)
        lights = []
        for _, _, lux in LIGHTS:
            light = spawn(unreal.DirectionalLight)
            actors.append(light)
            lights.append(light)
            light.light_component.set_mobility(unreal.ComponentMobility.MOVABLE)
            light.light_component.set_intensity(lux)
        wall = spawn(unreal.StaticMeshActor)
        actors.append(wall)
        wall.static_mesh_component.set_mobility(unreal.ComponentMobility.MOVABLE)
        wall.static_mesh_component.set_static_mesh(
            unreal.load_asset("/Engine/BasicShapes/Plane"))
        wall.static_mesh_component.set_material(0, background(folder))
        wall.static_mesh_component.set_cast_shadow(False)
        # no light reaches it, so no shadow falls on it either
        wall.static_mesh_component.set_editor_property(
            "lighting_channels", unreal.LightingChannels(channel0=False))
        wall.set_actor_scale3d(unreal.Vector(distance / 10, distance / 10, 1))
        camera = spawn(unreal.SceneCapture2D)
        actors.append(camera)
        capture = camera.capture_component2d
        capture.set_editor_property("capture_every_frame", False)
        capture.set_editor_property("projection_type", unreal.CameraProjectionMode.ORTHOGRAPHIC)
        capture.set_editor_property(
            "ortho_width", MARGIN * max(across, size.z * WIDTH / HEIGHT))
        settings = capture.get_editor_property("post_process_settings")
        for key, value in {"auto_exposure_method": unreal.AutoExposureMethod.AEM_MANUAL,
                           "auto_exposure_apply_physical_camera_exposure": False,
                           "auto_exposure_bias": 0.0, "bloom_intensity": 0.0,
                           "vignette_intensity": 0.0, "motion_blur_amount": 0.0}.items():
            settings.set_editor_property(f"override_{key}", True)
            settings.set_editor_property(key, value)
        capture.set_editor_property("post_process_settings", settings)
        for kind, (source, form) in SOURCES.items():
            if motion and kind != "lit":
                continue
            target = rendering.create_render_target2d(
                world, WIDTH, HEIGHT, form)
            if kind == "lit":
                target.set_editor_property("target_gamma", 2.2)
            capture.set_editor_property("texture_target", target)
            capture.set_editor_property("capture_source", source)
            shots = {}
            for view, towards in VIEWS.items():
                look = unreal.MathLibrary.conv_vector_to_rotator(towards * -1)
                camera.set_actor_location_and_rotation(
                    middle + towards * distance, look, False, True)
                wall.set_actor_location_and_rotation(
                    middle - towards * distance,
                    unreal.MathLibrary.make_rot_from_z(towards), False, True)
                for light, (yaw, pitch, _) in zip(lights, LIGHTS, strict=True):
                    light.set_actor_rotation(
                        unreal.Rotator(pitch=pitch, yaw=look.yaw + yaw, roll=0), False)
                capture.capture_scene()  # what is first seen here starts compiling
                unreal.VerifyLibrary.finish_compilation()
                for _ in range(3):  # shadows and history settle
                    capture.capture_scene()
                shots[view] = [(pixel.r, pixel.g, pixel.b)
                               for pixel in rendering.read_render_target(world, target)]
            name = f"{stem}_{kind}.png"
            write_png(directory / name, shots.values())
            written[name] = {view: covered(shot) for view, shot in shots.items()}
    finally:
        for actor in actors:
            unreal.get_editor_subsystem(unreal.EditorActorSubsystem).destroy_actor(actor)
    return written
