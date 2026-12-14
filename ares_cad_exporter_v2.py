"""ARES CAD Exporter Color v0.2 for Blender.

Exports selected mesh objects as a minimal, standards-compatible ASCII DXF.
No third-party Python packages are required in Blender.

Install this file as a Blender add-on. Tested API target: Blender 3.6+.
"""

bl_info = {
    "name": "ARES CAD Exporter (Color v0.2)",
    "author": "OpenAI",
    "version": (0, 2, 0),
    "blender": (3, 6, 0),
    "location": "View3D > Sidebar > ARES Export (Color v0.2)",
    "description": "Export selected mesh objects with material colors to DXF, optionally DWG",
    "category": "Import-Export",
}

import bpy
import colorsys
import os
import re
import subprocess
import tempfile
from bpy.props import BoolProperty, EnumProperty, StringProperty

try:
    import ezdxf
except ImportError:
    ezdxf = None


def _clean_layer(name):
    """Return a legal, predictable DXF layer name."""
    value = re.sub(r"[<>/\\\":;?*|=,]", "_", str(name)).strip() or "0"
    # Keep names valid in the legacy R12 fallback as well as newer DXF versions.
    return value[:31]


def _clean_r12_layer(name):
    """R12 symbol names cannot contain spaces; keep names valid in AC1009."""
    value = _clean_layer(name)
    value = re.sub(r"[^A-Za-z0-9_$-]", "_", value)
    return value[:31] or "0"


def _parse_layer_rules(text):
    rules = {}
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, layer = line.split("=", 1)
        if key.strip() and layer.strip():
            rules[key.strip()] = _clean_layer(layer.strip())
    return rules


def _layer_for_object(obj, rules, layer_name=""):
    # A panel-level layer override is shared by every exported object.
    if str(layer_name).strip():
        return _clean_layer(layer_name)
    # Collection names take precedence; first matching collection in object order.
    for collection in obj.users_collection:
        if collection.name in rules:
            return rules[collection.name]
    if obj.name in rules:
        return rules[obj.name]
    return _clean_layer(obj.users_collection[0].name if obj.users_collection else "0")


def _material_rgba(obj):
    """Read the active material's Principled Base Color, with Blender color fallback."""
    material = obj.active_material
    if material is None:
        material = next((slot.material for slot in obj.material_slots if slot.material), None)
    if material is None:
        return None

    if material.use_nodes and material.node_tree:
        principled_nodes = [node for node in material.node_tree.nodes
                            if node.type == "BSDF_PRINCIPLED"]
        # Prefer a Principled shader connected to an output, then any Principled node.
        for node in principled_nodes:
            if any(link.from_node == node for link in material.node_tree.links):
                socket = node.inputs.get("Base Color")
                if socket is not None:
                    return tuple(float(channel) for channel in socket.default_value)
        if principled_nodes:
            socket = principled_nodes[0].inputs.get("Base Color")
            if socket is not None:
                return tuple(float(channel) for channel in socket.default_value)

    return tuple(float(channel) for channel in material.diffuse_color)


def _aci_palette():
    """Build RGB values for ACI 1-255 (standard colors and hue/shade palette)."""
    palette = {
        1: (255, 0, 0), 2: (255, 255, 0), 3: (0, 255, 0),
        4: (0, 255, 255), 5: (0, 0, 255), 6: (255, 0, 255),
        7: (255, 255, 255), 8: (128, 128, 128), 9: (192, 192, 192),
    }
    # AutoCAD's 24 hue groups each contain five brightness levels, paired
    # between saturated and half-saturated variants.
    values = (1.0, 1.0, 0.647, 0.647, 0.498, 0.498, 0.298, 0.298, 0.149, 0.149)
    saturations = (1.0, 0.5) * 5
    for hue_group in range(24):
        hue = hue_group / 24.0
        base = 10 + hue_group * 10
        for offset, (value, saturation) in enumerate(zip(values, saturations)):
            rgb = colorsys.hsv_to_rgb(hue, saturation, value)
            palette[base + offset] = tuple(int(round(channel * 255)) for channel in rgb)
    for index, gray in zip(range(250, 256), (51, 80, 105, 130, 190, 255)):
        palette[index] = (gray, gray, gray)
    return palette


