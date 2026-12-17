"""Rebuild the two-piece TESmart adapter case in Autodesk Fusion. Dimensions are mm.

Run as a Fusion Python script. Edit OUTPUT to choose a different export folder.
The new document includes the complete case, a short working sample, and a connector gauge.
"""
from pathlib import Path
import adsk.core as core
import adsk.fusion as fusion


OUTPUT = Path(__file__).resolve().parents[2]
USB_LENGTH, USB_WIDTH, USB_HEIGHT = 55.17, 25.07, 11.7
TRRS_WIDTH, TRRS_HEIGHT = 23.37, 12.6
SIDE_GAP = 0.40                 # Per side of a housing at its locating ribs.
GAUGE_GAP = 0.70                # Keep the existing connector fit gauge unchanged.
# The original ABS case measured 5.45 mm from the seated plug to its rear stop.
OLD_TRRS_STOP = 24.5
MEASURED_GAP = 5.45
TRRS_AXIAL_PLAY = 0.30
TAKEUP = MEASURED_GAP - TRRS_AXIAL_PLAY
TRRS_STOP = OLD_TRRS_STOP - TAKEUP
TRRS_SIDE_GAP = 0.25
MEASURED_LID_GAP = 2.00        # Flat underside of the seated lid to the black housing.
TRRS_Z_PLAY = 0.20
TEST_LENGTH = 46.0             # Includes a complete pair of locking tracks and the plug pocket.
USB_END_PLAY = 0.8             # Total end-to-end clearance of the USB housing.

FLOOR = 1.8
ROOF = 4.2                      # All extra thickness is outside the original tray rim.
JUMPER_RELIEF = 2.20            # Measured pin tip is 1.10 mm above the open rim.
HEIGHT = FLOOR + max(TRRS_HEIGHT, USB_HEIGHT) + 1.4 + ROOF
USB_START = 47.5               # Keep the proven USB pocket and mating face in the same place.
USB_FACE = USB_START + USB_LENGTH + USB_END_PLAY
LENGTH = USB_FACE + 1.8
USB_HALF = USB_WIDTH / 2 + SIDE_GAP
TRRS_HALF = TRRS_WIDTH / 2 + SIDE_GAP
INNER = max(USB_HALF, TRRS_HALF) + 2.65  # Space for the reinforced shoes outside the USB housing.
OUTER = INNER + 1.8
USB_MOUTH = 11.1               # Original base half-width between its two corner stops.
USB_BEZEL_WIDTH = 18.50          # Tightest part of lid bezel and fit gauge.
USB_BEZEL_HEIGHT = 11.15         # Clearance above the top of the existing base floor.
TRRS_MOUTH = 10.10             # Half-width around the stepped black nose.


NEW = fusion.FeatureOperations.NewBodyFeatureOperation
JOIN = fusion.FeatureOperations.JoinFeatureOperation
CUT = fusion.FeatureOperations.CutFeatureOperation


def mm(number):
    return core.ValueInput.createByReal(number / 10)


def rect(x1, y1, x2, y2):
    return [(x1, y1), (x2, y1), (x2, y2), (x1, y2)]


def mirrored_outline(upper):
    return upper + [(x, -y) for x, y in reversed(upper)]


def sides(shape):
    return [shape, [(x, -y) for x, y in shape]]


def feature(comp, label, loops, start, end, operation, axis="z"):
    """Extrude closed polygons. An X-directed sketch uses (y, z) coordinates."""
    plane = comp.xYConstructionPlane if axis == "z" else comp.yZConstructionPlane
    sketch = comp.sketches.add(plane)
    sketch.name = label + " outline"
    sketch.isComputeDeferred = True
    for polygon in loops:
        points = []
        for u, v in polygon:
            xyz = (u, v, 0) if axis == "z" else (0, u, v)
            world = core.Point3D.create(*(n / 10 for n in xyz))
            points.append(sketch.modelToSketchSpace(world))
        lines = sketch.sketchCurves.sketchLines
        for a, b in zip(points, points[1:] + points[:1]):
            lines.addByTwoPoints(a, b)
    sketch.isComputeDeferred = False
    profiles = core.ObjectCollection.create()
    for profile in sketch.profiles:
        profiles.add(profile)
    assert profiles.count == len(loops), (label, profiles.count, len(loops))
    extrusions = comp.features.extrudeFeatures
    spec = extrusions.createInput(profiles, operation)
    if operation == CUT:
        # Other components can overlap while being built at their own origins.
        # Scope every pocket to this component even in a multi-body document.
        spec.participantBodies = [comp.bRepBodies.item(0)]
    if start:
        spec.startExtent = fusion.OffsetStartDefinition.create(mm(start))
    extent = fusion.DistanceExtentDefinition.create(mm(end - start))
    spec.setOneSideExtent(extent, fusion.ExtentDirections.PositiveExtentDirection)
    result = extrusions.add(spec)
    result.name = label
    sketch.isVisible = False
    return result


