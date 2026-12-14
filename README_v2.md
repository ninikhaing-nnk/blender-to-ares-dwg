# ARES CAD Exporter Color v0.2

`ares_cad_exporter_v2.py` is a separate Blender add-on that keeps the original ARES DXF/DWG export controls and adds material color export. It may be installed alongside `ares_cad_exporter.py`; its add-on name, Blender panel, operator, and scene settings use distinct identifiers.

## Install and use

1. In Blender, open **Edit → Preferences → Add-ons** (or **Get Extensions**), choose **Install from Disk**, and select `ares_cad_exporter_v2.py`.
2. Enable **ARES CAD Exporter (Color v0.2)**.
3. In the 3D Viewport press **N**, then open **ARES Color v0.2** in the sidebar.
4. Select mesh objects and export from **ARES Export (Color v0.2)**.

The panel retains the DXF path, unit scaling, transform baking, geometry choices, `Layer...` custom name priority, collection/object layer rules, and optional ODA File Converter setting. If `ezdxf` is installed in Blender's Python, the add-on writes R2010 (`AC1024`); otherwise it writes the R12 (`AC1009`) fallback. In the R12 fallback, spaces and unsupported symbols in layer names are converted to underscores because legacy R12 symbol names cannot contain spaces. R2010 output retains valid spaces.

## Material color handling

For each object, the add-on reads the active material's Principled BSDF **Base Color** RGBA when available, then falls back to the material's viewport diffuse color. RGB is matched to the nearest of ACI indices 1–255. The ACI value is written to the DXF layer table and the exported entity (group code `62`). Entity color lets objects with different materials retain different ACI colors even when they share a DXF layer; in that case the shared layer's table color is taken from its first object.

ACI is an indexed palette, so the exported color is the nearest palette color rather than an exact Blender RGB match. ACI does not carry the alpha channel. Image textures, node-generated colors, metallic/roughness/shading, and other rendered material effects are not baked or exported; the add-on reads the Base Color socket value, not a rendered pixel color.

The output geometry remains a DXF polyface mesh by default. Optional DWG conversion still requires ODA File Converter configured in the panel.
