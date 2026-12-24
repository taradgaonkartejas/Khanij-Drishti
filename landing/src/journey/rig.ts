/**
 * Everything the pinned journey animates. GSAP writes these numbers from
 * scroll progress; the 3D scene reads them each frame. Plain mutable data on
 * purpose: React does not take part in the animation.
 */
export function createRig() {
  return {
    /** Globe act: 0 = hero framing, 1 = filling the view above the region. */
    approach: 0,
    /** Hero offset of the globe, 1 = beside the copy, 0 = centred. */
    offset: 1,
    globeLabels: 1,
    /** Cloud layer that hides the cut from globe to ground. */
    veil: 0,
    /** 0 = globe is drawn, 1 = terrain is drawn. */
    ground: 0,
    camX: 0, camY: 74, camZ: 40,
    lookX: 0, lookY: 0, lookZ: -4,
    scanX: -64,
    satelliteY: 12.5,
    beam: 0,
    grid: 0,
    contour: 0,
    detect: 0,
    sand: 0,
    drawWest: 0,
    drawMain: 0,
    drawExcursion: 0,
    drawSandWest: 0,
    drawSandEast: 0,
    lease: 0,
    leaseOpacity: 0,
    markers: 0,
    coordinates: 0,
    focus: 0,
    dim: 1,
  }
}

export type Rig = ReturnType<typeof createRig>