def outer_shape():
    # Both skins step back in the center at the USB end to clear the cable boot.
    return mirrored_outline([
        (0, TRRS_HALF - 0.1), (1.5, TRRS_HALF + 1.4), (10, OUTER),
        (LENGTH - 1.6, OUTER), (LENGTH, OUTER - 1.6),
        (LENGTH, USB_MOUTH), (USB_FACE - 0.9, USB_MOUTH),
    ])


# Rigid J-track closure. The lid parks by gravity/hand pressure after sliding
# 6.00 mm toward the TRRS end. Assembly mirrors the lid's Y and reverses Z.
LOCK_TRAVEL = 6.00
LOCK_LIFT = 1.15                   # Normal running height above the flush lid.
LOCK_STEP = 0.95                   # Height of each square reverse-slide stop.
LOCK_STATIONS = (11.55, 82.65)     # Lug leading faces in the closed position.
LOCK_LUG_LENGTH = 5.00             # Original nominal lug width used to cut the base tracks.
LID_SHOE_EXTENSION = 0.07          # A longer lid shoe closes existing end gaps to 0.25 mm.
LOCK_ROOT_RADIUS = 1.15
LOCK_SHANK_IN = INNER - 2.25       # 0.40 mm from USB at its lateral limit.
LOCK_SHANK_OUT = INNER - 0.20      # The running shank is 2.05 mm thick.
LOCK_END_GAP = 0.32
LOCK_TRACK_DEPTH = 1.30            # Leaves 0.50 mm of uninterrupted outer wall.
LOCK_SHOE_BOTTOM = ROOF + 5.30     # Original depth below the tray rim.
LOCK_SHOULDER = ROOF + 3.55        # Original lift-bearing height, relative to the rim.
LOCK_BEAD_Z = ROOF + 4.20          # Center of the front detent, referenced to the same rim.


def lock_yz_pair(section):
    """Mirror a (Y, Z) section for the two walls of the enclosure."""
    return [section, [(-y, z) for y, z in section]]


def add_base_lock(comp):
    travel_floor = HEIGHT - LOCK_SHOE_BOTTOM + LOCK_STEP
    travel_ceiling = HEIGHT - LOCK_SHOULDER + LOCK_LIFT + 0.25
    track = [
        (INNER - 0.12, travel_floor), (INNER + LOCK_TRACK_DEPTH, travel_floor),
        (INNER + LOCK_TRACK_DEPTH, travel_ceiling), (INNER + 0.30, travel_ceiling),
        (INNER - 0.12, travel_ceiling + 0.42),
    ]
    throats, pockets = [], []
    for x in LOCK_STATIONS:
        gate_x = x + LOCK_TRAVEL
        end = gate_x + LOCK_LUG_LENGTH + LOCK_END_GAP
        feature(comp, 'Raised running tracks at %.1f mm' % x, lock_yz_pair(track),
                x - LOCK_END_GAP, end, CUT, 'x')
        throats.extend(sides(rect(gate_x - LOCK_END_GAP, INNER - 0.12,
                                  end, INNER + LOCK_TRACK_DEPTH)))
        pockets.extend(sides(rect(x - LOCK_END_GAP, INNER - 0.12,
                                  x + LOCK_LUG_LENGTH + LOCK_END_GAP,
                                  INNER + LOCK_TRACK_DEPTH)))
    feature(comp, 'Four top-entry gates', throats,
            travel_ceiling - 0.20, HEIGHT - ROOF + 0.35, CUT)
    # From each seated lug, the uncut section of the raised floor on the USB
    # side presents a flat vertical face. Lifting the lid clears those faces.
    feature(comp, 'Four deeper terminal pockets with square stops', pockets,
            HEIGHT - LOCK_SHOE_BOTTOM - 0.25, travel_floor + 0.15, CUT)

    # These two fixed wall beads cross matching pads only while seating or
    # unseating. The current lid crowns give 0.14 mm peak squeeze at this keeper.
    mid = HEIGHT - LOCK_BEAD_Z + 0.55
    keeper_bead = [
        (INNER + 1.41, mid - 0.36), (INNER + 1.30, mid - 0.36),
        (INNER + 1.10, mid - 0.045), (INNER + 1.10, mid + 0.045),
        (INNER + 1.30, mid + 0.36), (INNER + 1.41, mid + 0.36),
    ]
    front = LOCK_STATIONS[0]
    feature(comp, 'Two fixed bumps in front parking pockets',
            lock_yz_pair(keeper_bead), front + 1.65, front + 3.35, JOIN, 'x')

    # Shallow recesses under both sides of the lid make it possible to pinch
    # and lift it. An inner wall remains between the recesses and the harness.
    grip = [(24.7, OUTER + 0.20), (26.0, OUTER - 0.65),
            (27.0, OUTER - 1.30), (34.7, OUTER - 1.30),
            (35.7, OUTER - 0.65), (37.0, OUTER + 0.20)]
    feature(comp, 'Paired shallow lifting grips at the rim', sides(grip),
            HEIGHT - ROOF - 1.80, HEIGHT - ROOF + 0.30, CUT)