_ACI_PALETTE = _aci_palette()


def _rgb_to_aci(rgb):
    """Return the nearest valid AutoCAD Color Index in the range 1-255."""
    target = tuple(int(round(max(0.0, min(1.0, float(channel))) * 255)) for channel in rgb[:3])
    return min(
        _ACI_PALETTE,
        key=lambda index: sum((target[i] - _ACI_PALETTE[index][i]) ** 2 for i in range(3)),
    )


def _material_aci(obj):
    rgba = _material_rgba(obj)
    return _rgb_to_aci(rgba) if rgba is not None else 7


def _layer_color_map(objects, rules, layer_name):
    """Use the first object's material color for each shared DXF layer."""
    colors = {}
    for obj in objects:
        layer = _layer_for_object(obj, rules, layer_name)
        colors.setdefault(layer, _material_aci(obj))
    colors.setdefault("0", 7)
    return colors


def _unit_factor(unit):
    return {"NONE": 1.0, "M_TO_MM": 1000.0, "M_TO_CM": 100.0,
            "M_TO_IN": 39.37007874015748, "M_TO_FT": 3.280839895013123}.get(unit, 1.0)


def _fmt(value):
    if abs(value) < 1e-12:
        value = 0.0
    return "%.9g" % value


def _write_pair(handle, code, value):
    handle.write(str(code) + "\n" + str(value) + "\n")


def _write_with_ezdxf(filepath, objects, factor, unit_code, geometry, bake_transforms, rules, layer_name):
    """Write a complete R2010 drawing through ezdxf's standards-aware writer."""
    doc = ezdxf.new("R2010")
    doc.header["$INSUNITS"] = unit_code
    layer_colors = _layer_color_map(objects, rules, layer_name)
    for layer, aci in sorted(layer_colors.items()):
        if layer in doc.layers:
            doc.layers.get(layer).dxf.color = aci
        else:
            doc.layers.new(layer, dxfattribs={"color": aci})
    modelspace = doc.modelspace()
    depsgraph = bpy.context.evaluated_depsgraph_get()

    for obj in objects:
        evaluated = obj.evaluated_get(depsgraph)
        mesh = evaluated.to_mesh(preserve_all_data_layers=False, depsgraph=depsgraph)
        if mesh is None:
            continue
        try:
            mesh.calc_loop_triangles()
            matrix = (evaluated.matrix_world if bake_transforms else obj.matrix_world).copy()
            layer = _layer_for_object(obj, rules, layer_name)
            aci = _material_aci(obj)

            def point(index):
                co = matrix @ mesh.vertices[index].co
                return tuple(float(c) * factor for c in co)

            if geometry == "MESH":
                faces = [[point(i) for i in tri.vertices] for tri in mesh.loop_triangles]
                if faces:
                    polyface = modelspace.add_polyface(dxfattribs={"layer": layer, "color": aci})
                    polyface.append_faces(faces)
                    polyface.optimize()

            if geometry in {"FACES", "BOTH"}:
                for tri in mesh.loop_triangles:
                    pts = [point(i) for i in tri.vertices]
                    modelspace.add_3dface((pts[0], pts[1], pts[2], pts[2]),
                                          dxfattribs={"layer": layer, "color": aci})

            if geometry in {"EDGES", "BOTH"}:
                for edge in mesh.edges:
                    modelspace.add_line(point(edge.vertices[0]), point(edge.vertices[1]),
                                        dxfattribs={"layer": layer, "color": aci})
        finally:
            evaluated.to_mesh_clear()
    doc.saveas(filepath)


