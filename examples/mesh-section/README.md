# Measure a gap at a named height

Run `uv run --locked --python 3.11 python examples/mesh-section/generate.py /tmp/section-example` from a source checkout, choosing a new output path. Open `near-base.html` and `near-top.html` to see the same two fictional parts, in the same coordinates, at two different heights. Each has a full XY view, a close-up and triangle references for the nearest boundaries.

The carrier's side is at X = 4 mm. The tab starts at X = 5 + Z/2 mm and spans a portion of the same Y range. At Z = 2 the boundary distance is **2 mm**; at Z = 6 it is **4 mm**. A third cut at Z = 0 lies on horizontal end faces. That case remains inconclusive with a reason. The example tests only the selected sections and does not assign a manufacturing tolerance or a range of motion.