def _lock_root_haunches(comp):
    # Cross section in XZ: a generous quarter-round blends each axial end of
    # the shoe into the lid. Both haunches stay entirely within the shank's
    # 2.05 mm radial envelope to preserve USB and track clearance.
    plane = comp.xZConstructionPlane
    sketch = comp.sketches.add(plane)
    sketch.name = 'Axial blends at sliding shoe roots'
    sketch.isComputeDeferred = True
    lines = sketch.sketchCurves.sketchLines
    arcs = sketch.sketchCurves.sketchArcs
    r = LOCK_ROOT_RADIUS

    def point(x, z):
        return sketch.modelToSketchSpace(core.Point3D.create(x / 10, 0, z / 10))

    for station in LOCK_STATIONS:
        x = station - LID_SHOE_EXTENSION
        right = station + LOCK_LUG_LENGTH + LID_SHOE_EXTENSION
        # At each root the concave arc is tangent to the skin at the outboard
        # end and tangent to the vertical shank at its other end.
        corner = r * (1 - 2**-0.5)
        a = point(x - r, ROOF)
        b = point(right + r, ROOF)
        c = point(right, ROOF + r)
        d = point(x, ROOF + r)
        lines.addByTwoPoints(a, b)
        arcs.addByThreePoints(b, point(right + corner, ROOF + corner), c)
        lines.addByTwoPoints(c, d)
        arcs.addByThreePoints(d, point(x - corner, ROOF + corner), a)

    sketch.isComputeDeferred = False
    assert sketch.profiles.count == len(LOCK_STATIONS)
    profiles = core.ObjectCollection.create()
    for profile in sketch.profiles:
        profiles.add(profile)
    extrusions = comp.features.extrudeFeatures
    # The normal of the XZ construction plane may face negative Y. Resolve
    # that sign from the actual plane before measuring offset distances.
    normal_y = 1 if plane.geometry.normal.y > 0 else -1
    for side in (-1, 1):
        start, end = sorted((side * normal_y * LOCK_SHANK_IN,
                             side * normal_y * LOCK_SHANK_OUT))
        spec = extrusions.createInput(profiles, JOIN)
        spec.startExtent = fusion.OffsetStartDefinition.create(mm(start))
        extent = fusion.DistanceExtentDefinition.create(mm(end - start))
        spec.setOneSideExtent(extent, fusion.ExtentDirections.PositiveExtentDirection)
        extrusions.add(spec).name = 'Quarter-round axial root haunches ' + str(side)
    sketch.isVisible = False


def add_lid_lock(comp):
    # The haunch prints at 45 degrees below a 0.70 mm flat shelf. The broad
    # square axial end of the foot bears against the step in its parking pocket.
    lug = [
        (LOCK_SHANK_IN, ROOF), (LOCK_SHANK_OUT, ROOF),
        (LOCK_SHANK_OUT, LOCK_SHOULDER - 0.50), (INNER + 0.30, LOCK_SHOULDER),
        (INNER + 1.00, LOCK_SHOULDER), (INNER + 1.00, LOCK_SHOE_BOTTOM - 0.55),
        (INNER + 0.65, LOCK_SHOE_BOTTOM - 0.20), (INNER + 0.65, LOCK_SHOE_BOTTOM),
        (LOCK_SHANK_IN + 0.25, LOCK_SHOE_BOTTOM), (LOCK_SHANK_IN, LOCK_SHOE_BOTTOM - 0.25),
    ]
    for x in LOCK_STATIONS:
        feature(comp, 'Rigid sliding shoes at %.1f mm' % x, lock_yz_pair(lug),
                x - LID_SHOE_EXTENSION, x + LOCK_LUG_LENGTH + LID_SHOE_EXTENSION,
                JOIN, 'x')
    _lock_root_haunches(comp)

    # Index the two front shoe crowns just below the existing keeper ramps.
    # They first resist lifting after about 0.035 mm, crest at 0.345 mm of
    # lift, and then clear entirely for normal raised horizontal travel.
    mid = LOCK_BEAD_Z - 0.205
    shoe_bead = [
        (INNER + 0.92, mid - 0.30), (INNER + 1.00, mid - 0.30),
        (INNER + 1.24, mid - 0.045), (INNER + 1.24, mid + 0.045),
        (INNER + 1.00, mid + 0.30), (INNER + 0.92, mid + 0.30),
    ]
    front = LOCK_STATIONS[0]
    feature(comp, 'Early-lift front shoe detents', lock_yz_pair(shoe_bead),
            front + 1.75, front + 3.25, JOIN, 'x')

    # The rear tracks have no pocket beads. Instead, each small integral cam
    # nests 0.03 mm under the printed bevel on the underside of its keeper.
    # On release it pushes the sidewall out up to 0.12 mm, then runs through
    # the open entry gate after 1.58 mm of the 6 mm slide to the USB end.
    crown = ROOF + 2.00           # At rest the upper crest is 2.00 mm below the rim.
    rear_cam = [
        (INNER - 0.28, crown - 0.32), (INNER - 0.20, crown - 0.32),
        (INNER + 0.12, crown), (INNER + 0.12, crown + 0.09),
        (INNER - 0.20, crown + 0.41), (INNER - 0.28, crown + 0.41),
    ]
    rear = LOCK_STATIONS[-1]
    feature(comp, 'Short rear cams under existing track bevels', lock_yz_pair(rear_cam),
            rear + 4.10, rear + 5.04, JOIN, 'x')