def _write_dxf(filepath, objects, factor, unit_code, geometry, bake_transforms, rules, layer_name=""):
    if ezdxf is not None:
        _write_with_ezdxf(filepath, objects, factor, unit_code, geometry, bake_transforms, rules, layer_name)
        return

    raw_layer_colors = _layer_color_map(objects, rules, layer_name)
    layer_colors = {}
    for layer, aci in raw_layer_colors.items():
        layer_colors.setdefault(_clean_r12_layer(layer), aci)
    layers = sorted(layer_colors)
    with open(filepath, "w", encoding="ascii", errors="replace", newline="\r\n") as f:
        _write_pair(f, 0, "SECTION"); _write_pair(f, 2, "HEADER")
        # R12 is intentionally used for the dependency-free fallback. It is widely
        # accepted by older CAD readers such as ARES Commander 2022.
        _write_pair(f, 9, "$ACADVER"); _write_pair(f, 1, "AC1009")
        _write_pair(f, 0, "ENDSEC")
        _write_pair(f, 0, "SECTION"); _write_pair(f, 2, "TABLES")
        _write_pair(f, 0, "TABLE"); _write_pair(f, 2, "LTYPE"); _write_pair(f, 70, 1)
        _write_pair(f, 0, "LTYPE"); _write_pair(f, 2, "CONTINUOUS")
        _write_pair(f, 70, 0); _write_pair(f, 3, "Solid line")
        _write_pair(f, 72, 65); _write_pair(f, 73, 0); _write_pair(f, 40, 0)
        _write_pair(f, 0, "ENDTAB")
        _write_pair(f, 0, "TABLE"); _write_pair(f, 2, "LAYER"); _write_pair(f, 70, len(layers))
        for layer in layers:
            _write_pair(f, 0, "LAYER"); _write_pair(f, 2, layer)
            _write_pair(f, 70, 0); _write_pair(f, 62, layer_colors[layer]); _write_pair(f, 6, "CONTINUOUS")
        _write_pair(f, 0, "ENDTAB"); _write_pair(f, 0, "ENDSEC")
        _write_pair(f, 0, "SECTION"); _write_pair(f, 2, "BLOCKS")
        _write_pair(f, 0, "ENDSEC")
        _write_pair(f, 0, "SECTION"); _write_pair(f, 2, "ENTITIES")

        for obj in objects:
            # A temporary evaluated mesh includes modifiers and never changes the source object.
            depsgraph = bpy.context.evaluated_depsgraph_get()
            evaluated = obj.evaluated_get(depsgraph)
            mesh = evaluated.to_mesh(preserve_all_data_layers=False, depsgraph=depsgraph)
            if mesh is None:
                continue
            try:
                mesh.calc_loop_triangles()
                matrix = (evaluated.matrix_world if bake_transforms else obj.matrix_world).copy()
                layer = _clean_r12_layer(_layer_for_object(obj, rules, layer_name))
                aci = _material_aci(obj)

                def point(index):
                    co = matrix @ mesh.vertices[index].co
                    return tuple(float(c) * factor for c in co)

                if geometry == "MESH":
                    # Keep each Blender object as one DXF POLYLINE polyface mesh
                    # entity rather than emitting a separate 3DFACE per triangle.
                    triangles = [tuple(int(i) + 1 for i in tri.vertices) for tri in mesh.loop_triangles]
                    _write_pair(f, 0, "POLYLINE"); _write_pair(f, 8, layer)
                    _write_pair(f, 62, aci)
                    _write_pair(f, 66, 1); _write_pair(f, 70, 64)
                    _write_pair(f, 10, 0); _write_pair(f, 20, 0); _write_pair(f, 30, 0)
                    _write_pair(f, 71, len(mesh.vertices)); _write_pair(f, 72, len(triangles))
                    for index in range(len(mesh.vertices)):
                        p = point(index)
                        _write_pair(f, 0, "VERTEX"); _write_pair(f, 8, layer); _write_pair(f, 70, 192)
                        _write_pair(f, 10, _fmt(p[0])); _write_pair(f, 20, _fmt(p[1])); _write_pair(f, 30, _fmt(p[2]))
                    for tri in triangles:
                        _write_pair(f, 0, "VERTEX"); _write_pair(f, 8, layer); _write_pair(f, 70, 128)
                        _write_pair(f, 10, 0); _write_pair(f, 20, 0); _write_pair(f, 30, 0)
                        for code, vertex_index in zip((71, 72, 73), tri):
                            _write_pair(f, code, vertex_index)
                        _write_pair(f, 74, 0)
                    _write_pair(f, 0, "SEQEND"); _write_pair(f, 8, layer)

                if geometry in {"FACES", "BOTH"}:
                    for tri in mesh.loop_triangles:
                        pts = [point(i) for i in tri.vertices]
                        _write_pair(f, 0, "3DFACE"); _write_pair(f, 8, layer); _write_pair(f, 62, aci)
                        for n, p in enumerate(pts):
                            base = 10 + n
                            _write_pair(f, base, _fmt(p[0])); _write_pair(f, base + 10, _fmt(p[1])); _write_pair(f, base + 20, _fmt(p[2]))
                        # DXF 3DFACE has four vertices; repeat the final one for a triangle.
                        for code, value in ((13, pts[2][0]), (23, pts[2][1]), (33, pts[2][2])):
                            _write_pair(f, code, _fmt(value))

                if geometry in {"EDGES", "BOTH"}:
                    for edge in mesh.edges:
                        a, b = point(edge.vertices[0]), point(edge.vertices[1])
                        _write_pair(f, 0, "LINE"); _write_pair(f, 8, layer); _write_pair(f, 62, aci)
                        for base, p in ((10, a), (11, b)):
                            _write_pair(f, base, _fmt(p[0])); _write_pair(f, base + 10, _fmt(p[1])); _write_pair(f, base + 20, _fmt(p[2]))
            finally:
                evaluated.to_mesh_clear()
        _write_pair(f, 0, "ENDSEC"); _write_pair(f, 0, "EOF")


