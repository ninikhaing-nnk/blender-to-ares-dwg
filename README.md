# ARES CAD Exporter for Blender

`ares_cad_exporter.py` is a lightweight Blender add-on that exports selected mesh objects to an ASCII DXF. It uses Blender's Python API and the Python standard library; `ezdxf` is optional. When Blender can import `ezdxf`, the add-on writes a complete R2010 (`AC1024`) drawing using that library. Otherwise, it writes a compact R12 (`AC1009`) DXF fallback. By default, each Blender object is exported as one DXF `POLYLINE` polyface mesh entity. Mesh edges can also be exported as `LINE` entities.

## Install

1. Save `ares_cad_exporter.py` somewhere on your computer.
2. In Blender, open **Edit → Preferences → Add-ons** (called **Get Extensions** in some Blender releases), then use **Install from Disk** / the add-on menu to select the Python file.
3. Enable **ARES CAD Exporter**.
4. In the 3D Viewport, press **N** and open the **ARES Export** tab.

The add-on targets Blender 3.6 and later. The source file can also be installed by copying it into Blender's version-specific `scripts/addons` folder and enabling it in Preferences.

## Export a DXF

1. Select the mesh objects to export. Modifiers are evaluated for export; the original Blender objects and meshes are not changed.
2. Set the output path and coordinate scale. The default **Meters to Millimeters** multiplies Blender world-space coordinates by 1000. Choose **No Scaling** if your Blender coordinates already use the desired CAD units. In the R12 fallback, scaled coordinates carry the units; R12 has no `$INSUNITS` header variable.
3. Choose **Polyface Mesh**, **3D Faces**, **Lines**, or **Faces and Lines**. **Polyface Mesh** is the default and keeps each Blender object together as one mesh entity. **3D Faces** triangulates polygons into individual `3DFACE` entities; line export writes every mesh edge as a `LINE` entity.
4. Set **Layer...** to place every exported object on one CAD layer. The value is used for the DXF layer table and each entity, with invalid DXF characters replaced by underscores; valid internal spaces are kept. Leave it blank to use the optional mappings below, then the first collection name, or layer `0` if no collection exists.
5. Optionally enter layer mappings, one per line, as `Source=CADLayer`. A source can be an object name or collection name. Collection names are checked first. Prefix a line with `#` to make it a comment.
6. Click **Export CAD File**. DXF layers are included in the drawing's layer table.

All output vertices are expressed in world coordinates, so object rotation and scale are reflected in the exported geometry without modifying Blender data. **Bake Rotation / Scale** chooses the evaluated object's transform (including evaluated constraints) while building temporary export geometry. When disabled, the original object's world transform is used. In both modes the source object is left untouched.

## Optional DWG conversion

Install ODA File Converter separately, then set **ODA File Converter** to its executable (for example `ODAFileConverter.exe`). After writing the DXF, the add-on invokes the converter and writes a matching `.dwg` beside it using the `ACAD2018` DWG version. Leave this field blank to export DXF only. ODA File Converter must be installed and its executable path must be accessible to Blender.

## Open in ARES Commander or AutoCAD

Use **File → Open** in ARES Commander or AutoCAD and select the exported `.dxf` (or `.dwg`, when converted). Check the drawing units in the CAD application if the displayed measurements do not match expectations: DXF stores the scaled coordinates, and the add-on sets the drawing insertion unit to millimeters for the default meters-to-millimeters choice.

## Notes

- Only selected mesh objects are exported; cameras, lights, curves, and other object types are ignored.
- The output is a 3D drawing in world coordinates. It does not export materials, textures, cameras, or Blender-specific scene data.
- A DXF polyface mesh is still faceted polygon geometry, not a native ACIS/B-rep `3DSOLID`. ODA File Converter changes the file format/version; it does not turn mesh data into a native CAD solid. Creating true solids requires a CAD geometry kernel or CAD application that can convert a closed mesh to a solid.
- DXF is plain text. The optional DWG step requires ODA File Converter.
- Layer names are cleaned to remove characters prohibited by DXF layer naming rules.