def long_edge_bevel(comp):
    # The shallow exterior bevel grows outward from the bed at 45 degrees.
    # It touches neither the connector shoulders nor the inside of either skin.
    wedge = [(OUTER - 0.55, -0.10), (OUTER + 0.18, -0.10), (OUTER + 0.18, 0.63)]
    feature(comp, "Fine bevel along the two long edges", lock_yz_pair(wedge),
            -1.0, LENGTH + 1.0, CUT, "x")


def offset_rim(points, distance):
    """Offset a simple closed polygon for a constant-width bevel rim."""
    from math import hypot
    pairs = list(zip(points, points[1:] + points[:1]))
    sign = 1 if sum(x*v - y*u for (x, y), (u, v) in pairs) > 0 else -1
    normals = []
    for (x, y), (u, v) in pairs:
        dx, dy = u-x, v-y
        length = hypot(dx, dy)
        normals.append((sign*dy/length, -sign*dx/length))
    result = []
    for i, (x, y) in enumerate(points):
        a, b = normals[i-1], normals[i]
        scale = distance / (1 + a[0]*b[0] + a[1]*b[1])
        result.append((x + scale*(a[0]+b[0]), y + scale*(a[1]+b[1])))
    return result


def thumb_grip(comp):
    # One shallow chevron with clipped corners. The point faces the TRRS plug.
    # A 0.4 mm recess keeps the roof solid and bridges only across the groove.
    shape = [(-0.55, -0.24), (3.72, -8.13), (4.03, -8.35), (4.53, -8.25),
             (4.77, -7.92), (4.74, -7.55), (0.67, 0), (4.74, 7.55),
             (4.77, 7.92), (4.53, 8.25), (4.03, 8.35), (3.72, 8.13), (-0.55, 0.24)]
    grooves = [[(x + station, y) for x, y in shape] for station in (12.5, 17.6, 22.7, 27.8)]
    # A 45-degree bevel opens each rim by 0.30 mm at the exterior. The short
    # straight section below it leaves a distinct flat groove floor at 0.40 mm.
    planes = comp.constructionPlanes
    spec = planes.createInput()
    spec.setByOffset(comp.xYConstructionPlane, mm(0.30))
    bevel_depth = planes.add(spec)
    bevel_depth.name = "Chevron bevel depth"
    bevel_depth.isLightBulbOn = False
    for number, groove in enumerate(grooves, 1):
        profiles = []
        for plane, outline in ((comp.xYConstructionPlane, offset_rim(groove, 0.30)),
                               (bevel_depth, groove)):
            sketch = comp.sketches.add(plane)
            sketch.name = "Chevron %d bevel section" % number
            sketch.isComputeDeferred = True
            points = [core.Point3D.create(x / 10, y / 10, 0) for x, y in outline]
            for a, b in zip(points, points[1:] + points[:1]):
                sketch.sketchCurves.sketchLines.addByTwoPoints(a, b)
            sketch.isComputeDeferred = False
            assert sketch.profiles.count == 1
            profiles.append(sketch.profiles.item(0))
            sketch.isVisible = False
        lofts = comp.features.loftFeatures
        spec = lofts.createInput(CUT)
        spec.participantBodies = [comp.bRepBodies.item(0)]
        for profile in profiles:
            spec.loftSections.add(profile)
        bevel = lofts.add(spec)
        bevel.name = "45 degree chamfer around chevron %d" % number
    feature(comp, "Chevron groove floors", grooves, 0.25, 0.40, CUT)