def _convert_to_dwg(executable, dxf_path):
    """Run ODA File Converter on a temporary folder containing only this DXF."""
    with tempfile.TemporaryDirectory(prefix="ares_dxf_") as temp:
        input_dir = os.path.join(temp, "in")
        output_dir = os.path.join(temp, "out")
        os.makedirs(input_dir); os.makedirs(output_dir)
        source = os.path.join(input_dir, os.path.basename(dxf_path))
        with open(dxf_path, "rb") as src, open(source, "wb") as dst:
            dst.write(src.read())
        # ODA CLI: input folder, output folder, version, output type, recurse, audit.
        result = subprocess.run(
            [bpy.path.abspath(executable), input_dir, output_dir, "ACAD2018", "DWG", "0", "1"],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, timeout=180,
            check=False,
        )
        expected = os.path.join(output_dir, os.path.splitext(os.path.basename(dxf_path))[0] + ".dwg")
        if result.returncode != 0 or not os.path.isfile(expected):
            detail = (result.stderr or result.stdout or "No DWG was produced.").strip()
            raise RuntimeError("ODA conversion failed: " + detail[-1200:])
        dwg_path = os.path.splitext(dxf_path)[0] + ".dwg"
        with open(expected, "rb") as src, open(dwg_path, "wb") as dst:
            dst.write(src.read())
        return dwg_path