# Small rounded-outline lettering, laid out in millimetres in lid_label().
# Coordinates below are in a ten-unit capital height. The first outline
# defines each glyph's silhouette. Following outlines are its counter islands.
_LID_LETTERS = {
    'T': ('0,10 7.5,10 7.5,8.20 4.68,8.20 4.68,0 2.82,0 2.82,8.20 0,8.20',),
    'E': ('0,0 0,10 6.7,10 6.7,8.20 1.9,8.20 1.9,5.99 6.0,5.99 6.0,4.21 1.9,4.21 1.9,1.80 6.7,1.80 6.7,0',),
    'S': ('7.04,8.55 5.36,10 1.81,10 0,8.29 0,6.04 1.37,4.59 '
          '4.93,3.65 5.27,3.15 5.27,2.47 4.68,1.84 2.43,1.84 '
          '1.27,2.79 0,1.48 1.80,0 5.31,0 7.14,1.71 7.14,3.76 '
          '5.80,5.29 2.26,6.25 1.86,6.76 1.86,7.72 2.45,8.17 '
          '4.76,8.17 5.86,7.30',),
    'm': ('0,0 1.75,0 1.75,4.76 2.47,5.48 3.41,5.48 4.09,4.80 4.09,0 '
          '5.84,0 5.84,4.74 6.58,5.48 7.48,5.48 8.14,4.81 8.14,0 '
          '9.92,0 9.92,5.28 8.46,7.16 6.26,7.16 5.15,6.29 4.10,7.16 '
          '2.24,7.16 1.68,6.69 1.68,7.16 0,7.16',),
    'a': ('0,1.62 0,5.53 1.62,7.16 4.38,7.16 5.03,6.63 5.03,7.16 '
          '6.74,7.16 6.74,0 5.03,0 5.03,0.56 4.37,0 1.61,0',
          '1.76,2.33 2.40,1.70 4.25,1.70 4.99,2.42 4.99,4.83 '
          '4.25,5.49 2.4,5.49 1.76,4.84'),
    'r': ('0,0 1.82,0 1.82,4.52 2.79,5.45 4.86,5.45 4.86,7.16 '
          '2.67,7.16 1.73,6.33 1.73,7.16 0,7.16',),
    't': ('1.18,9.05 2.97,9.05 2.97,7.16 5.03,7.16 5.03,5.49 2.97,5.49 '
          '2.97,2.43 3.61,1.77 5.03,1.77 5.03,0 2.86,0 1.18,1.66 '
          '1.18,5.49 0,5.49 0,7.16 1.18,7.16',),
    'K': ('0,0 0,10 1.86,10 1.86,5.93 5.47,10 7.84,10 3.82,5.47 '
          '8.05,0 5.69,0 2.55,4.11 1.86,3.33 1.86,0',),
    'V': ('0,10 2.02,10 3.97,2.91 5.93,10 7.95,10 4.97,0 2.97,0',),
    'M': ('0,0 0,10 2.10,10 4.62,4.63 7.14,10 9.24,10 9.24,0 7.39,0 '
          '7.39,6.39 5.26,1.99 3.98,1.99 1.86,6.39 1.86,0',),
    'U': ('0,10 1.87,10 1.87,2.80 2.79,1.87 4.78,1.87 5.72,2.80 '
          '5.72,10 7.59,10 7.59,2.10 5.50,0 2.09,0 0,2.10',),
    'B': ('0,0 0,10 5.14,10 7.04,8.39 7.04,6.11 6.01,5.11 7.32,4.03 '
          '7.32,1.82 5.50,0',
          '1.85,5.91 4.47,5.91 5.20,6.55 5.20,7.50 4.53,8.18 1.85,8.18',
          '1.85,1.81 4.87,1.81 5.49,2.43 5.49,3.46 4.73,4.12 1.85,4.12'),
    '↔': ('0,5 3.36,8.42 4.61,7.19 3.35,6.02 7.29,6.02 6.03,7.19 '
          '7.30,8.42 10.66,5 7.30,1.58 6.03,2.81 7.29,3.98 3.35,3.98 '
          '4.61,2.81 3.36,1.58',),
    '3': ('0,8.51 1.76,10 5.19,10 7.03,8.27 7.03,6.20 5.88,5.12 '
          '7.18,4.01 7.18,1.77 5.35,0 1.81,0 0.02,1.51 1.29,2.81 '
          '2.45,1.82 4.73,1.82 5.32,2.44 5.32,3.32 4.50,4.18 2.49,4.18 '
          '2.49,5.98 4.46,5.98 5.18,6.66 5.18,7.57 4.53,8.18 2.41,8.18 1.27,7.23',),
    '.': ('0,0 2.60,0 2.60,2.25 0,2.25',),
    'A': ('0,0 3.03,10 5.26,10 8.29,0 6.33,0 5.64,2.25 2.62,2.25 1.97,0',
          '2.68,3.95 5.60,3.95 4.75,7.35 3.54,7.35'),
    'R': ('0,0 0,10 5.11,10 7.16,8.14 7.16,5.83 5.40,4.04 7.90,0 '
          '5.68,0 3.36,3.85 1.87,3.85 1.87,0',
          '1.87,5.67 4.54,5.67 5.30,6.41 5.30,7.40 4.49,8.19 1.87,8.19'),
}


def _label_outline(description):
    """Round each turn with a short quadratic curve, flattened for Fusion."""
    from math import hypot
    corners = [tuple(map(float, vertex.split(','))) for vertex in description.split()]
    result = []
    for i, (x, y) in enumerate(corners):
        a, b = corners[i - 1], corners[(i + 1) % len(corners)]
        la, lb = hypot(a[0] - x, a[1] - y), hypot(b[0] - x, b[1] - y)
        trim = min(0.56, la * 0.25, lb * 0.25)
        start = (x + trim * (a[0] - x) / la, y + trim * (a[1] - y) / la)
        end = (x + trim * (b[0] - x) / lb, y + trim * (b[1] - y) / lb)
        mid = ((start[0] + 2*x + end[0])/4, (start[1] + 2*y + end[1])/4)
        result.extend((start, mid, end))
    return result


def lid_label(comp):
    """Recess the exact two-line product label in the lid's exterior face."""
    # The explicit cap heights and common print width share the available face
    # with the four chevrons. Coordinates refer to the assembled exterior.
    left, line_width = 35.50, 64.50
    lines = [('TESmart KVM', 8.80, 1.60), ('USB ↔ 3.3 V UART', 6.60, -9.80)]
    shapes = {ch: [_label_outline(loop) for loop in glyph]
              for ch, glyph in _LID_LETTERS.items()}
    silhouettes, counters = [], []
    for words, cap_height, baseline in lines:
        glyphs = []
        cursor = 0.0
        for ch in words:
            if ch == ' ':
                cursor += 3.20
                continue
            outlines = shapes[ch]
            right = max(point[0] for point in outlines[0])
            glyphs.append((cursor, outlines))
            cursor += right + 1.58
        width = cursor - 1.58
        scale_x = line_width / width
        scale_y = cap_height / 10.0
        for offset, outlines in glyphs:
            for count, contour in enumerate(outlines):
                # Lid is printed outside down and the assembled flip is about X.
                points = [(left + scale_x * (offset + x), -(baseline + scale_y * y))
                          for x, y in contour]
                (silhouettes if count == 0 else counters).append(points)
    # Cut glyph silhouettes first. Restore the counters into the uncut roof
    # with a 0.04 mm join overlap. Closed letters retain their solid centers.
    feature(comp, 'Recessed TESmart KVM and USB UART lettering',
            silhouettes, 0.0, 0.40, CUT)
    feature(comp, 'Counter islands in the engraved lettering',
            counters, 0.0, 0.44, JOIN)


def base(comp):
    feature(comp, "Chamfered enclosure blank", [outer_shape()], 0, HEIGHT - ROOF, NEW)
    long_edge_bevel(comp)
    pocket = mirrored_outline([
        (-1, TRRS_MOUTH), (1.8, TRRS_MOUTH), (1.8, TRRS_HALF - 0.4),
        (10.3, INNER), (USB_FACE, INNER), (USB_FACE, USB_MOUTH),
        (LENGTH + 1, USB_MOUTH),
    ])
    feature(comp, "Open tray and connector shoulders", [pocket], FLOOR, HEIGHT, CUT)
    for x1, x2, half in [
        (8.4, 12.6, TRRS_WIDTH / 2 + TRRS_SIDE_GAP),
        (13.8, 16.4, TRRS_WIDTH / 2 + TRRS_SIDE_GAP),
        (USB_START - 1.8, USB_START, 9.2), (USB_START, USB_START + 6, USB_HALF),
        (USB_FACE - 10, USB_FACE - 4, USB_HALF),
    ]:
        # Make separate features for touching rear stops and side rails.
        blocks = sides(rect(x1, half, x2, INNER + 0.15))
        feature(comp, "Housing stops at %.1f mm" % x1, blocks, FLOOR, FLOOR + 4.8, JOIN)
    # Contact the outer edges of the green block. The 18 mm central opening
    # leaves the conductors clear and the screw heads remain accessible from above.
    blocks = sides(rect(TRRS_STOP, 9.0, TRRS_STOP + 2.0, INNER + 0.15))
    feature(comp, "TRRS rear corner stops, measured on ABS", blocks, FLOOR, FLOOR + 7.4, JOIN)
    add_base_lock(comp)