class ARESCAD_OT_export(bpy.types.Operator):
    bl_idname = "ares_cad_v2.export"
    bl_label = "Export CAD File"
    bl_description = "Export selected mesh objects as DXF and optionally convert to DWG"
    bl_options = {"REGISTER"}

    def execute(self, context):
        settings = context.scene.ares_cad_v2_settings
        objects = [obj for obj in context.selected_objects if obj.type == "MESH"]
        if not objects:
            self.report({"ERROR"}, "Select at least one mesh object")
            return {"CANCELLED"}
        filepath = bpy.path.abspath(settings.filepath)
        if not filepath.lower().endswith(".dxf"):
            filepath += ".dxf"
        try:
            os.makedirs(os.path.dirname(os.path.abspath(filepath)), exist_ok=True)
            unit_code = {"NONE": 0, "M_TO_MM": 4, "M_TO_CM": 5, "M_TO_IN": 1, "M_TO_FT": 2}[settings.units]
            _write_dxf(filepath, objects, _unit_factor(settings.units), unit_code, settings.geometry,
                       settings.bake_transforms, _parse_layer_rules(settings.layer_rules), settings.layer_name)
            message = "Exported %d mesh object(s) to %s" % (len(objects), filepath)
            if settings.oda_executable:
                dwg_path = _convert_to_dwg(settings.oda_executable, filepath)
                message += " and " + dwg_path
            self.report({"INFO"}, message)
            return {"FINISHED"}
        except (OSError, RuntimeError, subprocess.SubprocessError) as exc:
            self.report({"ERROR"}, str(exc))
            return {"CANCELLED"}


class ARESCAD_V2_Settings(bpy.types.PropertyGroup):
    filepath: StringProperty(name="DXF File", subtype="FILE_PATH", default="//export.dxf")
    units: EnumProperty(name="Scale", items=[
        ("NONE", "No Scaling", "Keep Blender coordinate values"),
        ("M_TO_MM", "Meters to Millimeters", "Multiply coordinates by 1000"),
        ("M_TO_CM", "Meters to Centimeters", "Multiply coordinates by 100"),
        ("M_TO_IN", "Meters to Inches", "Multiply coordinates by 39.3701"),
        ("M_TO_FT", "Meters to Feet", "Multiply coordinates by 3.28084"),
    ], default="M_TO_MM")
    bake_transforms: BoolProperty(name="Bake Rotation / Scale", default=True,
        description="Export world-space geometry using temporary evaluated meshes; original objects are unchanged")
    geometry: EnumProperty(name="Geometry", items=[
        ("MESH", "Polyface Mesh", "Write one POLYLINE polyface mesh entity per Blender object"),
        ("FACES", "3D Faces", "Write triangulated 3DFACE surfaces"),
        ("EDGES", "Lines", "Write mesh edges as 3D LINE entities"),
        ("BOTH", "Faces and Lines", "Write both surfaces and mesh edges"),
    ], default="MESH")
    layer_rules: StringProperty(name="Layer Rules", default="",
        description="One mapping per line: Collection or object name=CAD layer; # starts a comment")
    layer_name: StringProperty(name="Layer...", default="",
        description="Use this exact sanitized CAD layer name for all selected objects; blank uses mappings or collection names")
    oda_executable: StringProperty(name="ODA File Converter", subtype="FILE_PATH", default="",
        description="Optional path to ODAFileConverter executable; writes an ACAD2018 DWG alongside the DXF")


class ARESCAD_PT_panel(bpy.types.Panel):
    bl_label = "ARES Export (Color v0.2)"
    bl_idname = "ARESCAD_PT_export_color_v02"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "ARES Color v0.2"

    def draw(self, context):
        layout = self.layout
        settings = context.scene.ares_cad_v2_settings
        layout.prop(settings, "filepath")
        layout.prop(settings, "units")
        layout.prop(settings, "bake_transforms")
        layout.prop(settings, "geometry")
        layout.prop(settings, "layer_name")
        layout.prop(settings, "layer_rules")
        layout.prop(settings, "oda_executable")
        layout.operator("ares_cad_v2.export", icon="EXPORT")


classes = (ARESCAD_V2_Settings, ARESCAD_OT_export, ARESCAD_PT_panel)


def register():
    for cls in classes:
        bpy.utils.register_class(cls)
    bpy.types.Scene.ares_cad_v2_settings = bpy.props.PointerProperty(type=ARESCAD_V2_Settings)


def unregister():
    del bpy.types.Scene.ares_cad_v2_settings
    for cls in reversed(classes):
        bpy.utils.unregister_class(cls)


if __name__ == "__main__":
    register()