def usb_opening_bezel(comp):
    # The solid lid skin spans the old central notch, attaching the inverted U
    # along its whole top. Existing base corner stops set the outer silhouette.
    # Both positions refer to the seated housing's forward travel limit.
    rear = USB_FACE + 0.30
    front = LENGTH - 0.05
    roof_tab = rect(USB_FACE - 1.25, -USB_MOUTH - 0.15,
                    front, USB_MOUTH + 0.15)
    feature(comp, "Solid roof connection for the USB bezel", [roof_tab],
            0, ROOF, JOIN)

    # Two U sections form a shallow funnel for a female USB-A extension boot.
    # Keep the bottom open for seating the lid vertically around the male plug.
    # The 18.50 mm throat fits the 16.46 mm boot model plus the 0.40 mm
    # side play. The 1.45 mm bezel moves away from the shell when unlocking.
    profiles = []
    side = USB_MOUTH - 0.28
    foot_z = HEIGHT - (FLOOR + 0.80)
    for i, (x, flare) in enumerate(((rear, 0.0), (front, 0.40))):
        inside = USB_BEZEL_WIDTH / 2 + flare
        top_z = HEIGHT - (FLOOR + USB_BEZEL_HEIGHT + flare)
        section = [(-side, ROOF - 0.12), (side, ROOF - 0.12),
                   (side, foot_z - 0.25), (side - 0.25, foot_z),
                   (inside + 0.25, foot_z), (inside, foot_z - 0.25),
                   (inside, top_z), (-inside, top_z),
                   (-inside, foot_z - 0.25), (-inside - 0.25, foot_z),
                   (-side + 0.25, foot_z), (-side, foot_z - 0.25)]
        planes = comp.constructionPlanes
        offset = planes.createInput()
        offset.setByOffset(comp.yZConstructionPlane, mm(x))
        plane = planes.add(offset)
        plane.name = "USB bezel " + ("throat" if i == 0 else "mouth") + " plane"
        plane.isLightBulbOn = False
        sketch = comp.sketches.add(plane)
        sketch.name = "Open-bottom USB bezel section " + str(i + 1)
        sketch.isComputeDeferred = True
        pts = [sketch.modelToSketchSpace(core.Point3D.create(x / 10, y / 10, z / 10))
               for y, z in section]
        for a, b in zip(pts, pts[1:] + pts[:1]):
            sketch.sketchCurves.sketchLines.addByTwoPoints(a, b)
        sketch.isComputeDeferred = False
        assert sketch.profiles.count == 1
        profiles.append(sketch.profiles.item(0))
        sketch.isVisible = False
    lofts = comp.features.loftFeatures
    spec = lofts.createInput(JOIN)
    for profile in profiles:
        spec.loftSections.add(profile)
    lofts.add(spec).name = "Shallow flared USB bezel integral to the lid"


def lid(comp):
    feature(comp, "Lid exterior", [outer_shape()], 0, ROOF, NEW)
    long_edge_bevel(comp)
    thumb_grip(comp)
    lid_label(comp)
    usb_opening_bezel(comp)
    add_lid_lock(comp)
    # One continuous full-width liner runs from the case mouth to the rear
    # edge of the terminal block. The lower tier bears on the black molding.
    # The thinner rear tier leaves room for the higher screw-terminal crown.
    # The shared footprint fits inside the front opening even in the closed pose.
    black_end = 11.55
    envelope = [(0, TRRS_MOUTH - 0.34), (1.92, TRRS_MOUTH - 0.34),
                (5.35, TRRS_WIDTH / 2)]
    liner = mirrored_outline(envelope + [(TRRS_STOP - 0.35, TRRS_WIDTH / 2),
                                         (TRRS_STOP, TRRS_WIDTH / 2 - 0.35)])
    screw_relief_depth = 1.0
    feature(comp, "Full TRRS housing liner with screw-block relief", [liner],
            ROOF, ROOF + screw_relief_depth, JOIN)
    molding = mirrored_outline(envelope + [(black_end, TRRS_WIDTH / 2)])
    feature(comp, "1.8 mm hold-down over full black molded body", [molding],
            ROOF + screw_relief_depth, ROOF + MEASURED_LID_GAP - TRRS_Z_PLAY, JOIN)
    # The whole selector and bare-pin area can move 6 mm relative to this
    # lid during closing. Clear the full housing width, including its lateral
    # play and the former header-side pads, from the wire bay to the solid
    # plug-end shell. Only the very corners of the pocket are clipped.
    x1 = USB_START - LOCK_TRAVEL - 9.0
    x2 = USB_FACE - 13.0
    half = USB_HALF + 0.215
    relief = mirrored_outline([(x1, half - 0.45), (x1 + 0.45, half),
                               (x2 - 0.45, half), (x2, half - 0.45)])
    feature(comp, "Swept pin and jumper clearance, 2.20 mm above tray rim",
            [relief], ROOF - JUMPER_RELIEF, ROOF + 0.05, CUT)

    # Both flat pads touch the closed clear shell at its measured 11.70 mm
    # height. Even when the lid is 6 mm toward USB, both stay within solid
    # plastic on either side of the plug, beyond the voltage-selector opening.
    pad_x1, pad_x2 = USB_FACE - 12.5, USB_FACE - 7.6
    inner_y, outer_y = 6.75, 11.15
    corner = 0.45
    pad = [(pad_x1, inner_y + corner), (pad_x1 + corner, inner_y),
           (pad_x2 - corner, inner_y), (pad_x2, inner_y + corner),
           (pad_x2, outer_y - corner), (pad_x2 - corner, outer_y),
           (pad_x1 + corner, outer_y), (pad_x1, outer_y - corner)]
    feature(comp, "Plug-end pads contacting solid USB shell at 11.70 mm",
            sides(pad), ROOF, HEIGHT - FLOOR - USB_HEIGHT, JOIN)


def trim_sample(comp):
    # Section the final geometry so the test replicates the exact slide lock and stops.
    feature(comp, "Open end of the short fit sample",
            [rect(TEST_LENGTH, -OUTER - 2, LENGTH + 2, OUTER + 2)], -0.5, HEIGHT + 2, CUT)


def test_base(comp):
    base(comp)
    trim_sample(comp)


def test_lid(comp):
    # Crop the fully detailed lid, including the portions of both lines in the sample.
    lid(comp)
    trim_sample(comp)


def gauge(comp):
    # The larger housing apertures sit on the bed and the nose cheeks face up.
    # Check each stock housing from the wide side; turn it over to test mating.
    wall = 1.8
    station = TRRS_HALF + USB_HALF + 2 * wall
    y = max(TRRS_HEIGHT, USB_HEIGHT) / 2 + GAUGE_GAP / 2 + wall
    x0, x1 = -TRRS_HALF - wall, station + USB_HALF + wall
    outline = [(x0 + 1, -y), (x1 - 1, -y), (x1, -y + 1), (x1, y - 1),
               (x1 - 1, y), (x0 + 1, y), (x0, y - 1), (x0, -y + 1)]
    feature(comp, "Twin fit gauge blank", [outline], 0, 4.2, NEW)
    for label, x, half, height in [
        ("TRRS", 0, TRRS_HALF, TRRS_HEIGHT),
        ("USB", station, USB_HALF, USB_HEIGHT),
    ]:
        h = (height + GAUGE_GAP) / 2
        feature(comp, label + " housing gauge", [rect(x - half, -h, x + half, h)], 0, 2.4, CUT)
        if label == "TRRS":
            aperture = rect(x - TRRS_MOUTH, -h, x + TRRS_MOUTH, h)
        else:
            # Gauge floor and seated clear housing share the lower datum.
            # A straight throat checks the narrowest end of the flared bezel.
            aperture = rect(x - USB_BEZEL_WIDTH / 2, -h,
                            x + USB_BEZEL_WIDTH / 2, -h + USB_BEZEL_HEIGHT)
        feature(comp, label + " nose gauge", [aperture], 2.39, 4.3, CUT)


def add_component(root, name):
    occ = root.occurrences.addNewComponent(core.Matrix3D.create())
    occ.component.name = name
    return occ


def run(_context):
    OUTPUT.mkdir(parents=True, exist_ok=True)
    app = core.Application.get()
    doc = app.documents.add(core.DocumentTypes.FusionDesignDocumentType)
    design = fusion.Design.cast(app.activeProduct)
    if hasattr(fusion, "DesignIntentTypes"):
        design.designIntent = fusion.DesignIntentTypes.HybridDesignIntentType
    doc.name = "TESmart KVM adapter case"
    design.unitsManager.distanceDisplayUnits = fusion.DistanceUnits.MillimeterDistanceUnits
    # Design and export each part in its own bed-facing coordinates.
    models = [
        ("Base", "base.stl", base, 0, 0),
        ("Lid", "lid.stl", lid, 0, OUTER * 2 + 8),
        ("Connector gauge", "fit-gauge.stl", gauge, 17, -OUTER - 16),
        ("Plug and latch test base", "test-base.stl", test_base, 0, -70),
        ("Plug and latch test lid", "test-lid.stl", test_lid, 48, -70),
    ]
    parts = []
    for label, filename, make, x, y in models:
        occ = add_component(design.rootComponent, label)
        make(occ.component)
        parts.append((occ, filename, x, y))
    for occ, filename, x, y in parts:
        comp = occ.component
        assert comp.bRepBodies.count == 1 and comp.bRepBodies.item(0).isSolid, comp.name
        comp.bRepBodies.item(0).name = comp.name
        options = design.exportManager.createSTLExportOptions(comp, str(OUTPUT / filename))
        options.meshRefinement = fusion.MeshRefinementSettings.MeshRefinementHigh
        options.isBinaryFormat = True
        assert design.exportManager.execute(options), filename
        if x or y:
            pose = core.Matrix3D.create()
            pose.translation = core.Vector3D.create(x / 10, y / 10, 0)
            occ.transform2 = pose
    if design.snapshots.hasPendingSnapshot:
        design.snapshots.add()
    app.activeViewport.fit()
    archive = design.exportManager.createFusionArchiveExportOptions(str(OUTPUT / "tesmart-adapter-case.f3d"))
    assert design.exportManager.execute(archive)
    print("Exported the case, fit samples and Fusion archive to", OUTPUT)
